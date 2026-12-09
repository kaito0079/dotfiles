#!/usr/bin/env python3
"""docker compose 環境の同時起動数を、Claude Code のセッションと手動操作の間で制限する。

worktree 単位で「保持者」を管理し、上限を超えて起動しようとしたセッションは待ち行列に入る。
待機中のセッションは Stop hook (asyncRewake) で空きを監視し、取得できたら Claude を再開させる。

上限・時間 (git config。案件側は .git/config に入るのでコミットされない):
  docker-lease.globalLimit      全体で同時に起動できる環境の数 (既定 1)
  docker-lease.projectLimit     1 リポジトリ内で同時に起動できる環境の数 (既定 1。"global" なら globalLimit と同じ)
  docker-lease.takeoverMinutes  待機中の保持者から確認なしで引き継ぐまでの分数 (既定 10)
  docker-lease.releaseMinutes   待機中の保持者の環境を自動で down するまでの分数 (既定 30)

hook:
  PreToolUse(Bash)          docker_lease.py hook-pre
  Stop (asyncRewake)        docker_lease.py hook-stop
  UserPromptSubmit          docker_lease.py hook-prompt
  SessionEnd                docker_lease.py hook-end
手動:
  docker_lease.py status | release | takeover | run <cmd...>
"""

import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

STATE_DIR = Path(os.environ.get("DOCKER_LEASE_DIR", "/tmp/docker-lease"))
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / ".lock"
LOG_FILE = STATE_DIR / "log"
POLL_SECONDS = float(os.environ.get("DOCKER_LEASE_POLL", "5"))
# Stop hook の timeout (settings.json で 3600) より少し短くし、期限前に自分で再開させる
WAIT_SECONDS = float(os.environ.get("DOCKER_LEASE_WAIT", "3300"))
DRY_RUN = bool(os.environ.get("DOCKER_LEASE_DRY"))
CLI = "python3 ~/.claude/hooks/docker_lease.py"

DEFAULTS = {"globalLimit": 1, "projectLimit": 1, "takeoverMinutes": 10, "releaseMinutes": 30}


# ---------------------------------------------------------------- 基本ユーティリティ


def log(msg):
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {msg}\n")
    except OSError:
        pass


@contextmanager
def locked_state():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(STATE_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            state = {}
        state.setdefault("holders", [])
        state.setdefault("queue", [])
        state.setdefault("tokens", {})
        yield state
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        tmp.replace(STATE_FILE)


def git(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def locate(cwd):
    """cwd が属する worktree と、その親リポジトリ (main worktree) を返す"""
    top = git(cwd, "rev-parse", "--show-toplevel")
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not top or not common:
        return None
    repo = os.path.dirname(common) if os.path.basename(common) == ".git" else common
    return {"worktree": os.path.realpath(top), "repo": os.path.realpath(repo)}


def settings(cwd):
    out = {}
    for key, default in DEFAULTS.items():
        value = (git(cwd, "config", "--get", f"docker-lease.{key}") or "").strip()
        if key == "projectLimit" and value.lower() == "global":
            out["projectLimitGlobal"] = True
            continue
        try:
            out[key] = max(1, int(value)) if value else default
        except ValueError:
            out[key] = default
    # 案件内の並列起動はポートやコンテナ名を分ける対応が要るので、既定は 1 にして
    # 対応した案件だけが明示的に上げる。"global" なら全体の上限まで許す
    if out.get("projectLimitGlobal"):
        out["projectLimit"] = out["globalLimit"]
    return out


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


# hook やコマンドの実行に挟まる一時的なプロセス。これらを遡って Claude 本体の pid を探す
TRANSIENT = {"sh", "bash", "zsh", "dash", "fish", "env", "timeout", "sandbox-exec", "nohup"}


def owner_pid():
    """セッションの生存確認に使う pid (hook / コマンドを起動した Claude 本体)"""
    if os.environ.get("DOCKER_LEASE_PID"):
        return int(os.environ["DOCKER_LEASE_PID"])
    pid = os.getppid()
    for _ in range(10):
        try:
            out = subprocess.run(
                ["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=5
            ).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            break
        if not out:
            break
        ppid, comm = out.split(None, 1)
        name = os.path.basename(comm.strip()).lstrip("-")
        if name not in TRANSIENT and not name.startswith("python"):
            return pid
        pid = int(ppid)
    return os.getppid()


def short(worktree):
    parts = Path(worktree).parts
    return "/".join(parts[-2:])


# ---------------------------------------------------------------- docker


def compose_projects_in(worktree):
    """worktree 配下の compose ファイルから起動されたコンテナのプロジェクト名"""
    fmt = '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.config_files"}}'
    try:
        out = subprocess.run(
            ["docker", "ps", "-a", "--format", fmt], capture_output=True, text=True, timeout=30
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return set()
    projects = set()
    prefix = worktree.rstrip(os.sep) + os.sep
    for line in out.splitlines():
        name, _, files = line.partition("\t")
        if name and any(os.path.realpath(f).startswith(prefix) for f in files.split(",") if f):
            projects.add(name)
    return projects


def down_worktree(worktree):
    projects = compose_projects_in(worktree)
    log(f"down {worktree} projects={sorted(projects)} dry={DRY_RUN}")
    if DRY_RUN:
        return
    # 共有ネットワークを使う側が残っていると片方の down が失敗するので、2 周する
    for _ in range(2):
        failed = set()
        for p in sorted(projects):
            r = subprocess.run(
                ["docker", "compose", "-p", p, "down", "--remove-orphans"], capture_output=True, timeout=300
            )
            if r.returncode != 0:
                failed.add(p)
        if not failed:
            return
        projects = failed


# ---------------------------------------------------------------- コマンドの分類

OPT_WITH_VALUE = {"-f", "--file", "-p", "--project-name", "--env-file", "--profile",
                  "--project-directory", "--ansi", "--progress", "--parallel"}
COMPOSE_READONLY = {"ps", "logs", "ls", "config", "images", "top", "version", "port", "events", "stats", "help"}
COMPOSE_STOP = {"down", "stop", "rm", "kill", "pause"}
TASK_READONLY = {"ps", "logs", "log", "laravel-log", "urls", "setup"}
TASK_STOP = {"stop", "down", "delete"}
SEPARATOR = re.compile(r"&&|\|\||[;|&\n]")


def _compose_subcommand(args):
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a.startswith("-"):
            if a in OPT_WITH_VALUE:
                skip = True
            if a in ("-h", "--help"):
                return "help"
            continue
        return a
    return None


def _task_kind(args):
    kinds = set()
    for a in args:
        if a == "--":
            break
        if a.startswith("-"):
            continue
        if ":" in a:
            target = a.split(":", 1)[1]
        elif a.startswith("all-"):
            target = a[4:]
        else:
            continue  # 名前空間の無い task は docker と無関係とみなす
        if target in TASK_READONLY or target.endswith("log"):
            continue
        kinds.add("stop" if target in TASK_STOP or target.endswith("reset") else "use")
    return kinds


def _expand(value, variables):
    def repl(m):
        name = m.group(1) or m.group(2)
        return variables.get(name, os.environ.get(name, ""))
    return os.path.expanduser(re.sub(r"\$\{(\w+)\}|\$(\w+)", repl, value))


def classify(command, cwd):
    """コマンドを区切りごとに見て (kind, task 経由でのみ判定したか, docker を実行する時点の cwd) を返す。

    kind は 'use' (起動・利用) | 'stop' (停止) | None。途中の `cd` と変数の代入をたどり、
    最初に該当した区切りの時点のディレクトリを返す。
    """
    found = {}  # kind -> (cwd, via_docker)
    variables = {}
    for segment in SEPARATOR.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        if tokens and all(re.match(r"^\w+=", t) for t in tokens):
            for t in tokens:
                name, _, value = t.partition("=")
                variables[name] = _expand(value, variables)
            continue
        while tokens and (re.match(r"^\w+=", tokens[0]) or tokens[0] in ("sudo", "time", "exec", "command", "nohup")):
            tokens.pop(0)
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        if head in ("cd", "pushd") and len(tokens) > 1:
            cwd = os.path.normpath(os.path.join(cwd, _expand(tokens[1], variables)))
            continue
        if head == "task":
            for k in _task_kind(tokens[1:]):
                found.setdefault(k, (cwd, False))
            continue
        if head == "docker" and len(tokens) > 1 and tokens[1] == "compose":
            rest = tokens[2:]
        elif head == "docker-compose":
            rest = tokens[1:]
        else:
            continue
        sub = _compose_subcommand(rest)
        if sub is None or sub in COMPOSE_READONLY:
            continue
        found.setdefault("stop" if sub in COMPOSE_STOP else "use", (cwd, True))
    for kind in ("use", "stop"):
        if kind in found:
            where, via_docker = found[kind]
            return kind, not via_docker, where
    return None, True, cwd


def has_compose_file(worktree):
    root = Path(worktree)
    for depth in ("*", "*/*", "*/*/*"):
        if any(root.glob(f"{depth}compose*.y*ml")) or any(root.glob(f"{depth}docker-compose*.y*ml")):
            return True
    return False


# ---------------------------------------------------------------- 状態の操作


def holder_of(state, worktree):
    return next((h for h in state["holders"] if h["worktree"] == worktree), None)


def holder_with_session(state, sid):
    return next((h for h in state["holders"] if sid in h["sessions"]), None)


def queue_entry(state, sid):
    return next((q for q in state["queue"] if q["sid"] == sid), None)


def sweep(state):
    """終了したセッションを取り除く。誰もいなくなった worktree を返す (呼び出し側で down する)"""
    stale = []
    for h in list(state["holders"]):
        h["sessions"] = {s: v for s, v in h["sessions"].items() if alive(v["pid"])}
        if not h["sessions"]:
            state["holders"].remove(h)
            stale.append(h["worktree"])
    state["queue"] = [q for q in state["queue"] if alive(q["pid"])]
    live = {s for h in state["holders"] for s in h["sessions"]} | {q["sid"] for q in state["queue"]}
    state["tokens"] = {s: t for s, t in state["tokens"].items() if s in live}
    if stale:
        log(f"sweep stale={stale}")
    return stale


def idle_seconds(holder, now):
    """全セッションが待機中なら、最後に待機に入ってからの秒数。誰か作業中なら 0"""
    since = []
    for s in holder["sessions"].values():
        if s.get("manual") or s.get("busy") or not s.get("idle_since"):
            return 0
        since.append(s["idle_since"])
    return now - max(since) if since else 0


def blockers(state, loc, global_limit, project_limit):
    """取得を妨げている保持者の一覧。空なら取得できる。既に保持者なら None"""
    if holder_of(state, loc["worktree"]):
        return None
    same = [h for h in state["holders"] if h["repo"] == loc["repo"]]
    if len(same) >= project_limit:
        return same
    if len(state["holders"]) >= global_limit:
        return list(state["holders"])
    return []


def pick_idle(candidates, now, minutes):
    idle = [(idle_seconds(h, now), h) for h in candidates]
    idle = [(sec, h) for sec, h in idle if sec >= minutes * 60]
    return max(idle, key=lambda x: x[0])[1] if idle else None


def pick_any(candidates, now):
    """確認のうえ奪う場合の相手: 待機の長い順、次に取得の古い順"""
    return sorted(candidates, key=lambda h: (-idle_seconds(h, now), h["acquired_at"]))[0]


def acquire(state, loc, sid, pid, busy=True, manual=False):
    now = time.time()
    holder = holder_of(state, loc["worktree"])
    if not holder:
        holder = {"worktree": loc["worktree"], "repo": loc["repo"], "acquired_at": now, "sessions": {}}
        state["holders"].append(holder)
        log(f"acquire {loc['worktree']} sid={sid}")
    holder["sessions"][sid] = {"pid": pid, "busy": busy, "idle_since": None if busy else now, "manual": manual}
    state["queue"] = [q for q in state["queue"] if q["sid"] != sid]
    return holder


def evict(state, holder):
    state["holders"].remove(holder)
    log(f"evict {holder['worktree']}")
    return holder["worktree"]


def enqueue(state, loc, sid, pid, cfg, manual=False):
    if queue_entry(state, sid):
        return
    state["queue"].append({
        "sid": sid, "pid": pid, "worktree": loc["worktree"], "repo": loc["repo"],
        "projectLimit": cfg["projectLimit"], "enqueued_at": time.time(), "manual": manual,
    })
    log(f"enqueue {loc['worktree']} sid={sid}")


def describe(holder, now):
    if any(s.get("manual") for s in holder["sessions"].values()):
        status = "手動で使用中"
    else:
        idle = idle_seconds(holder, now)
        status = f"待機中 {int(idle // 60)} 分" if idle else "作業中"
    return f"{short(holder['worktree'])} ({status})"


def next_acquirer(state, now, global_limit, takeover_minutes):
    """待ち行列の先頭から順に見て、今取得できる最初の待機者と、引き継ぐ相手を返す"""
    for entry in state["queue"]:
        b = blockers(state, entry, global_limit, entry.get("projectLimit", 1))
        if b is None or b == []:
            return entry, None
        victim = pick_idle(b, now, takeover_minutes)
        if victim:
            return entry, victim
    return None, None


# ---------------------------------------------------------------- hook


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def pre_tool_output(decision, reason):
    emit({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}})


def hook_pre(inp):
    command = (inp.get("tool_input") or {}).get("command") or ""
    if re.search(r"docker_lease\.py\s+takeover\b", command):
        pre_tool_output("ask", "docker 環境を使用中の別の worktree から奪います。相手の環境は down されます。")
        return 0
    kind, task_only, cwd = classify(command, inp.get("cwd") or os.getcwd())
    if not kind:
        return 0
    loc = locate(cwd)
    if not loc or (task_only and not has_compose_file(loc["worktree"])):
        return 0

    sid, pid, cfg = inp.get("session_id") or "unknown", owner_pid(), settings(cwd)
    downs, deny, notice = [], None, None
    with locked_state() as state:
        downs += sweep(state)
        now = time.time()
        if kind == "stop":
            # 案件内の上限が 1 のときはコンテナ名を共有しているので、別 worktree から止めると相手の環境が止まる
            others = [h for h in state["holders"] if h["repo"] == loc["repo"] and h["worktree"] != loc["worktree"]]
            if cfg["projectLimit"] == 1 and others and not holder_of(state, loc["worktree"]):
                deny = (f"同じ案件の docker 環境は {describe(others[0], now)} が使用中です。"
                        "この worktree から止めると相手の環境を止めることになるため、実行しませんでした。")
        else:
            b = blockers(state, loc, cfg["globalLimit"], cfg["projectLimit"])
            if b is None or b == []:
                acquire(state, loc, sid, pid)
            else:
                victim = pick_idle(b, now, cfg["takeoverMinutes"])
                if victim:
                    notice = f"{describe(victim, now)} の docker 環境を down して引き継ぎました。"
                    downs.append(evict(state, victim))
                    acquire(state, loc, sid, pid)
                else:
                    enqueue(state, loc, sid, pid, cfg)
                    users = "、".join(describe(h, now) for h in b)
                    deny = (
                        f"docker 環境の同時起動数の上限に達しています（全体 {len(state['holders'])}/{cfg['globalLimit']}、"
                        f"この案件の上限 {cfg['projectLimit']}）。使用中: {users}。\n"
                        "このセッションを待ち行列に登録しました。docker を使わない作業が残っていれば先に進め、"
                        "無ければこのターンを終えてください。空いたら自動で再開を通知します。\n"
                        f"ユーザーが急ぎだと明示している場合に限り `{CLI} takeover` で奪えます（ユーザーの確認が出ます）。"
                    )
    for w in downs:
        down_worktree(w)
    if deny:
        pre_tool_output("deny", deny)
    elif notice:
        emit({"systemMessage": notice})
    return 0


def hook_prompt(inp):
    sid = inp.get("session_id")
    with locked_state() as state:
        if sid in state["tokens"]:
            state["tokens"][sid] += 1  # 動いている Stop の監視を止める
        holder = holder_with_session(state, sid)
        if holder:
            holder["sessions"][sid].update(busy=True, idle_since=None)
    return 0


def hook_stop(inp):
    sid, cwd = inp.get("session_id"), inp.get("cwd") or os.getcwd()
    with locked_state() as state:
        holder, entry = holder_with_session(state, sid), queue_entry(state, sid)
        if not holder and not entry:
            return 0
        token = state["tokens"].get(sid, 0) + 1
        state["tokens"][sid] = token
        if holder:
            holder["sessions"][sid].update(busy=False, idle_since=time.time())
    cfg = settings(cwd)
    deadline = time.time() + WAIT_SECONDS

    while True:
        time.sleep(POLL_SECONDS)
        downs, wake, done = [], None, False
        with locked_state() as state:
            downs += sweep(state)
            now = time.time()
            entry, holder = queue_entry(state, sid), holder_with_session(state, sid)
            if state["tokens"].get(sid) != token:
                done = True
            elif entry:
                first, victim = next_acquirer(state, now, cfg["globalLimit"], cfg["takeoverMinutes"])
                if first is entry:
                    loc = {"worktree": entry["worktree"], "repo": entry["repo"]}
                    note = ""
                    if victim:
                        note = f"（待機中だった {describe(victim, now)} の環境を down しました）"
                        downs.append(evict(state, victim))
                    acquire(state, loc, sid, entry["pid"])
                    wake = (f"docker 環境の順番が回ってきて、{short(loc['worktree'])} で確保しました{note}。"
                            "待機していた docker の作業を再開してください。")
            elif holder:
                if idle_seconds(holder, now) >= cfg["releaseMinutes"] * 60:
                    downs.append(evict(state, holder))
                    done = True
            else:
                done = True
        for w in downs:
            down_worktree(w)
        if wake:
            print(wake, file=sys.stderr)
            return 2
        if done:
            return 0
        if time.time() > deadline:
            with locked_state() as state:
                waiting = queue_entry(state, sid) and state["tokens"].get(sid) == token
            if waiting:
                print("docker 環境はまだ空いていません。ほかに作業が無ければ、このままターンを終えて待機を続けてください。",
                      file=sys.stderr)
                return 2
            return 0


def hook_end(inp):
    # SessionEnd hook は短時間で打ち切られるので、片付けは切り離したプロセスで行う
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "session-end", inp.get("session_id") or ""],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    return 0


def session_end(sid):
    downs = []
    with locked_state() as state:
        state["queue"] = [q for q in state["queue"] if q["sid"] != sid]
        state["tokens"].pop(sid, None)
        holder = holder_with_session(state, sid)
        if holder:
            del holder["sessions"][sid]
            if not holder["sessions"]:
                downs.append(evict(state, holder))
        downs += sweep(state)
    for w in downs:
        down_worktree(w)
    return 0


# ---------------------------------------------------------------- 手動操作


def cmd_status():
    with locked_state() as state:
        downs = sweep(state)
        now = time.time()
        holders, queue = list(state["holders"]), list(state["queue"])
    for w in downs:
        down_worktree(w)
    cfg = settings(os.getcwd())
    project = f"{cfg['projectLimit']}" + (" (global: 全体の上限と同じ)" if cfg.get("projectLimitGlobal") else "")
    print(f"全体の上限: {cfg['globalLimit']}  この場所での案件の上限: {project}  "
          f"引き継ぎ: {cfg['takeoverMinutes']} 分  自動 down: {cfg['releaseMinutes']} 分")
    print("使用中:" if holders else "使用中: なし")
    for h in holders:
        print(f"  {describe(h, now)}  {h['worktree']}")
    if queue:
        print("待ち行列:")
        for i, q in enumerate(queue, 1):
            print(f"  {i}. {short(q['worktree'])}  ({int((now - q['enqueued_at']) // 60)} 分待機)")
    return 0


def cmd_release():
    loc = locate(os.getcwd())
    if not loc:
        print("git リポジトリの中で実行してください", file=sys.stderr)
        return 1
    with locked_state() as state:
        holder = holder_of(state, loc["worktree"])
        if holder:
            evict(state, holder)
    down_worktree(loc["worktree"])
    print(f"{short(loc['worktree'])} の docker 環境を down し、解放しました。")
    return 0


def cmd_takeover(manual=False):
    loc = locate(os.getcwd())
    if not loc:
        print("git リポジトリの中で実行してください", file=sys.stderr)
        return 1
    cfg = settings(os.getcwd())
    downs = []
    with locked_state() as state:
        downs += sweep(state)
        now = time.time()
        entry = next((q for q in state["queue"] if q["worktree"] == loc["worktree"]), None)
        if manual:
            sid, pid = f"manual:{os.getppid()}", os.getppid()
        elif entry:
            sid, pid = entry["sid"], entry["pid"]
        else:
            pid = owner_pid()
            sid = f"cli:{pid}"
        b = blockers(state, loc, cfg["globalLimit"], cfg["projectLimit"])
        victim = pick_any(b, now) if b else None
        if victim:
            print(f"{describe(victim, now)} の docker 環境を down して引き継ぎます。")
            downs.append(evict(state, victim))
        # Claude から実行された場合、本来のセッションは次の docker コマンドで合流するので待機扱いにしておく
        acquire(state, loc, sid, pid, busy=manual or bool(entry), manual=manual)
    for w in downs:
        down_worktree(w)
    print(f"{short(loc['worktree'])} で docker 環境を確保しました。")
    return 0


def cmd_run(argv):
    """手動で docker を使うときのラッパー: docker_lease.py run task admin:up"""
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        print("使い方: docker_lease.py run <command...>", file=sys.stderr)
        return 1
    command = shlex.join(argv)
    kind, task_only, _ = classify(command, os.getcwd())
    loc = locate(os.getcwd())
    if kind and loc and not (task_only and not has_compose_file(loc["worktree"])):
        cfg = settings(os.getcwd())
        sid, pid = f"manual:{os.getppid()}", os.getppid()
        while True:
            downs, blocked = [], None
            with locked_state() as state:
                downs += sweep(state)
                now = time.time()
                if kind == "stop":
                    others = [h for h in state["holders"]
                              if h["repo"] == loc["repo"] and h["worktree"] != loc["worktree"]]
                    if cfg["projectLimit"] == 1 and others and not holder_of(state, loc["worktree"]):
                        blocked = ("stop", [describe(h, now) for h in others])
                else:
                    b = blockers(state, loc, cfg["globalLimit"], cfg["projectLimit"])
                    first, victim = (None, None)
                    if b:
                        enqueue(state, loc, sid, pid, cfg, manual=True)
                        first, victim = next_acquirer(state, now, cfg["globalLimit"], cfg["takeoverMinutes"])
                    if b is None or b == [] or (first and first["sid"] == sid):
                        if victim:
                            print(f"{describe(victim, now)} の docker 環境を down して引き継ぎます。")
                            downs.append(evict(state, victim))
                        acquire(state, loc, sid, pid, manual=True)
                    else:
                        blocked = ("use", [describe(h, now) for h in b])
            for w in downs:
                down_worktree(w)
            if not blocked:
                break
            what, users = blocked
            print(f"docker 環境は使用中です: {'、'.join(users)}")
            if what == "stop":
                ans = input("この worktree から止めると相手の環境が止まります。実行しますか？ [y/N] ").strip().lower()
                if ans == "y":
                    break
                return 1
            ans = input("[t] 奪う / [w] 空くまで待つ / [q] やめる: ").strip().lower()
            if ans == "t":
                cmd_takeover(manual=True)
                break
            if ans == "w":
                print("待機中です (Ctrl-C で中断)...")
                try:
                    while True:
                        time.sleep(POLL_SECONDS)
                        with locked_state() as state:
                            sweep(state)
                            first, _ = next_acquirer(state, time.time(), cfg["globalLimit"], cfg["takeoverMinutes"])
                            if first and first["sid"] == sid:
                                break
                except KeyboardInterrupt:
                    with locked_state() as state:
                        state["queue"] = [q for q in state["queue"] if q["sid"] != sid]
                    return 130
                continue
            with locked_state() as state:
                state["queue"] = [q for q in state["queue"] if q["sid"] != sid]
            return 1
    os.execvp(argv[0], argv)


# ---------------------------------------------------------------- エントリポイント


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 0
    if os.path.exists("/.dockerenv"):
        return 0  # devcontainer の中では管理しない
    name = args[0]
    if name.startswith("hook-"):
        try:
            inp = json.load(sys.stdin)
        except json.JSONDecodeError:
            return 0
        handler = {"hook-pre": hook_pre, "hook-stop": hook_stop,
                   "hook-prompt": hook_prompt, "hook-end": hook_end}.get(name)
        if not handler:
            return 0
        try:
            return handler(inp)
        except Exception as e:  # hook の失敗で Claude の操作を止めない
            log(f"{name} error: {e!r}")
            return 0
    if name == "session-end":
        return session_end(args[1] if len(args) > 1 else "")
    if name == "status":
        return cmd_status()
    if name == "release":
        return cmd_release()
    if name == "takeover":
        return cmd_takeover()
    if name == "run":
        return cmd_run(args[1:])
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())

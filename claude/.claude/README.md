# ~/.claude 設定 (dotfiles 管理分)

このディレクトリは `setup/link.sh` により `~/.claude/` 配下へ symlink される。

## 配線

| ~/.claude/ 内のパス | 実体 | 管理リポジトリ |
| --- | --- | --- |
| `settings.json` | `claude/config/` の common + local から生成 (下記) | dotfiles (このリポ) |
| `hooks/` | `claude/.claude/hooks/` | dotfiles (このリポ) |
| `CLAUDE.md` | `claude/config/` の common + local から生成 (下記) | dotfiles (このリポ) |
| `keybindings.json` | `claude/.claude/keybindings.json` | dotfiles (このリポ) |
| `statusline.sh` | `claude/.claude/statusline.sh` | dotfiles (このリポ) |
| `agents/` | `claude/.claude/agents/` | dotfiles (このリポ) |

symlink はディレクトリ単位 (`hooks/` ごとリンク) なので、`hooks/` にファイルを
追加すると再リンク不要で即 `~/.claude/hooks/` に現れる。

## settings.json / CLAUDE.md の組み立て

この 2 つは symlink ではなく、`setup/claude_config.sh` が `claude/config/` の部品から生成する。
ローカルでもクラウドでも同じ部品を使い、環境ごとに必要なものを重ねる。

| 部品 | 内容 |
| --- | --- |
| `config/common/` | どの環境でも使う設定 (許可リスト、会話・実装・Git・PR レビュー・トークン節約の方針、不要な Read の拒否) |
| `config/local/` | ローカル専用 (hook・ステータスライン・sandbox・mods・GraphQL 前提のレビュー手順など) |
| `config/cloud/` | クラウド専用 (トークン節約の env・effort・deny・ルール) |

- ローカル: `make link` が `common + local` から作り直す。前回の生成後に `~/.claude/settings.json` を直接変えていた (Claude Code の設定変更を含む) 場合は、上書きする前に `settings.json.bak.<日時>` へ退避して差分を表示する。残したい設定は `config/` に移して、もう一度 `make link` を実行する。前回の生成結果は `~/.claude/.settings.generated.json` に保存している
- クラウド: `setup/cloud.sh` が、クラウド環境が置いた設定を残したまま `common + cloud` を重ねる (詳細はトップの README)
- `settings.json` の合成: オブジェクトは再帰的に統合、配列は和集合、それ以外は環境専用が勝つ。`CLAUDE.md` は目印 (`<!-- dotfiles:begin -->`) 付きのブロックで、ブロックの外は触らない

## スキル / エージェント

スキル・エージェント・ユーティリティコマンドは、別リポジトリ
[kaito0079/claude-plugins](https://github.com/kaito0079/claude-plugins) で Claude Code の
プラグイン (`kaito-review` / `kaito-workflow`) として配布している。公開可能な資産と
マシン固有の配線 (`settings.json`・hook 本体・ステータスライン) を分けるため。

このマシンでは、マーケットプレイスからは入れずに、`make link` がプラグインのディレクトリを
`~/.claude/skills/<プラグイン名>/` に実体でコピーする。Claude Code は `~/.claude/skills/` 以下の
`.claude-plugin/plugin.json` を見つけると、プラグイン (`<名前>@skills-dir`) として読み込む。
作業ディレクトリの外を読ませない hook があるプロジェクトでも、スキルの補助ファイル
(`references/` など) を読めるようにするため。

```bash
# 新しいマシン: プラグインのリポジトリを取得してから make link
ghq get kaito0079/claude-plugins
make link

# プラグインを編集したら、make link でコピーし直す (中身が同じなら何もしない)
make link
```

- コピー元は `~/work/github.com/kaito0079/claude-plugins`。別の場所に clone した場合は
  `CLAUDE_PLUGINS_DIR` で指定する
- コピーには印 (`.copied-by-dotfiles`) を置き、印のあるものだけを上書き・削除する
- 同じプラグインをマーケットプレイスからも入れると二重に読み込まれるため、入れない

## サブエージェントの上書き (agents/)

`agents/` には、組み込みのサブエージェントを同じ名前で上書きする定義だけを置く。
プラグインのエージェントは `kaito-review:strict-review` のように名前空間が付き、
組み込みを上書きできないため、ここ (`~/.claude/agents/`) に置く。

| ファイル | 何をするか |
| --- | --- |
| `Explore.md` | 組み込みの Explore を `model: haiku` で動かす。既定ではメイン会話と同じモデル (Opus) で動くが、ファイル探しは単純な作業なので安いモデルで足りる (公式 docs: sub-agents#built-in-subagents)。上書きするとシステムプロンプトも置き換わるため、読み取り専用の指示と道具 (`Read, Grep, Glob, Bash`) を自前で書いている |

クラウドには `agents/` を入れない。サブエージェントの一覧は起動時に読まれ、クラウドでは dotfiles の
コピーが間に合わなかった (CLAUDE.md と settings.json は間に合う)。クラウドで使うエージェントは、
各プロジェクトの `.claude/agents/` に置く (リポジトリに置いた `Explore.md` が組み込みを上書きすることを確認済み)。

## mod

`mods/` に Claude Code の mod (hooks module で画面や挙動を拡張するプラグイン) を置く。
`settings.json` の `env.CLAUDE_CODE_PLUGIN_DIRS` で `~/.claude/mods/<名前>` を指定して読み込む
(複数ある場合は `:` 区切り)。読み込み時に生成される `.claude-plugin/types/` は git 管理外。

| mod | 何をするか |
| --- | --- |
| `md-links` | Claude が Write で作った `.md` を入力欄の上にボタンとして並べ (新しい順に最大 5 件)、押すと `cmux_preview.py markdown` で右のプレビューペインに開く。以前は作成のたびに自動で開いていたが、見ないことも多いため必要なときだけ開く形にした |

## フック一覧

配線は `settings.json` の `hooks` セクション。全フック共通の設計方針:
**best-effort** — 前提条件 (cmux 内・git repo 内など) を満たさなければ黙って
exit 0 し、失敗しても Claude Code の動作を絶対にブロックしない。

| スクリプト | トリガー | 何をするか | 動作条件 |
| --- | --- | --- | --- |
| `cmux_claude_status_pill.py` | SessionStart / UserPromptSubmit / Notification / Stop / SessionEnd | cmux サイドバーの `claude_code` ステータスピル (Running / Needs input) を devcontainer 内で再現する。ホストでは cmux の Claude ラッパーが同じピルを管理するため何もしない | `/.dockerenv` があり `$CMUX_WORKSPACE_ID` と `cmux` CLI がある |
| `cmux_todo_progress.py` | SessionStart / Stop / PostToolUse(TodoWrite) | TodoWrite の完了率 (`done/total`) を cmux サイドバーのプログレスバーに表示。Stop / SessionStart でクリア | `$CMUX_WORKSPACE_ID` と `cmux` CLI がある |
| `cmux_preview.py` | Stop (差分) / mod `md-links` のボタンから呼び出し (markdown) | 右のプレビューペインにタブを積む (下記参照) | `$CMUX_WORKSPACE_ID` と `cmux` CLI がある。差分は git repo 内かつ `cmux enable-browser` 済み |
| `aw_insights_notice.py` | SessionStart | 新しい繰り返し作業の分析レポート (`~/.local/share/aw-insights/report-*.md`) があれば、セッションの開始時に知らせる。レポートごとに 1 回だけで、同時に起動したセッションのうち 1 つだけが知らせる (`.noticed/` に印) | レポートがある |
| `session_end_transcript_mirror.py` | Stop | git worktree で作業中のセッションのトランスクリプトを main worktree の project dir (`~/.claude/projects/<encoded-path>/`) にミラーする。worktree 横断でセッション履歴を一覧できるようにするため | git repo 内かつ main worktree 以外 |
| `docker_lease.py` | PreToolUse(Bash) / Stop (asyncRewake) / UserPromptSubmit / SessionEnd | docker compose 環境の同時起動数を、全体と案件ごとの上限 (`git config docker-lease.globalLimit` / `projectLimit`。既定はどちらも 1。案件を `global` にすると全体と同じ) で制限する。上限に達していれば起動を止めて待ち行列に入れ、Stop hook で空きを監視して、確保できたら Claude を再開させる。待機中の保持者は 10 分で引き継ぎ可能、30 分で自動 down。セッション終了時も down する。手動操作は zsh の `dlease` | git repo 内で docker compose / `task <ns>:<target>` を実行したとき。devcontainer 内では何もしない |
| `cmux_workspace_name_sync.sh` | statusline 描画のたび (`statusline_entry.sh` 経由) | Claude セッション名を cmux ワークスペース名に同期する (下記参照) | `$CMUX_WORKSPACE_ID` と `cmux` CLI と `jq` がある |
| `statusline_entry.sh` | `settings.json` の `statusLine` | statusline の入力 JSON を「表示 (statusline.sh)」と「cmux ワークスペース名同期」に分配するエントリポイント | — |

## プレビューペイン (cmux_preview.py)

左をセッション、右を生成物の確認用として 2 分割に保つ。markdown プレビューも
差分ビューアも右ペインの**タブ**として積み、ペインが増えないようにする。

背景: cmux の `markdown open` も `diff` も既定では split するコマンドなので、
そのままフックに使うとペインが際限なく増える。`cmux open --pane <ref>` は
「同じペインにタブとして開く」挙動なのでこちらを使い、`diff` が別ペインを
作った場合は `move-surface` で右ペインへ寄せる。

| サブコマンド | 挙動 |
| --- | --- |
| `cmux_preview.py markdown <path>` | 右ペインにプレビュータブを追加。同名タブが既にあれば何もしない (ビューアがファイルを監視していて中身は自動更新されるため、開き直すとタブが重複するだけ) |
| `cmux_preview.py diff [cmux diff の引数]` | 未コミットの変更を差分ビューアで表示。古い差分タブは閉じて 1 枚に保つ。変更が無いターンではタブを触らない |

実装上のポイント:

- cmux の ref (`pane:16` など) はインデックスで、サーフェスの開閉のたびに
  振り直される。そのためキャッシュせず毎回 `cmux tree` を読み直し、
  `--id-format both` で得た UUID で対象を指定する。
- 右ペインの判定は「セッション以外で、ターミナルを含まないペイン」。
  ユーザーが手でタブを閉じても次回に作り直されるので自己修復する。
- フォーカスは操作前にフォーカスされていたペインへ戻す。右ペインを見ている
  最中に奪い返さないため。ペイン新規作成時は cmux が遅れてフォーカスを
  当て直すので、少し待ってから戻す。
- 差分は `git diff HEAD` を自前で組み立てて `cmux diff -` に標準入力で渡す。
  `cmux diff --source last-turn` / `--unstaged` は手元で内容が描画されなかった
  ため使っていない。未追跡ファイルは `git diff --no-index` で個別に足している
  (新規作成されたファイルこそ確認したいため)。
- 差分ビューアは cmux の埋め込みブラウザ上で動くため `cmux enable-browser`
  が必要。これはアプリ側の状態で dotfiles には含まれないので、新しいマシンでは
  別途実行する。ターミナルの URL が埋め込みブラウザに横取りされないよう、
  `cmux.json` で `browser.interceptTerminalOpenCommandInCmuxBrowser` と
  `browser.openTerminalLinksInCmuxBrowser` を `false` に固定している。

## docker 環境の同時起動数の制限 (docker_lease.py)

worktree ごとに Claude セッションを立てると、同じ docker compose 環境を取り合ったり、
同時に起動して PC が重くなったりする。`docker_lease.py` は起動できる環境の数を制限し、
空くのを待つセッションを待ち行列で管理する。

### 動き

- Claude が `docker compose up` や `task <ns>:up` などを実行しようとすると、PreToolUse
  hook が枠を取る。上限に達していれば実行を止めて待ち行列に入れる
- 待機しているセッションはターンを終える。Stop hook (asyncRewake) が空きを監視し、
  順番が来たら枠を取ってから Claude を再開させる
- 枠を持つセッションが応答を終えて 10 分経つと、待っている側が確認なしで引き継ぐ
  (相手の環境は down する)。誰も待っていなくても 30 分で自動的に down する
- 相手が作業中のときに奪いたい場合は `docker_lease.py takeover` を使う。
  実行前に確認画面が出る
- セッションの終了時には、その worktree の環境を down する
- 状態は `/tmp/docker-lease/state.json` に、動作の記録は `/tmp/docker-lease/log` に残る

### 上限の設定

上限は git config に書く。案件側の値は `.git/config` に入るので、コミットされず、
その案件の全 worktree で共有される。

| キー | 意味 | 未設定のとき |
| --- | --- | --- |
| `docker-lease.globalLimit` | 全体で同時に起動できる環境の数 | 1 |
| `docker-lease.projectLimit` | 1 つの案件 (リポジトリ) 内で同時に起動できる環境の数。`global` なら `globalLimit` と同じ | 1 |
| `docker-lease.takeoverMinutes` | 待機中の保持者から確認なしで引き継ぐまでの分数 | 10 |
| `docker-lease.releaseMinutes` | 待機中の保持者の環境を自動で down するまでの分数 | 30 |

```sh
git config --global docker-lease.globalLimit 2   # 全体の上限を 2 にする
cd <案件のリポジトリ>
git config docker-lease.projectLimit 2           # この案件は 2 つまで
git config docker-lease.projectLimit global      # この案件は全体の上限まで (全体を変えると追従する)
dlease status                                    # 今の上限・使用中の環境・待ち行列を確認
```

案件の上限を 2 以上 (または `global`) にしてよいのは、worktree ごとにコンテナ名・
ボリューム・ポートが分かれる案件だけ。compose のプロジェクト名 (`-p` や
`COMPOSE_PROJECT_NAME`) やポートが固定されている案件で上げると、同じコンテナを複数の
worktree が作り直し合うか、ポートの衝突で起動に失敗する。並列に対応させる作業をした
案件でだけ設定し、それ以外は未設定 (1) のままにする。

### 手で起動するとき

zsh の `dlease` を通すと、Claude のセッションと同じ枠と待ち行列を使う。

```sh
dlease run task admin:up   # 上限内なら実行。使用中なら 奪う / 待つ / やめる を選ぶ
dlease release             # 今いる worktree の環境を down して枠を返す
```

## cmux ワークスペース名同期の仕組み

背景: cmux のワークスペース名はデフォルトでアクティブなタブの OSC タイトルに
追従するため、複数タブを開いていると実行中コマンドで名前がころころ変わり、
どのワークスペースが何の作業か分からなくなる。

解決: Claude セッションに名前が付いたら、それを cmux ワークスペース名として
固定する。cmux では CLI (`cmux rename-workspace`) で付けた名前は「ユーザー
設定名」として扱われ、OSC タイトルや workspaceAutoNaming に上書きされない
(cmux docs/workspace-auto-naming.md)。

実装上のポイント:

- Claude Code に SessionRename のような hook イベントは無く、hook の stdin
  にもセッション名は含まれない。唯一 **statusline への入力 JSON** に
  `session_name` が含まれる (公式ドキュメント: statusline.md#available-data)。
  そのため statusLine コマンドを `statusline_entry.sh` に差し替え、そこから
  同期スクリプトへ入力を分岐している。
- `session_name` に値が入るのは `/rename` や `claude -n` で明示的に名前を
  付けたとき、または AI 生成タイトルが付いたとき。`dotfiles-82` のような
  自動派生名では空 → 同期しない。
- 前回適用した名前を `~/.claude/.cmux-ws-name-sync/<workspace-id>` に記録し、
  変わったときだけ rename する。これにより cmux 側で手動リネームした名前を
  毎秒塗り潰すことはない (セッション名が次に変わるまで手動名が生きる)。
- 同じワークスペースで複数の名前付き Claude セッションを動かすと後勝ちになる。

## statusline

`settings.json` の `statusLine` → `statusline_entry.sh` → `statusline.sh`
(表示本体: モデル / コンテキスト使用量 / burn rate /
日次・週次・月次トークン集計)。

## 状態ファイル (gitignore 対象・~/.claude 直下)

| パス | 書き手 | 用途 |
| --- | --- | --- |
| `.cmux-ws-name-sync/<workspace-id>` | cmux_workspace_name_sync.sh | 最後に cmux へ適用したワークスペース名 |
| `.sl_session.json` / `.sl_last_state.json` / `.sl_usage_log.csv` / `.sl_compress.json` | statusline.sh | burn rate・使用量集計・圧縮検出 |

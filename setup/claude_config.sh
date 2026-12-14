#!/bin/bash
# ~/.claude/settings.json と ~/.claude/CLAUDE.md を、claude/config/ の部品から組み立てる。
#
#   claude/config/common/  どの環境でも使う設定
#   claude/config/local/   ローカル (Mac) 専用: hook・ステータスライン・sandbox・PR レビュー規約など
#   claude/config/cloud/   Claude Code クラウド専用: トークン節約の env・effort・deny・ルールなど
#
# 使い方: claude_config.sh local | cloud   (何度実行しても同じ結果になる)
#   local: make link から呼ばれる。settings.json は common + local だけで作り直す。
#   cloud: setup/cloud.sh から呼ばれる。クラウド環境が既に置いている設定は残し、common + cloud を重ねる。
#
# settings.json の合成規則: オブジェクトは再帰的に統合、配列は和集合 (順序を保って重複を除く)、
# それ以外は後ろ (環境専用) が勝つ。
set -euo pipefail

MODE="${1:-}"
case "$MODE" in local|cloud) ;; *) echo "使い方: $0 local|cloud" >&2; exit 2 ;; esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${REPO}/claude/config"
CLAUDE_DIR="${HOME}/.claude"
BEGIN="<!-- dotfiles:begin -->"
END="<!-- dotfiles:end -->"

command -v jq >/dev/null || { echo "エラー: jq がありません" >&2; exit 1; }
mkdir -p "$CLAUDE_DIR"

# 以前は settings.json / CLAUDE.md をリポジトリへの symlink にしていた。
# symlink のまま書くとリポジトリ側を壊すので、実ファイルに置き換える。
# cloud モードで symlink を見つけたら、ローカルの ~/.claude に誤って実行したとみなして止める。
for f in settings.json CLAUDE.md; do
    if [ -L "${CLAUDE_DIR}/${f}" ]; then
        if [ "$MODE" = cloud ]; then
            echo "エラー: ~/.claude/${f} は symlink です。ローカルでは make link を使ってください" >&2
            exit 1
        fi
        rm -f "${CLAUDE_DIR}/${f}"
    fi
done

# --- settings.json ---------------------------------------------------------
settings="${CLAUDE_DIR}/settings.json"
tmp="$(mktemp)"
base='{}'
if [ "$MODE" = cloud ] && [ -s "$settings" ]; then base="$(cat "$settings")"; fi
jq -n --argjson base "$base" \
    --slurpfile common "${CONF}/common/settings.json" \
    --slurpfile env "${CONF}/${MODE}/settings.json" '
  def uniq: reduce .[] as $x ([]; if index([$x]) then . else . + [$x] end);
  def merge(a; b):
    if (a|type) == "object" and (b|type) == "object" then
      reduce (b | keys_unsorted[]) as $k (a; .[$k] = (if has($k) then merge(.[$k]; b[$k]) else b[$k] end))
    elif (a|type) == "array" and (b|type) == "array" then (a + b) | uniq
    else b end;
  merge(merge($base; $common[0]); $env[0])
' > "$tmp"
# ローカルは作り直すので、前回の生成後に手で (または Claude Code の設定変更で) 足した内容が消える。
# 前回の生成結果 (snapshot) と今のファイルが違うときだけ、退避して差分を見せる。
# リポジトリ側を直しただけの再生成では何も出さない。
snapshot="${CLAUDE_DIR}/.settings.generated.json"
if [ "$MODE" = local ] && [ -f "$settings" ]; then
    if [ ! -f "$snapshot" ]; then
        drift="(前回の生成結果がないため、差分は出せません)"
    elif ! diff -q <(jq -S . "$snapshot") <(jq -S . "$settings") >/dev/null 2>&1; then
        drift="$(diff -u --label 前回の生成結果 --label 今のファイル <(jq -S . "$snapshot") <(jq -S . "$settings") || true)"
    else
        drift=""
    fi
    if [ -n "$drift" ]; then
        backup="${settings}.bak.$(date +%Y%m%d%H%M%S)"
        cp "$settings" "$backup"
        echo "⚠️  ~/.claude/settings.json に、前回の生成後の変更があります。上書きする前に ~${backup#"$HOME"} へ退避しました:"
        echo "$drift"
        echo "   残したい設定は claude/config/ の settings.json に移してから、もう一度 make link を実行してください。"
    fi
fi
mv "$tmp" "$settings"
[ "$MODE" = local ] && cp "$settings" "$snapshot"

# --- CLAUDE.md -------------------------------------------------------------
# 目印付きのブロックとして common + 環境専用を書く。ブロックの外 (手で足した内容など) は触らない。
claude_md="${CLAUDE_DIR}/CLAUDE.md"
touch "$claude_md"
tmp="$(mktemp)"
# 取り除いた跡の空行は末尾から削る (実行のたびに空行が増えないようにする)。
awk -v b="$BEGIN" -v e="$END" '$0==b{skip=1} !skip{print} $0==e{skip=0}' "$claude_md" \
    | awk '{l[NR]=$0} END{n=NR; while(n>0 && l[n]=="") n--; for(i=1;i<=n;i++) print l[i]}' > "$tmp"
{
    [ -s "$tmp" ] && echo
    echo "$BEGIN"
    cat "${CONF}/common/CLAUDE.md"
    echo
    cat "${CONF}/${MODE}/CLAUDE.md"
    echo "$END"
} >> "$tmp"
mv "$tmp" "$claude_md"

# --- agents ----------------------------------------------------------------
# ローカルは link.sh が agents/ ごと symlink する。クラウドはコピーする。
if [ "$MODE" = cloud ]; then
    mkdir -p "${CLAUDE_DIR}/agents"
    cp "${REPO}/claude/.claude/agents/"*.md "${CLAUDE_DIR}/agents/"
fi

echo "  生成  ~/.claude/settings.json, ~/.claude/CLAUDE.md (${MODE})"

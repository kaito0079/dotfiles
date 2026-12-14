#!/bin/bash
# Claude Code のクラウド環境 (Linux コンテナ) に、dotfiles の Claude 設定のうち
# トークン節約に効くものだけを入れる。何度実行しても同じ結果になる。
#
# 入れるもの (~/.claude/ = ユーザー設定なので、どのプロジェクトのセッションにも効く):
#   - settings.json : cloud/settings.json (env・effort・deny) と、claude/.claude/settings.json の
#                     permissions.allow (読み取り系コマンドの許可 = 確認待ちの往復を減らす) を既存の設定にマージ
#   - CLAUDE.md     : cloud/CLAUDE.md を目印付きのブロックとして追記・更新 (ブロック外は触らない)
#   - agents/Explore.md : 探索サブエージェントを haiku で動かす
#
# 入れないもの: cmux / docker lease / ステータスライン等の hook (ローカル Mac 専用)、
#               プラグインのスキル (一覧が毎回のコンテキストに載るため)
#
# 使い方 (環境の setup script に 1 行で書く。README.md の「クラウド環境」を参照):
#   git clone --depth 1 https://github.com/kaito0079/dotfiles ~/.dotfiles && bash ~/.dotfiles/setup/cloud.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLAUDE_DIR="${HOME}/.claude"
BEGIN="<!-- dotfiles-cloud:begin -->"
END="<!-- dotfiles-cloud:end -->"

# ローカルの ~/.claude は dotfiles への symlink。ここでマージするとリポジトリ側を書き換えてしまう。
if [ "$(uname)" = "Darwin" ] || [ -L "${CLAUDE_DIR}/settings.json" ] || [ -L "${CLAUDE_DIR}/CLAUDE.md" ]; then
    echo "エラー: ローカル環境の ~/.claude (dotfiles への symlink) には使えません。make link を使ってください" >&2
    exit 1
fi
command -v jq >/dev/null || { echo "エラー: jq がありません (apt-get install -y jq)" >&2; exit 1; }

mkdir -p "${CLAUDE_DIR}/agents"

# --- settings.json ---------------------------------------------------------
settings="${CLAUDE_DIR}/settings.json"
[ -s "$settings" ] || echo '{}' > "$settings"
tmp="$(mktemp)"
# cloud/settings.json を既存設定に上書きマージし、配列 (allow / deny) は和集合にする。
jq -s '
  .[0] as $base | .[1] as $cloud | .[2] as $shared
  | ($base * $cloud)
  | .permissions.allow = ((($base.permissions.allow // []) + ($shared.permissions.allow // [])) | unique)
  | .permissions.deny  = ((($base.permissions.deny  // []) + ($cloud.permissions.deny  // [])) | unique)
' "$settings" "${REPO}/cloud/settings.json" "${REPO}/claude/.claude/settings.json" > "$tmp"
mv "$tmp" "$settings"

# --- CLAUDE.md -------------------------------------------------------------
claude_md="${CLAUDE_DIR}/CLAUDE.md"
touch "$claude_md"
tmp="$(mktemp)"
# 既存のブロックを取り除き (ブロック外はそのまま)、最新のブロックを末尾に付け直す。
# 取り除いた跡の空行は末尾から削る (実行のたびに空行が増えないようにする)。
awk -v b="$BEGIN" -v e="$END" '$0==b{skip=1} !skip{print} $0==e{skip=0}' "$claude_md" \
    | awk '{l[NR]=$0} END{n=NR; while(n>0 && l[n]=="") n--; for(i=1;i<=n;i++) print l[i]}' > "$tmp"
{ [ -s "$tmp" ] && echo; echo "$BEGIN"; cat "${REPO}/cloud/CLAUDE.md"; echo "$END"; } >> "$tmp"
mv "$tmp" "$claude_md"

# --- agents ----------------------------------------------------------------
cp "${REPO}/claude/.claude/agents/Explore.md" "${CLAUDE_DIR}/agents/Explore.md"

echo "dotfiles (cloud): ~/.claude に settings.json / CLAUDE.md / agents/Explore.md を反映しました"

#!/bin/bash
# Claude Code のクラウド環境 (Linux コンテナ) に、dotfiles の Claude 設定を入れる。
# 実際の組み立ては claude_config.sh (common + cloud)。環境の setup script に 1 行で書く:
#   git clone --depth 1 https://github.com/kaito0079/dotfiles ~/.dotfiles && bash ~/.dotfiles/setup/cloud.sh
set -euo pipefail

if [ "$(uname)" = "Darwin" ]; then
    echo "エラー: ローカル環境には使えません。make link を使ってください" >&2
    exit 1
fi
exec bash "$(dirname "${BASH_SOURCE[0]}")/claude_config.sh" cloud

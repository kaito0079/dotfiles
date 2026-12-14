# dotfiles

## 概要

このリポジトリは、macOSの開発環境を自動的にセットアップするための設定ファイルとスクリプトを含んでいます。

## 必要条件

- macOS
- Git
- Homebrew

## インストール方法

1. リポジトリをクローンします。

```shell
git clone https://github.com/kaito0079/dotfiles
cd dotfiles
```

2. セットアップを実行します。

```shell
make
```

このコマンドは以下の処理を順番に実行します：
- `init`: 初期設定の実行
- `link`: ドットファイルのシンボリックリンク作成
- `defaults`: macOSのシステム設定
- `brew`: Homebrewを使用したアプリケーションのインストール

## 更新方法

リポジトリの更新を適用するには、以下のコマンドを実行します。

```shell
cd dotfiles
make update
```

## ディレクトリ構成

ツール 1 つにつき 1 ディレクトリ（パッケージ）で管理する。パッケージの中は
`$HOME` からの相対パスをそのまま再現しているので、リポジトリを見ればどのツールの
設定がどこに配置されるか分かる。

```
zsh/.zshrc                    →  ~/.zshrc
git/.gitconfig                →  ~/.gitconfig
cmux/.config/cmux/cmux.json   →  ~/.config/cmux/cmux.json
claude/.claude/settings.json  →  ~/.claude/settings.json
```

- **パッケージ**: `zsh` `git` `claude` `cmux` `ghostty` `nvim` `tmux` `vim` `homebrew` `hammerspoon` `activitywatch`
  - `setup/link.sh` がパッケージ直下のドットエントリを `$HOME` へ symlink する
  - ドットで始まらないファイル（`zsh/aliases.zsh`、`zsh/mac.zsh`）はリンクされず、
    `.zshrc` から `source ~/dotfiles/zsh/...` とパス指定で読み込む
  - `.darwin-only` を置いたパッケージ（`cmux` `homebrew` `hammerspoon` `activitywatch`）は macOS 以外ではリンクされない
  - リンク先に**実ファイルがある場合は `.bak.<日時>` に退避**してから張る。新しいマシンで
    OS やインストーラが用意した `~/.zshrc` などを失わないため。`make link` は末尾に
    `作成 / 更新 / 変更なし / 退避 / 削除` の件数を出すので、意図しない変化に気づける
  - `make unlink` で解除できる。対象はリポジトリを指す symlink と、`make link` が
    コピーした Claude Code のプラグインのみで、それ以外の実ファイルやリンク先の実体には触れない
- `setup/`: セットアップ用のシェルスクリプト（`make` から呼ばれる）
- Claude Code のスキル / エージェントは別リポジトリ [kaito0079/claude-plugins](https://github.com/kaito0079/claude-plugins)
  でプラグインとして配布している。`ghq get kaito0079/claude-plugins` で取得しておくと、`make link` が
  各プラグインを `~/.claude/skills/<プラグイン名>/` にコピーする（詳細は `claude/.claude/README.md`）

## 繰り返し作業の分析 (ActivityWatch)

ActivityWatch の記録・zsh のコマンド記録・Hammerspoon の入力記録・Claude Code の
トランスクリプトを 2 週間ごとに集計し、繰り返している作業をショートカットやコマンドにする案を Claude に書かせる。
`activitywatch/` はリンク対象のドットエントリを持たず、`setup.sh` で LaunchAgent を
登録して使う。

```shell
activitywatch/setup.sh        # LaunchAgent を登録する (初回・スクリプトの場所を変えたとき)
activitywatch/aw-insights.sh  # 今すぐ分析する (直近 14 日分。--days 7 で期間を変える)
```

| ファイル | 役割 |
|---|---|
| `aw-collect.py` | 直近 N 日の記録を、回数・時間・切り替え順の JSON に集計する (ウィンドウは離席中を除く、コマンドの並びはタブ・セッションごとに数える) |
| `aw-insights.sh` | 集計結果を `claude -p` (読み取り専用ツールのみ) に渡してレポートを書かせる |
| `insights-prompt.md` | Claude への指示。出力形式や参照する設定ファイルはここで変える |
| `aw-prune.py` | 90 日より古い記録を毎日削除する |
| `hammerspoon/.hammerspoon/app-keys.lua` | アプリ切り替え・よく開く URL・検索のショートカット (⌃⌘ + キー)。分析の提案はここへの追加として出る |
| `hammerspoon/.hammerspoon/input-log.lua` | アプリをどうやって切り替えたか (ショートカット / Raycast / マウスなど) と、修飾キー付きの組み合わせの回数を記録する |
| `zsh/.config/zsh/aw-cmdlog.zsh` | 実行したコマンドを、どの cmux タブで打ったかと一緒に 1 回ごとに記録する (履歴は重複を消すため別に取る) |

- 出力先は `~/.local/share/aw-insights/`（`report-<日付>.md`、`summary-<日付>.json`、`commands.tsv`、`switches.tsv`、`combos.tsv`）。
  ウィンドウタイトルやコマンドがそのまま入るため、リポジトリの外に置く
- Claude のトランスクリプトは `~/.claude/projects/*/*.jsonl` を読むだけで、新たに記録はしない
- 実行ログは `~/Library/Logs/aw-insights.log` と `aw-prune.log`
- レポートができたら macOS の通知を出し、次に Claude Code を開いたときにも 1 回だけ知らせる
  (`claude/.claude/hooks/aw_insights_notice.py`)
- `activitywatch/.env` (git 管理外) に `AW_SLACK_CHANNEL=<チャンネル ID>` を書いておくと、概要と提案の見出しを
  claude.ai の Slack コネクタで投稿する (Slack アプリやトークンは不要)
- ブラウザの記録には、各ブラウザに ActivityWatch の Web Watcher 拡張を入れる必要がある (Brewfile では入らない)
- 先頭を空白にしたコマンドは記録されない
- 入力の記録は修飾キー付きの組み合わせだけで、文字入力・セキュア入力中の入力・クリックの座標は残さない

## 参考資料

- [Macの環境をdotfilesでセットアップしてみた改](https://zenn.dev/tsukuboshi/articles/6e82aef942d9af)
- [Macの環境をdotfilesでセットアップしてみた \| DevelopersIO](https://dev.classmethod.jp/articles/joined-mac-dotfiles-customize/)

## クラウド環境 (Claude Code on the web)

Claude Code のクラウドセッションでも、トークン節約に効く設定だけを使えます。
cmux / docker lease などローカル Mac 専用の hook は入れません。

環境 (Settings の Environments) の **setup script** に次の 1 行を書くと、その環境を使う
すべてのプロジェクトのセッションに `~/.claude` の設定が入ります。

```shell
git clone --depth 1 https://github.com/kaito0079/dotfiles ~/.dotfiles && bash ~/.dotfiles/setup/cloud.sh
```

`setup/cloud.sh` が行うこと (何度実行しても同じ結果。既存の設定は残してマージします):

| 反映先 | 内容 |
| --- | --- |
| `~/.claude/settings.json` | `cloud/settings.json` (テレメトリ等の無効化・`effortLevel: medium`・出力スタイル既定・`node_modules` 等の Read 拒否) と、`claude/.claude/settings.json` の読み取り系 `permissions.allow` |
| `~/.claude/CLAUDE.md` | `cloud/CLAUDE.md` (トークン節約ルール) を目印付きブロックで追記・更新。ブロック外は触らない |
| `~/.claude/agents/Explore.md` | 探索サブエージェントを haiku で動かす |

- 設定を変えたいときは `cloud/` を編集して push する。新しいコンテナが作られるたびに最新が入る
- ローカル (symlink 済みの `~/.claude`) では実行を拒否する
- プラグインのスキルは入れない (スキル一覧が毎回のコンテキストに載るため)

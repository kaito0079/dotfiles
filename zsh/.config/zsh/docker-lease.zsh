# docker-lease.zsh
# docker compose 環境の同時起動数の制限 (~/.claude/hooks/docker_lease.py) を手動操作から使う
#
# Claude Code のセッションは hook で自動的に管理される。手で起動するときもこの関数を通すと、
# 同じ上限・待ち行列に参加できる。
#
# 使い方:
#   dlease run task admin:up    上限内なら実行。使用中なら 奪う / 待つ / やめる を選ぶ
#   dlease status               使用中の環境と待ち行列を表示
#   dlease release              今いる worktree の環境を down して解放
#
# 上限の変更 (git config):
#   git config --global docker-lease.globalLimit 2   全体の上限
#   git config docker-lease.projectLimit 2           案件の上限 (案件のリポジトリ内で実行。既定 1。global で全体の上限と同じ)

dlease() {
    python3 ~/.claude/hooks/docker_lease.py "$@"
}

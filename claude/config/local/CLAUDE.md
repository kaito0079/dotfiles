## ローカル専用

- 通常のコミットでは、メッセージに `Co-Authored-By` 行や 🤖 等の Claude クレジット表記は付けない。ただし commit-helper のような専用スキル経由でコミットする場合は、そのスキルの規約に従う（クレジット行の付与を妨げない）。

### PR レビュー

- PENDING のレビューコメントは REST の PATCH では更新できない（404 になる）。GraphQL の `updatePullRequestReviewComment` を使う。

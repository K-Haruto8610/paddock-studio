#!/bin/sh
# エージェント起動前検査: main直接作業と古いツリーでの作業を止める
set -e
branch=$(git branch --show-current)
if [ "$branch" = "main" ]; then echo "NG: mainで直接作業しない。ブランチ/worktreeを作ること" >&2; exit 1; fi
git fetch origin -q 2>/dev/null || true
behind=$(git rev-list --count HEAD..origin/main 2>/dev/null || echo 0)
if [ "$behind" -gt 0 ]; then echo "NG: origin/mainより $behind コミット遅れている" >&2; exit 1; fi
echo "起動前検査OK: branch=$branch HEAD=$(git rev-parse --short HEAD)"

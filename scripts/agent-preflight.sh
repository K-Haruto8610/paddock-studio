#!/bin/sh
# 起動前に、作業ブランチが最新の main を含むことを確認する。
set -eu

stop() {
    echo "NG: $*" >&2
    exit 1
}

[ "$#" -eq 0 ] || stop "引数は指定できません"
ref=$(git symbolic-ref --quiet HEAD) || stop "detached HEAD または Git 作業ツリー外です"
case "$ref" in
    refs/heads/main) stop "main では直接作業できません。専用ブランチを作成してください" ;;
    refs/heads/*) branch=${ref#refs/heads/} ;;
    *) stop "作業ブランチを確認できません: $ref" ;;
esac

# 単一ブランチのクローンでも更新先を明示し、取得失敗時は既存の追跡参照を使わない。
git fetch --quiet --no-tags origin '+refs/heads/main:refs/remotes/origin/main' ||
    stop "git fetch に失敗しました。最新の origin/main を確認できません"
head=$(git rev-parse --verify 'HEAD^{commit}') || stop "HEAD のコミットがありません"
main=$(git rev-parse --verify 'refs/remotes/origin/main^{commit}') || stop "origin/main がありません"
if git merge-base --is-ancestor "$main" "$head"; then
    echo "起動前検査OK: branch=$branch HEAD=$head origin/main=$main"
elif [ "$?" -eq 1 ]; then
    stop "古いツリーです。HEAD=$head は最新の origin/main=$main を含みません"
else
    stop "origin/main と HEAD の履歴を照合できません"
fi

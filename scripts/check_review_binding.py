"""PR の検収が、今の PR の先端コミットに対するものかを検査する（GitHub Actions の review-binding）。

検収者は PR 本文に 1 行 `検収: <40 桁の SHA>` を書く（書き換えた本文は edited で再検査される）。
最後に書かれた SHA が PR の先端と一致しなければ失敗。検収の後に push すると先端が変わるので、検収をやり直す。
本文は環境変数から読む（コマンド引数に PR 本文を入れない）。
"""
import argparse
import os
import re
import sys

LINE = re.compile(r"^[ \t]*検収[:：][ \t]*([0-9a-f]{40})[ \t]*$", re.M)


def judge(body, head):
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return f"PR の先端 SHA が不正: {head!r}"
    found = LINE.findall(body or "")
    if not found:
        return "PR 本文に「検収: <40 桁の SHA>」が無い（未検収）"
    if found[-1] != head:
        return f"検収した版 {found[-1][:7]} と PR の先端 {head[:7]} が違う。検収後の変更を検収し直す"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--head", required=True, help="PR の先端コミット（40 桁）")
    parser.add_argument("--body-env", required=True, help="PR 本文を入れた環境変数の名前")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if args.body_env not in os.environ:
        sys.exit(f"NG 環境変数 {args.body_env} が無い")
    error = judge(os.environ[args.body_env], args.head)
    if error:
        sys.exit(f"NG {error}")
    print(f"PASS: 検収した版と PR の先端が一致（{args.head[:7]}）")


if __name__ == "__main__":
    main()

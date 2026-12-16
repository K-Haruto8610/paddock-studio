"""状態表の「完了・合格・取り込み済み」に、成果物の識別子が添えてあるかを検査する。

対象は Git 管理の Markdown（docs/archive/ を除く）のうち、見出しに「状態」列がある表。
その表の行で、完了を主張するセルは次のどれかを同じセルに書く（書式は docs/change-harness.md 4 節）。

  成果物：`path`           Git 内のパス。提出版のツリーにあること。公式ラップの JSON は索引にも載っていること
  版：`SHA` `path` …       コミットと対象ファイル。SHA が提出版の祖先で、ファイルが提出版にあること。
                           SHA 以後に対象ファイルが変わっていれば一覧にする（失敗にはしない）
  保存先：`path` sha256 `hex`  Git 管理外の動画・ログ。形式だけを見る。Git 管理のファイルは書けない（blob ID で書く）

標準ライブラリだけで動く。読み取るのは指定した版（--rev）の Git の中身だけで、作業ツリーのファイルは読まない。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import PurePosixPath

# 否定（未完了・不合格）と、条件・予定（完了条件・合格後・検収待ち）は主張に数えない。
CLAIM = re.compile(r"(?<![未不])(完了|合格|取り込み済|取り込み・照合済|照合済|検収済|承認済)"
                   r"(?!待ち|条件|後|前|まで|にしない|に含めない|の前提|扱いにしない)")
MARK = re.compile(r"(?<![一-龯ぁ-んァ-ヶ])(成果物|版|保存先)[：:]\s*((?:`[^`]+`[\s、,]*(?:sha256[\s、,]*)?)+)")
TOKEN = re.compile(r"`([^`]+)`")
LAPS = re.compile(r"data/laps-official/(\d{16})\.json")


class Repo:
    def __init__(self, root, rev):
        self.root = root
        self.rev = self.git("rev-parse", "--verify", f"{rev}^{{commit}}").strip()
        listing = self.git("ls-tree", "-r", "-z", "--name-only", self.rev)
        self.tree = {p for p in listing.split("\0") if p}

    def git(self, *args, check=True):
        result = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        if check and result.returncode:
            raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout if check else result

    def show(self, path):
        return self.git("show", f"{self.rev}:{path}")


def status_rows(text):
    """「状態」列を持つ表の本文の行を、行番号とセルの並びで返す。"""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            i += 1
            continue
        start = i
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            i += 1
        block = lines[start:i]
        header = [c.strip().strip("*") for c in block[0].strip().strip("|").split("|")]
        if "状態" not in header or len(block) < 2:
            continue
        for offset, line in enumerate(block[2:], start=start + 3):
            yield offset, [c.strip() for c in line.strip().strip("|").split("|")]


def check_cell(repo, cell):
    """主張のあるセルを検査し、(誤り, 情報) を返す。"""
    errors, notes = [], []
    marks = MARK.findall(cell)
    if not marks:
        return ["完了の主張に識別子（成果物：・版：・保存先：）がない"], notes
    for kind, body in marks:
        tokens = TOKEN.findall(body)
        if kind == "成果物":
            for path in tokens:
                if path not in repo.tree:
                    errors.append(f"成果物 {path} が提出版 {repo.rev[:7]} に無い")
                    continue
                m = LAPS.fullmatch(path)
                if m:
                    index = json.loads(repo.show("data/laps-official/index.json"))
                    files = {r.get("file") for r in index.get("races", [])}
                    if f"{m.group(1)}.json" not in files:
                        errors.append(f"{path} が data/laps-official/index.json に載っていない")
        elif kind == "版":
            if len(tokens) < 2 or not re.fullmatch(r"[0-9a-f]{7,40}", tokens[0]):
                errors.append("版：はコミット SHA と対象ファイルを書く")
                continue
            sha, paths = tokens[0], tokens[1:]
            found = repo.git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", check=False)
            if found.returncode:
                errors.append(f"コミット {sha} が見つからない")
                continue
            full = found.stdout.strip()
            if repo.git("merge-base", "--is-ancestor", full, repo.rev, check=False).returncode:
                errors.append(f"コミット {sha} が提出版 {repo.rev[:7]} の祖先ではない")
                continue
            missing = [p for p in paths if p not in repo.tree]
            if missing:
                errors.append(f"版 {sha} の対象 {', '.join(missing)} が提出版に無い")
                continue
            changed = repo.git("diff", "--name-only", full, repo.rev, "--", *paths).split()
            if changed:
                notes.append(f"版 {sha} 以後に変更あり: {', '.join(changed)}")
        else:
            if len(tokens) != 2 or not re.fullmatch(r"[0-9a-f]{64}", tokens[1]):
                errors.append("保存先：はパスと SHA-256（64 桁の小文字 16 進）を書く")
            elif PurePosixPath(tokens[0]).as_posix() in repo.tree:
                errors.append(f"{tokens[0]} は Git 管理のファイル。保存先：ではなく成果物：か版：で書く"
                              "（作業ファイルの SHA-256 は改行の変換で Git の中身と合わなくなる）")
    return errors, notes


def check(repo, files):
    errors, notes = [], []
    for name in files:
        for line, cells in status_rows(repo.show(name)):
            for cell in cells:
                if not CLAIM.search(cell):
                    continue
                bad, info = check_cell(repo, cell)
                errors += [f"{name}:{line}: {e}" for e in bad]
                notes += [f"{name}:{line}: {n}" for n in info]
    return errors, notes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rev", default="HEAD", help="検査する版（提出するコミット）")
    parser.add_argument("files", nargs="*", help="省略時は Git 管理の Markdown 全部（docs/archive/ を除く）")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                          check=True).stdout.strip()
    repo = Repo(root, args.rev)
    files = args.files or sorted(p for p in repo.tree if p.endswith(".md")
                                 and not p.startswith(("docs/archive/", "node_modules/")))
    errors, notes = check(repo, files)
    for n in notes:
        print(f"情報 {n}")
    if errors:
        sys.exit("\n".join(f"NG {e}" for e in errors))
    print(f"PASS: 状態表の完了の主張 {len(files)} ファイルに識別子あり（{repo.rev[:7]}）")


if __name__ == "__main__":
    main()

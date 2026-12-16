"""報告が「合格」とした検査を、提出版だけで再実行できるかを確かめる。

報告（Markdown）には、再実行する検査を ```paddock-checks の囲みに 1 行 1 件の JSON で書く（書式は docs/change-harness.md 4 節）。

  {"id": "contracts", "env": "ci", "argv": ["python", "scripts/check_contracts.py"]}
  {"id": "films", "env": "machine", "argv": ["python", "scripts/video_polish/recheck.py", "..."],
   "inputs": [{"path": "outputs/video/a.mp4", "sha256": "<64 桁>"}, {"db": "mykeiba", "last_date": "2026-12-14", "rows": 123}]}

env は ci（DB・GPU・制作機のファイルを使わない。CI が毎回空の checkout で実行する）か machine（検収者が制作機で実行する）。

  lint                 全報告の囲みの形式と、Python の import が提出版の Git ツリーでたどれるかを検査する（静的）
  ci                   env が ci の検査を、今の checkout で実行する（CI 用）
  worktree --sha SHA --report FILE [--inputs-root DIR]
                       SHA を空の作業場所（git worktree add --detach）に展開し、ジャンクション・リンクが無いことと
                       外部入力のハッシュを確かめてから、その報告の検査を全部実行する（検収者用）
"""
import argparse
import ast
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile

FENCE = re.compile(r"^```paddock-checks[ \t]*\n(.*?)^```", re.M | re.S)
ENVS = ("ci", "machine")
# requirements.txt の配布名と import 名が違うもの。torch は docs/python-env.md の手順で別に入れる。
IMPORT_NAMES = {"opencv-python-headless": "cv2", "opencv-python": "cv2", "pillow": "PIL",
                "scikit-learn": "sklearn", "pyro-ppl": "pyro", "python-dotenv": "dotenv", "pymysql": "pymysql"}
SEPARATE = {"torch"}


class CheckError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise CheckError(message)


def git(root, *args):
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    require(result.returncode == 0, f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


class Tree:
    """提出版の Git ツリー。ファイルの中身もその版から読む。"""

    def __init__(self, root, rev):
        self.root = Path(root)
        self.rev = git(root, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()
        self.files = {p for p in git(root, "ls-tree", "-r", "-z", "--name-only", self.rev).split("\0") if p}

    def read(self, path):
        return git(self.root, "show", f"{self.rev}:{path}")

    def third_party(self):
        names = set(SEPARATE)
        if "requirements.txt" in self.files:
            for line in self.read("requirements.txt").splitlines():
                m = re.match(r"\s*([A-Za-z0-9_.-]+)\s*==", line)
                if m:
                    dist = m.group(1).lower()
                    names.add(IMPORT_NAMES.get(dist, dist.replace("-", "_")))
        return names


def parse_block(text, where):
    entries = []
    for block in FENCE.findall(text):
        for n, line in enumerate(block.splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                raise CheckError(f"{where}: paddock-checks の {n} 行目が JSON ではない") from None
            validate(entry, where)
            entries.append(entry)
    ids = [e["id"] for e in entries]
    require(len(ids) == len(set(ids)), f"{where}: 検査 ID が重複している")
    return entries


def validate(entry, where):
    require(isinstance(entry, dict), f"{where}: 検査はオブジェクトで書く")
    keys = set(entry)
    require({"id", "env", "argv"} <= keys <= {"id", "env", "argv", "inputs"}, f"{where}: 項目は id・env・argv・inputs")
    require(isinstance(entry["id"], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", entry["id"]),
            f"{where}: 検査 ID が不正")
    name = f"{where} {entry['id']}"
    require(entry["env"] in ENVS, f"{name}: env は ci か machine")
    argv = entry["argv"]
    require(isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv),
            f"{name}: argv は空でない文字列の配列")
    require(not (PureWindowsPath(argv[0]).is_absolute() or PurePosixPath(argv[0]).is_absolute()),
            f"{name}: argv[0] に制作機の絶対パスを書かない")
    if entry["env"] == "ci":
        require(not entry.get("inputs"), f"{name}: ci の検査は外部入力を持たない（使うなら machine）")
    else:
        require(isinstance(entry.get("inputs"), list), f"{name}: machine の検査は inputs を書く（無ければ []）")
        for item in entry["inputs"]:
            if isinstance(item, dict) and set(item) == {"path", "sha256"}:
                require(isinstance(item["path"], str) and item["path"]
                        and re.fullmatch(r"[0-9a-f]{64}", str(item["sha256"])), f"{name}: 入力のパスと SHA-256 が不正")
            elif isinstance(item, dict) and set(item) == {"db", "last_date", "rows"}:
                require(isinstance(item["db"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(item["last_date"]))
                        and type(item["rows"]) is int and item["rows"] > 0, f"{name}: DB の識別子は名前・最終日・行数")
            else:
                raise CheckError(f"{name}: 入力は {{path, sha256}} か {{db, last_date, rows}}")


def scripts_of(argv, tree):
    """argv が実行する Python のファイル（提出版のパス）を返す。"""
    found = []
    for i, arg in enumerate(argv):
        posix = PurePosixPath(arg.replace("\\", "/")).as_posix()
        if arg.endswith(".py") and not any(c in arg for c in "*?[") and argv[i - 1:i] not in (["-p"], ["-s"]):
            found.append(posix)
        if arg == "-m" and i + 1 < len(argv) and argv[i + 1] != "unittest":
            mod = argv[i + 1].replace(".", "/")
            found.append(mod + ".py" if mod + ".py" in tree.files else mod + "/__main__.py")
    if "unittest" in argv and "discover" in argv:
        start = argv[argv.index("-s") + 1] if "-s" in argv else "."
        pattern = argv[argv.index("-p") + 1] if "-p" in argv else "test*.py"
        start = PurePosixPath(start.replace("\\", "/")).as_posix().strip("./") or ""
        found += [p for p in tree.files if p.startswith(start + "/" if start else "")
                  and fnmatch.fnmatch(PurePosixPath(p).name, pattern)]
    return found


def path_inserts(module):
    """sys.path.insert/append に文字列で渡した場所（実行場所からの相対）を返す。"""
    dirs = []
    for node in ast.walk(module):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("insert", "append") and ast.unparse(node.func.value) == "sys.path"):
            arg = node.args[-1] if node.args else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                dirs.append(PurePosixPath(arg.value.replace("\\", "/")).as_posix().strip("./"))
    return dirs


def trace(script, tree, allowed, root, seen=None, via=None):
    """script から読み込むローカルの .py が、すべて提出版にあるかを確かめる。誤りの一覧を返す。"""
    seen = set() if seen is None else seen
    if script in seen:
        return []
    seen.add(script)
    where = f"{script}" + (f"（{via} から）" if via else "")
    if script not in tree.files:
        local = (Path(root) / script).is_file()
        return [f"{where} が提出版 {tree.rev[:7]} に無い" + ("（作業ツリーにだけある）" if local else "")]
    try:
        module = ast.parse(tree.read(script))
    except SyntaxError as error:
        return [f"{script}: 構文エラー {error.msg}"]
    here = PurePosixPath(script).parent.as_posix()
    dirs = [here if here != "." else "", ""] + path_inserts(module)
    errors = []
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            names = [(a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "", node.level)]
        else:
            continue
        for name, level in names:
            if level:
                base = PurePosixPath(script).parents[level - 1].as_posix()
                base = "" if base == "." else base
                parts = [base] + ([name.replace(".", "/")] if name else [])
                stem = "/".join(p for p in parts if p)
                cands = [stem + ".py", stem + "/__init__.py"] if name else [stem + "/__init__.py"]
                hit = next((c for c in cands if c in tree.files), None)
                if hit:
                    errors += trace(hit, tree, allowed, root, seen, script)
                elif name:
                    errors.append(f"{script}: 相対 import .{name} が提出版に無い")
                continue
            top = name.split(".")[0]
            if top in sys.stdlib_module_names or top == "__future__":
                continue
            rel = name.replace(".", "/")
            hit = None
            for d in dirs:
                prefix = f"{d}/" if d else ""
                for cand in (f"{prefix}{rel}.py", f"{prefix}{rel}/__init__.py", f"{prefix}{top}.py",
                             f"{prefix}{top}/__init__.py"):
                    if cand in tree.files:
                        hit = cand
                        break
                if hit:
                    break
            if hit:
                errors += trace(hit, tree, allowed, root, seen, script)
            elif top not in allowed:
                local = any((Path(root) / d / f"{top}.py").is_file() for d in dirs)
                errors.append(f"{script}: import {top} が提出版にも requirements.txt にも無い"
                              + ("（作業ツリーにだけある。制作機にしか無い補助スクリプト）" if local else ""))
    return errors


def reports(tree):
    return sorted(p for p in tree.files if p.endswith(".md") and not p.startswith(("docs/archive/", "node_modules/")))


def lint(tree, root, files):
    errors, count = [], 0
    allowed = tree.third_party()
    for name in files:
        text = tree.read(name)
        if "```paddock-checks" not in text:
            continue
        try:
            entries = parse_block(text, name)
        except CheckError as error:
            errors.append(str(error))
            continue
        for entry in entries:
            count += 1
            for script in scripts_of(entry["argv"], tree):
                errors += [f"{name} {entry['id']}: {e}" for e in trace(script, tree, allowed, root)]
    return errors, count


def resolve_argv(argv):
    return [sys.executable if argv[0] == "python" else (shutil.which(argv[0]) or argv[0]), *argv[1:]]


def execute(entries, cwd):
    failed = []
    for entry in entries:
        print(f"== {entry['id']}: {' '.join(entry['argv'])}", flush=True)
        try:
            code = subprocess.run(resolve_argv(entry["argv"]), cwd=cwd, stdin=subprocess.DEVNULL).returncode
        except OSError as error:
            print(error)
            code = None
        print(f"== {entry['id']} exit={code}", flush=True)
        if code != 0:
            failed.append(entry["id"])
    return failed


def links_in(base):
    """作業場所の中のシンボリックリンク・ジャンクションを返す（.git ファイルは worktree の印なので除く）。"""
    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            if path.is_symlink() or path.is_junction():
                found.append(path)
        dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()
                       and not (Path(dirpath) / d).is_junction()]
    return found


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def worktree(root, sha, report, inputs_root):
    tree = Tree(root, sha)
    require(report in tree.files, f"{report} が {tree.rev[:7]} に無い")
    entries = parse_block(tree.read(report), report)
    require(entries, f"{report} に paddock-checks が無い")
    errors, _ = lint(tree, root, [report])
    require(not errors, "import をたどれない:\n" + "\n".join(errors))
    for entry in entries:
        for item in entry.get("inputs", []):
            if "path" in item:
                path = Path(item["path"])
                if not path.is_absolute():
                    require(inputs_root is not None, f"{entry['id']}: 相対パスの入力には --inputs-root が要る")
                    path = Path(inputs_root) / path
                require(path.is_file(), f"{entry['id']}: 入力 {path} が無い")
                require(digest(path) == item["sha256"], f"{entry['id']}: 入力 {path} の SHA-256 が記録と違う")
            else:
                print(f"{entry['id']}: DB {item['db']}（最終日 {item['last_date']}、{item['rows']} 行）は照合しない。検収者が確かめる")
    temp = Path(tempfile.mkdtemp(prefix="paddock-rerun-"))
    require(not temp.resolve().is_relative_to(Path(root).resolve()), "作業場所がリポジトリの中にある")
    place = temp / "wt"
    git(root, "worktree", "add", "--detach", str(place), tree.rev)
    try:
        links = links_in(place)
        require(not links, "作業場所にリンク・ジャンクションがある: " + ", ".join(map(str, links)))
        failed = execute(entries, place)
    finally:
        git(root, "worktree", "remove", "--force", str(place))
        shutil.rmtree(temp, ignore_errors=True)
    require(not failed, f"再実行で失敗: {', '.join(failed)}")
    print(f"PASS: {report} の検査 {len(entries)} 件を {tree.rev[:7]} の空の作業場所で再実行")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    p_lint = sub.add_parser("lint")
    p_lint.add_argument("--rev", default="HEAD")
    p_lint.add_argument("files", nargs="*")
    sub.add_parser("ci")
    p_wt = sub.add_parser("worktree")
    p_wt.add_argument("--sha", required=True)
    p_wt.add_argument("--report", required=True)
    p_wt.add_argument("--inputs-root")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    root = git(Path.cwd(), "rev-parse", "--show-toplevel").strip()
    try:
        if args.action == "lint":
            tree = Tree(root, args.rev)
            errors, count = lint(tree, root, args.files or reports(tree))
            require(not errors, "\n".join(errors))
            print(f"PASS: 再実行の一覧 {count} 件。形式と import の所在を確認（{tree.rev[:7]}）")
        elif args.action == "ci":
            tree = Tree(root, "HEAD")
            entries = [e for name in reports(tree) for e in parse_block(tree.read(name), name) if e["env"] == "ci"]
            failed = execute(entries, root)
            require(not failed, f"失敗: {', '.join(failed)}")
            print(f"PASS: env=ci の検査 {len(entries)} 件")
        else:
            worktree(root, args.sha, args.report, args.inputs_root)
    except CheckError as error:
        sys.exit(f"NG {error}")


if __name__ == "__main__":
    main()

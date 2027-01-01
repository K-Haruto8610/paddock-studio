"""2026年の移管研究専用。LS_ROOT と LS_OUT は制作機内の絶対パス。

python -I -B -X utf8 scripts/v4/learned_transfer.py <工程>
check, fit, generate, stage1, audit1, stage2, audit2 を担当ごとに順次起動する。
rerun だけは提出版から全工程を再実行し、LS_OUT の既存の最終版と照合する。
"""
import argparse
import contextlib
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import traceback

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
if __name__ == "__mp_main__":
    # Windows の spawn が子の初期化例外を暗黙に端末へ送るのを防ぐ。
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

from learned_ledger import (ACTIONS, Book, CLI, REPORT, SEEDS, TREE, decode, digest, environment, problem,
                            git, lock_name, require, save, save_json, save_pickle, source)


def paths():
    root, out = (Path(os.environ[k]) for k in ("LS_ROOT", "LS_OUT"))
    require(root.is_absolute() and out.is_absolute(), "制作ルートと出力先は絶対パス")
    root = root.resolve(strict=True)
    runs = root / "work/learned-transfer/runs"
    require(out == out.resolve() and out.is_relative_to(runs) and out != runs
            and not out.is_relative_to(TREE), "出力は研究用の非公開保存先に限る")
    return root, out


def _put(book, name, obj):
    return {name: save_json(book.out / name, obj)}


def _check(book, manifest, env):
    import learned_check as checks
    results = checks.tests()
    files = _put(book, "checks.json", dict(runtime=env, tests=results))
    files.update(_put(book, "inputs.json", checks.inputs_record(manifest)))
    book.commit("check", files)


def _fit(root, book, manifest, bundle):
    import learned_check as checks
    import learned_data as data
    import learned_model as model
    obs = data.actual(root, manifest, bundle, book.train)
    models = model.fit(bundle, obs)
    require(set(models) == {"B", "C"} and all(row["rows"] == 11261 for row in models.values()),
            "学習の対象行")
    book.commit("model", {"models.pkl": save_pickle(book.out / "models.pkl", models)})
    del obs, models
    files, sample = checks.generate_runs(root, book, "fit")
    consistency = checks.verify_runs(root, book, "fit", bundle, files)
    files.update(_put(book, "train-consistency.json", consistency))
    files.update(_put(book, "sample.json", sample))
    book.commit("fit", files)


def _generate(root, book, manifest, bundle):
    import learned_check as checks
    import learned_data as data
    files, _ = checks.generate_runs(root, book, "run")
    consistency = checks.verify_runs(root, book, "run", bundle, files)
    files.update(_put(book, "run-consistency.json", consistency))
    book.commit("run", files)
    # 走行と全件の機能を固定した後、初めて下半期の標識通過を読み込む。
    obs = data.actual(root, manifest, bundle, book.run)
    files = checks.conditions(book, bundle, obs)
    files.update(_put(book, "ranges.json", checks.ranges(book, files)))
    book.commit("conditional", files)
    # 両予測固定後、機能検査に限って JV を使用。sanity の出力は4項目だけを残す。
    races, runs = data.jv(root, manifest, bundle)
    book.commit("generate", _put(book, "sanity.json", checks.sanity(root, book, races, runs)))


def _can_score(book, number):
    if number == 1:
        require(tuple(book.locks)[-1] == "generate", "両予測と機能検査の固定前")
        return None
    require(number == 2 and tuple(book.locks)[-1] == "audit1"
            and book.json("audit1.json")["ok"] is True, "条件付きの独立照合の確定前")
    return book.json("stage1.json")


def _verdict(number, result, prior):
    allowed = {"advance", "hold", "reject"}
    if number == 2 and prior["verdict"] != "advance":
        allowed = {"diagnostic"}
        require(result["point"] == result["interval"] == {}, "補助診断への判定混入")
    require(result["stage"] == number and result["verdict"] in allowed, "判定と段階の不一致")


def _score(root, book, manifest, bundle, number):
    import learned_data as data
    import learned_score as score
    prior = _can_score(book, number)
    obs = data.actual(root, manifest, bundle, book.run)
    races, runs = data.jv(root, manifest, bundle)
    if number == 1:
        result = score.stage1(book.out, manifest, bundle, obs, runs)
    else:
        result = score.stage2(book.out, manifest, bundle, obs, races, runs, prior)
    _verdict(number, result, prior)
    name = f"race{number}.json"
    raw = (book.out / name).read_bytes()
    detail = decode(raw)
    require(set(detail) == set(book.run) and all(set(s) == {str(r) for r in SEEDS} for s in detail.values()),
            "採点の競走と系列")
    for code, rows in detail.items():
        f = bundle["cards"][code]["field"]
        require(all(r["detail"]["nums"] == f.UMABAN.tolist()
                    and r["detail"]["horse"] == f.horse.astype(str).tolist() for r in rows.values()),
                "採点の馬と馬番")
    step = f"stage{number}"
    files = _put(book, f"{step}.json", result)
    from hashlib import sha256
    files[name] = sha256(raw).hexdigest()
    book.commit(step, files)


def _audit(root, book, number):
    import learned_independent as audit
    result = (audit.audit1 if number == 1 else audit.audit2)(root, book.out)
    require(result["ok"] is True, "独立再計算の不一致")
    step = f"audit{number}"
    files = _put(book, step + ".json", result)
    if number == 2:
        import learned_report as report
        text = report.render(*(book.json(name + ".json") for name in
                               ("stage1", "stage2", "train-consistency", "run-consistency", "ranges")))
        require(isinstance(text, str) and text.strip(), "集計報告の欠落")
        files["report.md"] = save(book.out / "report.md", text.replace("\r\n", "\n").encode("utf-8"))
    book.commit(step, files)


def _open_book(action, out, rev, manifest, env):
    import learned_check as checks
    book = Book(out, rev, manifest)
    if action == "check":
        out.mkdir(parents=True, exist_ok=True)
        require(not any(out.iterdir()), "新規の空の出力先が必要")
    else:
        before = ACTIONS[ACTIONS.index(action) - 1]
        book.restore(before)
        require(book.json("checks.json")["runtime"] == env
                and book.json("inputs.json") == checks.inputs_record(manifest), "実行環境または時点の変更")
    checks.activate(book, action)
    return book


def execute(action, root, out, rev):
    # 実行に使う全モジュールを提出場所から読む。NumPy より先に CPU 環境を固定する。
    from learned_env import sm
    import learned_data as data
    env = environment()
    require(sm.ps.DEV.type == "cpu", "CPU 限定")
    manifest, bundle = data.inputs(root)
    if action == "rerun":
        return _rerun(root, out, rev, manifest, env)
    book = _open_book(action, out, rev, manifest, env)
    # 部分失敗時は保存場所をそのまま残す。自動再試行・中途再開しない。
    marker = out / ".running"
    save(marker, action.encode("ascii"))
    try:
        _dispatch(action, root, book, manifest, bundle, env)
        require(rev == source(), "実行中のコード変更")
        marker.unlink()
        book.verify()
    except Exception as exc:
        save_json(book.out / "error.json", problem(exc))
        raise
    return book.last


def _dispatch(action, root, book, manifest, bundle, env):
    if action == "check":
        _check(book, manifest, env)
    elif action == "fit":
        _fit(root, book, manifest, bundle)
    elif action == "generate":
        _generate(root, book, manifest, bundle)
    elif action in ("stage1", "stage2"):
        _score(root, book, manifest, bundle, int(action[-1]))
    else:
        require(action in ("audit1", "audit2"), "未登録の工程")
        _audit(root, book, int(action[-1]))


def _anchor(report, digest_value):
    # 再実行の一覧にある、機上の最終固定版からのみ再現する。機内のパスは出力しない。
    fence = re.compile(r"^\x60{3}paddock-checks[ \t]*\n(.*?)^\x60{3}", re.M | re.S)
    entries = [decode(line) for block in fence.findall(report) for line in block.splitlines() if line.strip()]
    items = [entry for entry in entries if entry["env"] == "machine"
             and entry["argv"] == ["python", *CLI, "rerun"]]
    require(len(items) == 1 and any(Path(row.get("path", "")).name == lock_name("audit2")
                                    and row["sha256"] == digest_value for row in items[0]["inputs"]),
            "提出報告に実測の最終固定版がない")


def _rerun(root, out, rev, manifest, env):
    import learned_check as checks
    report = (TREE / REPORT).read_text(encoding="utf-8")
    frozen = digest(out / lock_name("audit2"))
    _anchor(report, frozen)
    head = decode((out / lock_name("audit2")).read_bytes())["revision"]["head"]
    require(re.fullmatch("[0-9a-f]{40}", head), "実測版の識別子")
    git("merge-base", "--is-ancestor", head, rev["head"])
    require(git("diff", "--name-only", head, rev["head"]) == REPORT, "実測版から報告以外の変更")
    previous = Book(out, dict(rev, head=head), manifest)
    previous.restore("audit2")
    require(previous.last == frozen and previous.json("checks.json")["runtime"] == env
            and previous.json("inputs.json") == checks.inputs_record(manifest), "実測の入力・環境")
    # 新しいプロセスで係数も試行も全件作り直す。旧試行のパスは子に渡さない。
    with TemporaryDirectory(dir=out.parent, prefix="rerun-", delete=False) as directory:
        dest = Path(directory).resolve()
        for command in ACTIONS:
            child = subprocess.run([sys.executable, *CLI, command], cwd=TREE, stdin=subprocess.DEVNULL,
                                   env=dict(os.environ, LS_OUT=str(dest), LS_ROOT=str(root)), check=False)
            require(child.returncode == 0, "再計算の停止")
        fresh = Book(dest, rev, manifest)
        fresh.restore("audit2")
        checks.compare_books(previous, fresh)
        text = fresh.read("report.md").decode("utf-8").rstrip("\n")
        require(text and text in report, "提出報告と再生成した集計表の不一致")
        previous.verify()
        require(rev == source(), "再実行中の版の変更")
    # 検査に失敗した場合は再計算物も残す。成功時のみ新規の一時出力を破棄する。
    import shutil
    require(dest.parent == out.parent and dest != out and dest.name.startswith("rerun-"), "再計算先")
    shutil.rmtree(dest)
    return frozen


def _failure(exc):
    # 例外本文・入力値・絶対パスを標準出力や CI ログに載せない。
    return " ".join(f"{Path(frame.filename).name}@{frame.lineno}"
                    for frame in traceback.extract_tb(exc.__traceback__)
                    if Path(frame.filename).name.startswith("learned_"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=[*ACTIONS, "rerun"])
    action = parser.parse_args().action
    try:
        with open(os.devnull, "w", encoding="utf-8") as quiet:
            with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                root, out = paths()
                fingerprint = execute(action, root, out, source())
    except Exception as exc:
        print(f"STOP {action} {type(exc).__name__} {_failure(exc)}", file=sys.stderr, flush=True)
        return 1
    print(f"OK {action} sha256={fingerprint}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""採点を行わず、各登録版・実行版・保存済みの目録と固定記録を照合する。"""
import os
from pathlib import Path
import subprocess
import sys


if Path.cwd().resolve() != Path(__file__).resolve().parents[1]:
    raise RuntimeError("提出版のルートで実行してください")
if not sys.flags.isolated or not sys.dont_write_bytecode or len(sys.argv) != 1:
    raise RuntimeError("python -I -B -X utf8 tests/check_readpace_binding.py")
if (subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"])
        or subprocess.check_output(["git", "ls-files", "--others", "--", "tests", "scripts/v4"])):
    raise RuntimeError("変更・未追跡ファイルのない提出版が必要です")

sys.path.insert(0, "tests")
sys.path.insert(0, "scripts/v4")
import check_readpace_direct as direct
import check_readpace_history as history
import check_readpace_signal as signal
from check_recalibration_archive import checked_json, require
import readpace_history
import readpace_signal

ACTION = "d8cb6ffb8c244be8c82e1c49565700d6e772d24a"
HISTORY = "3e143c338e41a502ff445575c8595527164fe564"
MEASURED = "95ca4b0596ad31139335ac567e87476192050287"
H_INDEX = "dd148f92bd3b29121302cbd30b46d74fb53a2ed9fbc64b0721690937634bb620"
SEL = "c4fce90c2417fefe7b81046f6af3786c4fd5b52ebcc26906ca44936a35e49588"
LOCKS = {
    "sel": "7a2bf443777fa93b2879744d940601faffa0fbcdbb974f5bbd902241e98a3935",
    "rep": "6582a9835fdbb2016700d65b17a221b22d091e6d38cc7849b68117acd1522e9c",
}


def unchanged(earlier, later, path):
    """両版とも欠落している場合も失敗にする。"""
    for args in (["merge-base", "--is-ancestor", earlier, later],
                 ["cat-file", "-e", f"{earlier}:{path}"],
                 ["diff", "--quiet", earlier, later, "--", path]):
        subprocess.run(["git", *args], check=True)


def versions():
    history.check_version(HISTORY)
    signal.check_version(direct.FIT)
    direct.check_version(MEASURED)
    unchanged(readpace_history.PLAN, direct.METHOD, history.PLAN_PATH)
    unchanged(readpace_signal.PLAN, direct.METHOD, signal.PLAN)
    unchanged(ACTION, direct.METHOD, "docs/readpace-action-prereg.md")
    unchanged(ACTION, direct.PLAN, "docs/readpace-action-prereg.md")
    unchanged(direct.METHOD, direct.PLAN, "docs/readpace-method-prereg.md")
    unchanged(direct.METHOD, HISTORY, history.PLAN_PATH)
    unchanged(direct.METHOD, direct.FIT, signal.PLAN)
    unchanged(direct.FIT, direct.PLAN, signal.PLAN)
    unchanged(HISTORY, direct.PLAN, history.PLAN_PATH)
    unchanged(direct.PLAN, MEASURED, "docs/readpace-direct-prereg.md")


def bindings(index, prior, locks):
    require(index["plan"] == readpace_signal.PLAN and index["revision"] == direct.FIT,
            "S 推定の登録・実行版")
    require(prior["plan"] == readpace_history.PLAN and prior["revision"] == HISTORY,
            "履歴の登録・実行版")
    require(prior["sources"] == history.SOURCES and
            prior["sources"]["inputs"] == index["inputs"]["year"], "履歴と年次群の入力")
    require(index["baseline"] == direct.BASE and index["manifest"] == direct.MANIFEST
            and index["previous_cohort"] == signal.COHORT, "S 推定の入力")
    for stage, groups in direct.GROUPS.items():
        lock = locks[stage]
        require(lock["stage"] == stage and lock["revision"] == MEASURED
                and lock["method"] == direct.METHOD and lock["plan"] == direct.PLAN
                and lock["sel_sha256"] == (None if stage == "sel" else SEL),
                f"{stage} の比較登録・実行版と選定結果")
        require(lock["fit"] == index["revision"] and lock["signal"] == direct.INDEX
                and lock["model"] == direct.MODEL and lock["baseline"] == index["baseline"]
                and lock["manifest"] == index["manifest"] and set(lock["groups"]) == set(groups)
                and all(lock["groups"][g]["inputs"] == index["inputs"][g] for g in groups),
                f"{stage} の推定版と群別入力")


def main():
    versions()
    inputs = Path(os.environ["RP_INPUT_DIR"])
    run = Path(os.environ["RP_RUN_DIR"]) / "direct"
    bindings(checked_json(inputs / "signal" / "index.json", direct.INDEX),
             checked_json(inputs / "history" / "index.json", H_INDEX),
             {s: checked_json(run / f"{s}-lock.json", sha) for s, sha in LOCKS.items()})
    print("登録版・実行版、S 推定と履歴の目録、sel と rep の固定記録が一致")


if __name__ == "__main__":
    main()

"""展開予想の報告の採否を、文章ではなく数字から決める検査（docs/forecast/design.md 4 節）。

docs/forecast/ の報告（design.md と *-prereg.md を除く）は、次の書式の判定欄を 1 つだけ持つ。
採否の条件はこのファイルに置き、候補の差分と同じ PR で変えない。

  ```paddock-verdict
  {"task": "K2", "kind": "採否", "verdict": "不採用", "seeds": 5, "period": ["2025-06-01", "2026-11-29"],
   "scopes": {"all": {"races": 4212, "rows": {"first_tau:past": [差, 95%下端, 95%上端], ...}}, "op": {...}}}
  ```

行の名前は「指標:比較相手」、値は候補から比較相手を引いた差。欠けた行、直前の研究版だけとの比較は受け付けない。
同じ task（設計書 5 節の作業番号）の不採用は 2 件まで。3 件目は受け付けない（設計に戻す）。
kind が「段階」の報告は、最初の角の段（stage は first）だけを判定し、verdict は「次へ進む」か「不採用」。採用は名乗れない。
展開ごとの勝率の平均を直接予測に合わせた案は "matched": true と書き、行 "win_ll_given_first:direct"（実際の最初の角を
渡したときの勝ち馬の損失 − 直接予測）を足す。合わせた案は win_ll:direct を作り方だけで満たすため、この行の全競走の
区間の上端が 0 より下であることを代わりに求める。合わせたのに書かない案は査読で落とす。
kind が「探索」の報告は採否を名乗れない（verdict は「採否なし」だけ）。標準ライブラリだけで動く。
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

# 指標：大きいほどよい＝+1、小さいほどよい＝−1。比較相手：past 過去の先行順だけ、ability 能力だけ、
# direct 展開を経由しない直接予測（同じ発走前情報）、v4 当日用の固定版（対数損失は勝率を 0.6 乗してならした v4）。
ROWS = {"first_tau:past": 1, "c4_tau:past": 1, "fin_tau:ability": 1, "win_ll:ability": -1, "brier3:ability": -1,
        "win_ll:direct": -1, "fin_tau:v4": 1, "win_ll:v4": -1}
MATCHED_ROW = "win_ll_given_first:direct"
MIN_RACES = {"all": 1000, "op": 150}
MIN_SEEDS = 5              # 値は 5 系列以上の平均。OP 以上の τ は乱数だけで標準偏差 0.006 ほど動く
MAX_REJECTED = 2           # 同じ作業番号の不採用がこれを超えたら、係数を変えて続けずに設計へ戻す
DIRECT_MARGIN = 0.005      # 展開を経由したことで失ってよい勝ち馬の対数損失（95%区間の悪化側の端）
STAGES = {"first": ("c4_tau:past", "fin_tau:v4", "win_ll:v4")}      # その段では測らず、null と書いてよい行
BLOCK = re.compile(r"^```paddock-verdict\n(.*?)^```", re.S | re.M)


def failures(scopes):
    """採用の条件を満たさない項目を返す。空なら採用。"""
    out = []

    def need(ok, text):
        if not ok:
            out.append(text)

    for scope, least in MIN_RACES.items():
        need(scopes[scope]["races"] >= least, f"{scope} の競走数が {least} 未満")
    rows = scopes["all"]["rows"]
    for name in ("first_tau:past", "c4_tau:past"):
        need(rows[name][1] > 0, f"all {name} の区間の下端が 0 以下")
    need(rows["win_ll:ability"][2] < 0, "all win_ll:ability の区間の上端が 0 以上")
    need(rows["win_ll:direct"][2] <= DIRECT_MARGIN, f"all win_ll:direct の区間の上端が {DIRECT_MARGIN} 超")
    for scope in MIN_RACES:
        for name, sign in ROWS.items():
            if name != "win_ll:direct":
                need(sign * scopes[scope]["rows"][name][0] >= 0, f"{scope} {name} の差が悪化側")
    return out


def stage_failures(scopes):
    """最初の角の段を次へ進める条件を満たさない項目。着順の行は、最初の角だけを経由した予測の値。"""
    out = []
    for scope, least in MIN_RACES.items():
        rows = scopes[scope]["rows"]
        if scopes[scope]["races"] < least:
            out.append(f"{scope} の競走数が {least} 未満")
        for name in ("first_tau:past", "fin_tau:ability", "win_ll:ability", "brier3:ability"):
            if ROWS[name] * rows[name][0] < 0:
                out.append(f"{scope} {name} の差が悪化側")
    if scopes["all"]["rows"]["first_tau:past"][1] <= 0:
        out.append("all first_tau:past の区間の下端が 0 以下")
    if scopes["all"]["rows"]["win_ll:direct"][2] > DIRECT_MARGIN:
        out.append(f"all win_ll:direct の区間の上端が {DIRECT_MARGIN} 超")
    return out


def check_block(block):
    errors = []
    matched = block.get("matched", False)
    if type(matched) is not bool:
        return ["matched は true か false"]
    names = (*ROWS, MATCHED_ROW) if matched else tuple(ROWS)
    if not re.fullmatch(r"K\d+", str(block.get("task"))):
        return ["task は設計書 5 節の作業番号（K0 など）"]
    if block.get("kind") not in ("採否", "段階", "探索"):
        return ["kind は「採否」「段階」「探索」"]
    if block["kind"] == "段階" and block.get("stage") not in STAGES:
        return [f"stage は {'・'.join(STAGES)}"]
    nullable = {"採否": (), "段階": STAGES.get(block.get("stage"), ()), "探索": names}[block["kind"]]
    scopes = block.get("scopes", {})
    for scope in MIN_RACES:
        part = scopes.get(scope)
        if not isinstance(part, dict) or not isinstance(part.get("races"), int):
            errors.append(f"{scope} の競走数がない")
            continue
        rows = part.get("rows", {})
        if extra := sorted(set(rows) - set(names)):
            errors.append(f"{scope} に登録外の行 {', '.join(extra)}")
        for name in names:
            value = rows.get(name)
            if value is None and name in rows and name in nullable:
                continue                      # 未測定を null と明記すれば通す行
            if (not isinstance(value, list) or len(value) != 3
                    or not all(type(x) in (int, float) and math.isfinite(x) for x in value)):
                errors.append(f"{scope} {name} は [差, 下端, 上端]")
            elif not value[1] <= value[0] <= value[2]:
                errors.append(f"{scope} {name} の差が区間の外")
    if errors:
        return errors
    if block["kind"] == "探索":
        return [] if block.get("verdict") == "採否なし" else ["探索の verdict は「採否なし」"]
    if type(block.get("seeds")) is not int or block["seeds"] < MIN_SEEDS:
        return [f"seeds（乱数の系列数）は {MIN_SEEDS} 以上"]
    stage = block["kind"] == "段階"
    missed = (stage_failures if stage else failures)(scopes)
    if matched and scopes["all"]["rows"][MATCHED_ROW][2] >= 0:
        missed.append(f"all {MATCHED_ROW} の区間の上端が 0 以上（展開が予測に効いていない）")
    want = "不採用" if missed else "次へ進む" if stage else "採用"
    if block.get("verdict") != want:
        errors.append(f"数字から決まる判定は「{want}」：{'／'.join(missed) or '全条件を満たす'}")
    return errors


def check_text(text, rejected=None):
    """rejected を渡すと、作業番号ごとの不採用の件数を数える。"""
    found = BLOCK.findall(text.replace("\r\n", "\n"))
    if len(found) != 1:
        return [f"paddock-verdict の判定欄が {len(found)} 個（1 個だけ書く）"]
    try:
        block = json.loads(found[0])
    except json.JSONDecodeError as e:
        return [f"判定欄の JSON が読めない：{e}"]
    errors = check_block(block)
    if rejected is not None and not errors and block["verdict"] == "不採用":
        rejected[block["task"]] = rejected.get(block["task"], 0) + 1
        if rejected[block["task"]] > MAX_REJECTED:
            errors.append(f"{block['task']} の不採用が {MAX_REJECTED} 件を超えた。続けずに設計へ戻す")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    root = parser.parse_args(argv).root
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    folder = root / "docs" / "forecast"
    if not (folder / "design.md").is_file():
        sys.exit("NG docs/forecast/design.md がない")
    files = [p for p in sorted(folder.rglob("*.md")) if p.name != "design.md" and not p.name.endswith("-prereg.md")]
    rejected = {}
    errors = [f"{p.relative_to(root).as_posix()}: {e}" for p in files for e in check_text(p.read_text(encoding="utf-8"), rejected)]
    if errors:
        sys.exit("\n".join(f"NG {e}" for e in errors))
    print(f"PASS: 展開予想の報告 {len(files)} 件の判定が数字と一致")


if __name__ == "__main__":
    main()

# Issue #10 手順：平均場の凝集項による隊列長の膨張対策（診断 → 実装）

> **記録。作業の指示としては読まない。** #10 の手順書（完了）。現行の決まりは `AGENTS.md` の「0. どの文書に従うか」から引く。

前提：[README.md](README.md) の 0〜2。v4 の中間物（`outputs/v4/`・`outputs/v4/c/`・`outputs/v3/v20_*_seed*.pkl`）がオーナーの PC にあること。
ブランチは `exp/v4-cohesion`（`exp/agent-tasks-1209` から）。

**触ってよい範囲**：`scripts/v4/c_eval.py`（診断モードの追加）、`scripts/v4/simulator.py`・`scripts/v4/c_calibrate.py`（段階2 のみ、
既定では無効のオプションとして）。`public/data`・公開手順（`simulator.py publish`・`c_card.py publish`）の既定の出力は変えない。

## 決定事項（オーナー、2026-12-09）

| 項目 | 決定 |
|---|---|
| 較正と判定の期間 | **較正は選定期間（2025-06〜08）**、**判定は報告期間（2025-09〜12）**、両シード（42・7） |
| 診断：L_sim/L_obs と L_det/L_obs が**どちらも 1.15 未満** | 膨張は問題の大きさに達していない → **変更なし**で記録して終了（段階2 に進まない） |
| 診断：**どちらも 1.15 以上** | 較正ずれと独立サンプリングが重なる。報告期間の実測隊列が短い件（v4-c 報告の P10「窓ごとに較正し直すか」）と同じ論点として扱い、**止めて報告** |
| 被覆率の境界 | 較正後の低下が **0.02pt 未満なら合格**（判定4「悪化しない」は許容内とみなす）、**0.02pt 以上なら不採用**（ロールバック） |

## 段階1：診断（`c_eval.py diagnose`、ここで止めて報告）

```powershell
python -I scripts/v4/c_eval.py diagnose --window sel --seed 42
python -I scripts/v4/c_eval.py diagnose --window sel --seed 7
python -I scripts/v4/c_eval.py diagnose --window rep --seed 42
python -I scripts/v4/c_eval.py diagnose --window rep --seed 7
# -> outputs/v4/c/diagnose_<window>_s<seed>.json と docs/race-simulator-v4-cohesion.md の表
```

隊列長 L は既存の物差し（`sanity_from` と同じ）：**その時点の 80% 位置の馬の先頭からの馬身**（記号の馬身、B5）。各レースで出して、窓の中央値で比べる。

| 量 | 作り方 |
|---|---|
| L_obs | 実測（`outputs/v3/runs.pkl` の `g<c>`、既存の `actual_lengths`） |
| L_det | Issue の定義どおり：`sm.Sim(window, seed, noise={c: 0.0 for c in cc.CLASSES}, rho_scale=0.0)` で `simulate(code, K=64)` の中央値（雑音と発揮度は 0、γ の幅とペースの残差は残る）。参考に既存の決定的モード `simulate(code, K=1, sample=False)`（γ の幅・ペースの残差も 0）の値も併記する |
| L_sim | 既存のサンプル（`sim_<window>_s<seed>.pkl` と `_dist.pkl`）の各サンプルの L の中央値（既存の `ratio_samples` と同じ） |
| L_marg | 馬ごとにサンプル間の中央値の秒差を取り、それを並べて作った 1 本の隊列の L |

- 時点は S0〜S3 の各終了（角ごと：1・2・3・4 角。レースにない角は空）
- 既存のサンプルの K は公開では 1,000、`run` の既定は 400。使った K を表に書く（足りなければ `simulator.py run --K 1000` で作り直す）

### 分岐（判定に使うのは 1・2 角＝S0 終了の比。3・4 角は併記）

両期間・両シードで同じ分岐になること。期間で分岐が分かれたら、それ自体が窓の論点（P10）なので止めて報告する。

| 条件 | 結論 | 次 |
|---|---|---|
| L_sim/L_obs < 1.15 かつ L_det/L_obs < 1.15 | 膨張は小さい | 変更なしで記録・終了（決定事項） |
| L_sim/L_obs ≥ 1.15 かつ L_det/L_obs ≥ 1.15 | 重なり | 止めて報告（P10 と同じ論点、決定事項） |
| L_det/L_obs ≥ 1.15（L_sim は 1.15 未満） | 較正ずれが主因 | 凝集項に進まず、該当窓の遷移期待値・雑音較正の修正を起案して止める（Issue 本文） |
| L_sim/L_obs ≥ 1.15、L_det/L_obs < 1.15、L_marg/L_obs が 0.95〜1.05 | 独立サンプリングの膨張が主因 | 報告して止め、オーナーの了承の後に段階2 へ |
| L_sim/L_obs ≥ 1.15、L_det/L_obs < 1.15、L_marg が ±5% の外 | どれにも当たらない | 止めて報告（オーナー決定 2026-12-09） |

## 段階2：凝集項（上の表で「段階2 へ」のときだけ）

### 実装（`simulator.py`、既定は無効）

- `Sim(..., cohesion=None)` を足す。`None` なら今と同じ動き（公開の出力が変わらないことを、既存の 1 レース
  `simulator.py one --race 2026120607040211` の出力が変更前と同一であることで確かめる）
- 演算子：各 200m 標識の更新の後、サンプルごとに先頭馬の位置をアンカーとして、全馬の先頭からの秒差に γ を掛ける（順序と内部比率を保つ）
  - `L_now` = そのサンプルの 80% 位置の秒差、`L_target(P)` = ペース条件つきの目標幅（P はそのサンプルの走らせたペース、P が速いほど広い単調関数）
  - `L_now > L_target(P)` のときだけ `γ = L_target(P) / L_now`、それ以外 `γ = 1`。適用率 λ で弱める：`γ_eff = 1 − λ(1 − γ)`
- パラメータは 3 個まで：λ_0、λ のペースによる減衰、目標幅のペース係数

### 較正（`c_calibrate.py --cohesion`、選定期間だけ）

```powershell
python -I scripts/v4/c_calibrate.py --seed 42 --cohesion --init outputs/v4/c/calib_s42.json
python -I scripts/v4/c_calibrate.py --seed 7  --cohesion --init outputs/v4/c/calib_s7.json
# -> outputs/v4/c/calib_cohesion_s<seed>.json
```

- 損失：1・2 角の 80% 位置の比を 1 に合わせる項 ＋ 被覆率の 0.50 からの乖離のペナルティ
- 既存の雑音・rho_scale・m2_k は `--init` の値から始めて一緒に動かしてよいが、動かした値は全部記録する

### 判定（報告期間・両シード、すべて必須）

```powershell
python -I scripts/v4/simulator.py run --window rep --seed 42 --K 1000 --cohesion outputs/v4/c/calib_cohesion_s42.json
python -I scripts/v4/c_eval.py compare --window rep --tag _cohesion
```

| # | 基準 |
|---|---|
| 1 | 1・2 角の 80% 位置の馬身中央値の比 0.95〜1.05。ハイペース上位 25% のレース帯で 0.90 未満に潰れない |
| 2 | 馬身差 MAE が v2.0 以下：1 角 ≤ 3.305、4 角 ≤ 2.180 |
| 3 | 4 角 τ ≥ 0.394、着順 τ ≥ 0.321 |
| 4 | 被覆率：現行（約 0.49〜0.53）からの低下が 0.02pt 未満（決定事項） |

- どれか 1 つでも外れたら不採用。`cohesion` を既定の無効に戻し（コードは残してよい）、結果を記録して終了
- 被覆率が 0.02pt 以上下がる、またはハイペース帯で過度に詰まる（基準1 の 0.90 未満）ときも不採用（止め条件）
- 合格しても公開への反映は別途（この Issue では公開しない）

## 報告（Issue #10）

段階1：4 本の診断の表（窓 × シード × 角の L_det・L_sim・L_marg・L_obs と比）と、分岐の結論。どの分岐でもここで一度止める（Issue 本文の「ここで止めて報告」）。
段階2：較正値、判定の 4 基準の表（両シード、v2.0 と現行 v4 と凝集項つき v4 の 3 列）、合否。

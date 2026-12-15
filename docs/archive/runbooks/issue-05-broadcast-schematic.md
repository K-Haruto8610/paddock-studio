# Issue #5 手順：放送映像の模式図からの各馬ラップ取得

> **記録。作業の指示としては読まない。** #5 の手順書。現行の決まりは `AGENTS.md` の「0. どの文書に従うか」から引く。

前提：[README.md](README.md) の 0〜2。比較の相手は #3 の照合済み公式ラップ `data/laps-official/2026112905050812.json`（JC）・
`2026120607040211.json`（CC）。ブランチは `exp/laps-broadcast`（`exp/agent-tasks-1209` から）。

**順序の固定**：手順 1（JC・CC の検証）が下の精度の基準を満たすまで、手順 2・3 に進まない。

## 決定事項（オーナー、2026-12-09）

| 項目 | 決定 |
|---|---|
| 使える精度の基準 | 公式ラップに対する区間誤差の **SD ≤ 0.2 秒**、**最大 ≤ 0.5 秒**、ゴールでの**着順一致率 ≥ 90%**。3 つすべて、交差の較正（下の 1.3）での値で判定 |
| 過去走の範囲 | 馬ごとに「2025-01-01 以降の全走」と「直近 10 走」の**和集合**（どちらか多い方まで遡る） |
| 模式図が距離に比例しない場合 | 間隔が順位の並びだけで、進行方向の距離に比例しないと分かった時点で**止めて Issue に報告**する（方式の前提が崩れるため） |
| 映像の用意の時期 | **未決**（オーナー担当）。手順 1 に要るのは JC・CC の 2 本 |

## 0. 映像

- 規約の確認と映像の用意はオーナー。こちらは手元のファイルだけを扱う
- 置き場所：`$env:BROADCAST_VIDEO_DIR`（リポジトリの外）。ファイル名は `<RACE_CODE>.<拡張子>`（mp4 / mov / mkv / avi / m4v / ts / mts / webm）
- 映像・切り出したフレームは**コミットしない**。JSON に SHA-256・解像度・fps・長さを記録
- パトロール映像用の `vision/`（`exp/v3-s4-perrun`）は別物。I/O の小関数（`read_json`・`write_json`・`digest`）だけを
  `scripts/broadcast/io.py` に写して使う

## 1. 検証：ジャパンC・チャンピオンズC（`scripts/broadcast/`）

### 1.1 模式図の観察

```powershell
python -I scripts/broadcast/probe.py 2026112905050812 --every 1.0    # 1 秒ごとのフレーム → outputs/broadcast/probe/<RACE_CODE>/
python -I scripts/broadcast/probe.py 2026112905050812 --diff          # 図の領域の連続フレーム差分 → 実効の更新間隔（Hz）
```

目で見て決め、`scripts/broadcast/layouts.json`（版つき）に書く：図の矩形（画素）、図が出ている時間帯（カメラ切替で消える区間）、
進行方向の軸と向き、馬番の描き方（枠色 1 白・2 黒・3 赤・4 青・5 黄・6 緑・7 橙・8 桃の地に数字か）、実効の更新間隔。

**ここで図の間隔が距離に比例しない（順位の並びだけ）と分かったら止めて報告する**（決定事項）。比例するかは、先頭と最後方の
図上の幅の時間変化を、公式 PDF の位置取り（先頭との差）と見比べて判断する。

### 1.2 馬番の読み取り（`read_numbers.py`）

- 図を切り出し → 枠色の色域（HSV、`layouts.json` に保存）でマーカーを検出 → マーカー内の数字を読む
- 数字は #3 と同じ方針で**字形の最近傍**（OCR エンジンは入れない）。JC・CC のフレームから 1〜18 の切り抜きを手で各 10 枚程度ラベルし
  （画像は `outputs/broadcast/labels/`、ラベル表 `scripts/broadcast/digit_labels.csv` はコミット）、字形表を作る
- 制約：枠色と馬番の対応（`data/entries/<RACE_CODE>.json` / DB の `WAKUBAN`）、1 フレームに各馬番 1 回、出走馬の集合は既知。
  前フレームとの対応はハンガリアン法（`scipy.optimize.linear_sum_assignment`、コスト＝位置の移動量）
- 出力：`outputs/broadcast/<RACE_CODE>/detections.parquet`（frame, t_video, number, x_px, y_px, score）
- 検査：読み取り率（フレーム × 出走頭数に対する検出数）、馬番の重複・欠けの件数

### 1.3 図の座標 → 先頭からの距離（`calibrate.py`）

- 進行方向の座標 `u`（画素）を先頭からの距離 `d`（m）に直すスケールを決める
- **較正するレースと測るレースを分ける**：JC で決めて CC で測る、CC で決めて JC で測る、の両方向を出す。精度の判定はこの交差の値で行う
- 補助：同じレースでスケールを公式に最適化した値（理想）も出す。理想と交差の差が「較正」で失う分

### 1.4 区間通過時刻への変換（`to_laps.py`）

1. 先頭の位置・時刻曲線 `s_L(t)`：DB のハロンタイム（`race_shosai.LAP_TIME1..n`、= 公式 JSON の `official_leader_splits_200m`）の累積。
   最初の区間は `距離 mod 200`（割り切れれば 200）。標識の間は線形補間
2. 映像の時刻と発走の対応 `t0`：第一候補は模式図の動き出し、第二候補は先頭のゴール通過を勝ち時計に合わせる。使った方を JSON に書く
3. 各馬 `s_i(t) = s_L(t) − d_i(t)`。各 200m 標識を越える時刻を線形補間で求め、差分を `segments_200m_sec` にする
4. 図が見えない区間は補間しない。端点が欠けた区間は `null` にして `gaps` に記録

### 1.5 精度の測定（`evaluate.py` → `docs/laps-broadcast/validation.md`）

```powershell
python -I scripts/broadcast/evaluate.py 2026112905050812 2026120607040211
```

- 区間誤差（映像 − 公式 `segments_200m_sec`）：区間ごとの平均・SD・最大、馬ごとの最大、先頭からの距離の帯（〜10m / 10〜30m / 30m〜）ごと
- ゴール：累積の着順と確定着順の一致率、総タイムと公式の差
- **判定**：決定事項の基準（SD ≤ 0.2、最大 ≤ 0.5、着順一致 ≥ 90%、交差の較正で）。届かなければ止めて、原因を数字で切り分ける
  - 読み取り：誤読・欠けの率と、誤読を手で直した場合の誤差の変化
  - 更新間隔：実効 Hz と、公式ラップを同じ間隔に間引いて再現した場合の誤差
  - 較正：理想のスケールと交差のスケールでの誤差の差

### 1.6 出力（`data/laps-broadcast/<RACE_CODE>.json`）

`data/laps-official/` の形式に合わせ、違いは：`source: "broadcast_schematic"`、`source_video_sha256`、`layout_version`、`t0_method`、
`calibration`（どのレースで決めたスケールか）、`gaps`、`read_rate`。走破タイム・上がり3F・公式ハロンは**入れない**（公式と混ぜない）。
公式ラップのあるレースでも別ファイル・別フォルダに置く。`data/laps-broadcast/README.md` に「映像からの測定値で、公式とは出典が別」と書く。

## 2. 本体：2026 年の GⅠ（手順 1 の合格後）

```powershell
python -I scripts/broadcast/targets.py --gi 2026 --missing     # 対象の RACE_CODE と、映像が無いものの一覧（オーナーへの依頼に使う）
python -I scripts/broadcast/run.py --gi 2026                    # 映像のあるレースを 1.2〜1.4 で処理
```

- 対象：2026 年の JRA 平地 GⅠ（フェブラリーS〜）。`data/g1_races.json` と DB（`GRADE_CODE='A'`）で列挙
- JC 以降の公式ラップがあるレースは、映像の値も作って誤差を記録し続ける（精度の監視）
- 読み取り率・ゴールの照合が基準に届かないレースは `data/laps-broadcast/index.json` で `qa: "fail"` として残す（消さない）

## 3. 過去走：2026 年 GⅠ の出走馬（手順 2 の後）

```powershell
python -I scripts/broadcast/targets.py --past-runs 2026 --missing   # -> data/laps-broadcast/past_runs_manifest.csv と必要な映像の一覧
```

- 範囲（決定事項）：馬ごとに 2025-01-01 以降の全走 ∪ 直近 10 走。JRA の 10 場（`KEIBAJO_CODE` 01〜10）だけ。**対象 GⅠ より前の走だけ**
- `past_runs_manifest.csv` の列：`horse_id, horse_name, run_date, race_code, venue, surface, distance, target_gi_race_code, target_gi_date`。
  `run_date < target_gi_date` の違反が 0 件であることをスクリプトで検査。日付順に並べる
- 測定はレース単位（1 本の映像で出走馬全員）。`race_code` で重複を除いた数が必要な映像の本数
- 最初に件数（馬数・走数・ユニークなレース数）を Issue に報告し、映像の用意の量をオーナーが判断できるようにする

## 報告（Issue #5）

1 回目は手順 1 だけ：観察の結果（1.1）、読み取り率、JC・CC の区間誤差（交差の較正）、ゴール照合、基準の判定、届かない場合の切り分け。

## 完了の条件

- [ ] `layouts.json`・`digit_labels.csv`・`scripts/broadcast/*.py`
- [ ] `docs/laps-broadcast/validation.md` と Issue #5 へのコメント（合否）
- [ ] （合格後）2026 年 GⅠ の `data/laps-broadcast/*.json`・`index.json`
- [ ] （合格後）`past_runs_manifest.csv` と件数の報告

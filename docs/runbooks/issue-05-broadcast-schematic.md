# Issue #5 ローカル手順：放送映像の模式図からの各馬ラップ取得

前提：[README.md](README.md) の 0〜2、[issue-03-official-laps.md](issue-03-official-laps.md) で JC・CC の公式ラップ（照合済み）が
`data/laps/official/` にあること。ブランチは `exp/laps-broadcast`（`exp/laps-official` の後に切る）。

**順序の固定**：手順 1（JC・CC の検証）で使える精度が出るまで、手順 2・3 に進まない。

## 0. 映像の受け取り（オーナー担当）

- 規約の確認はオーナー（Issue の指示どおり）。こちらは確認済みのローカルファイルだけを扱う
- 置き場所：`$env:BROADCAST_VIDEO_DIR`（リポジトリの外）。ファイル名は `<RACE_CODE>.<拡張子>`（`vision/io_local.py` の `FORMATS`
  と同じ拡張子：mp4 / mov / mkv / avi / m4v / ts / mts / webm）
- 映像そのもの・切り出したフレームは**コミットしない**。JSON に SHA-256（`vision/io_local.py` の `digest` と同じ方式）と
  解像度・fps・長さを記録する
- 必要な映像の一覧は手順 2・3 のスクリプトが出す（`--missing`）。オーナーはその一覧を見て用意する

パトロール映像用の `vision/`（`exp/v3-s4-perrun`）は**別物**。I/O の小関数（`read_json`・`write_json`・`digest`）だけ
`scripts/broadcast/io.py` に写して使い、`vision/` 自体はこのブランチに持ち込まない。

## 1. 検証：ジャパンC・チャンピオンズC（`scripts/broadcast/`）

### 1.1 模式図の観察（手作業 + 補助スクリプト）

```powershell
python -I scripts/broadcast/probe.py 2026112905050812 --every 1.0   # 1 秒ごとのフレームを outputs/broadcast/probe/<RACE_CODE>/ に保存
```

目で見て次を決め、`scripts/broadcast/layouts.json` に書く（レイアウトは放送の時期・場で変わり得るので、版を持たせる）：

- 模式図の矩形（画素座標）、表示されている時間帯（発走から何秒〜ゴールまで、カメラ切替で消える区間）
- 図の座標系：横（または縦）が**縦位置＝進行方向の位置**か、それとも順位の並びか。軸が距離に比例しているか（目盛りの有無）
- 馬番の描き方：枠色（1 白・2 黒・3 赤・4 青・5 黄・6 緑・7 橙・8 桃）の地に数字か、文字色、大きさ
- 図の更新間隔：連続フレームの差分が 0 になる区間の長さから実効 Hz を出す（`probe.py --diff` で表示）

ここで「図が順位しか表していない（間隔が距離に比例しない）」と分かったら、その時点で手順を止めて Issue に報告する
（方式の前提が崩れるため）。

### 1.2 馬番の読み取り（`read_numbers.py`）

- 図の矩形を切り出し → 枠色の色域で馬のマーカーを検出（HSV のしきい値、`layouts.json` に保存）→ マーカー内の数字を読む
- 数字の読み取りは**テンプレート照合**から始める：JC・CC のフレームから数字 1〜18 の切り抜きを手で各 10 枚程度ラベルし
  （`outputs/broadcast/labels/`、ラベル表は `scripts/broadcast/digit_labels.csv` としてコミット）、正規化相互相関で分類
- 制約で誤りを減らす：枠色と馬番の対応（出馬表の枠番 `data/entries/<RACE_CODE>.json` / DB `WAKUBAN`）、1 フレームに各馬番は 1 回、
  出走馬の集合は既知。前フレームとの対応はハンガリアン法（`scipy.optimize.linear_sum_assignment`、コスト = 位置の移動量）
- 出力：`outputs/broadcast/<RACE_CODE>/detections.parquet`（frame, t_video, number, x_px, y_px, score）
- 検査：読み取れた割合（フレーム × 出走頭数に対する検出数）、馬番の重複・欠けの件数を出す

### 1.3 座標 → 先頭からの距離（`calibrate.py`）

- 図の進行方向の座標 `u`（画素）を「先頭からの距離 d（m）」に変換する。スケール（m/px）が図の中で一定かを、まず
  JC で確かめる
- **較正に使うレースと精度を測るレースを分ける**：スケール等のパラメータを JC で決めて CC で測る、CC で決めて JC で測る、の
  両方向を出す。同じレースで決めて同じレースで測った数字は精度として報告しない
- 公式 PDF 2 ページ目の「先頭との差（秒、200m ごと）」を取り込めていれば（#3）、それを中間の照合に使う（距離ではなく秒の差
  なので、先頭の速度で m に直して比べる）

### 1.4 区間通過時刻への変換（`to_laps.py`）

1. **先頭の位置・時刻曲線** `s_L(t)`：DB のハロンタイム（`race_shosai.LAP_TIME1..n`）から先頭の 200m ごとの累積時刻を作る。
   `scripts/v4/data.py` の `leader_marks` と同じ規則（最初の区間は `距離 mod 200` または 200）を使い、地点間は線形補間
2. **映像の時刻と発走の対応**：発走（ゲートが開く瞬間）の映像時刻 `t0` を決める。第一候補は模式図の出現・動き出し、
   第二候補は先頭のゴール通過の映像時刻を走破タイムに合わせる。どちらを使ったかを JSON に書く
3. 各馬 `s_i(t) = s_L(t) − d_i(t)`。各 200m 地点 m を `s_i` が越える時刻を線形補間で求め、差分を `segments_200m_sec` にする
4. 図が消える区間（カメラ切替）は補間しない。区間の端点が欠けたら、その区間は `null` にして `gaps` に記録

### 1.5 精度の測定（`evaluate.py` → `docs/laps/broadcast-validation.md`）

```powershell
python -I scripts/broadcast/evaluate.py 2026112905050812 2026120607040211
```

- 公式（`data/laps/official/`）との区間ごとの誤差（映像 − 公式）：**区間ごと**の平均・SD・最大、**馬ごと**の最大、
  先頭からの距離の帯（〜10m / 10〜30m / 30m〜）ごとの平均・SD
- ゴールでの照合：累積の着順 vs 確定着順、総タイム vs `SOHA_TIME`
- 使える精度か：目安の案は「区間誤差の SD ≤ 0.2 秒、最大 ≤ 0.5 秒、ゴールの着順の一致率 ≥ 90%」。**閾値はこの案を報告に
  載せてオーナーが決める**（閾値は進めながら決める方針）。届かなければ崩れの原因を次の 3 つに分けて数字で示す
  - 読み取り：馬番の誤読・欠けの率（1.2 の検査）と、誤読を手で直した場合の誤差の変化
  - 図の更新間隔：実効 Hz と、更新の間の補間で生じる誤差（公式ラップを間引いて再現した場合の誤差）
  - 較正：スケールを公式に最適化した場合（理想）の誤差と、交差の較正での誤差の差

### 1.6 出力の形式（`paddock.laps-broadcast/v1`）

`data/laps/broadcast/<RACE_CODE>.json`。#3 の形式に合わせ、違いは次のとおり：

- `schema: "paddock.laps-broadcast/v1"`、`source.kind: "broadcast_schematic"`、`source.video_sha256`、`source.layout_version`、
  `source.t0_method`、`source.calibration`（どのレースで決めたスケールか）
- 各馬の `origin` はすべて `"broadcast_measured"`。走破タイム・上がり 3F は**入れない**（公式は DB にあるので混ぜない）
- `gaps`（図が見えなかった区間）、`read_rate`（馬番の読み取り率）

公式ラップのあるレースでも映像の測定値は `data/laps/broadcast/` に別に置き、`official/` と同じファイルにしない。

## 2. 本体：2026 年の GⅠ（1 の合格後）

```powershell
python -I scripts/broadcast/targets.py --gi 2026 --missing     # 対象の RACE_CODE と、映像が無いものの一覧
python -I scripts/broadcast/run.py --gi 2026                    # 映像があるレースを順に 1.2〜1.4 → data/laps/broadcast/
```

- 対象：2026 年の JRA 平地 GⅠ（フェブラリーS〜）。`data/g1_races.json` と DB の `GRADE_CODE='A'` で列挙
- JC 以降の公式ラップがあるレースは、映像の値も作って誤差を継続して記録する（精度の監視）
- レースごとに読み取り率・ゴールの照合が 1.5 の基準に届かないものは `data/laps/broadcast/index.json` の `qa: "fail"` にして残す
  （消さない）

## 3. 過去走：2026 年 GⅠ の出走馬

```powershell
python -I scripts/broadcast/targets.py --past-runs 2026 --missing
# -> data/laps/broadcast/past_runs_manifest.csv（馬ごと・日付順）と、必要な映像の一覧
```

- 範囲の解釈：馬ごとに「2025-01-01 以降の全走」と「直近 10 走」の**和集合**（どちらか多い方まで遡る）。JRA の 10 場のレース
  （`KEIBAJO_CODE` 01〜10）だけ。2026 年の GⅠ 当日の走自体は手順 2 の対象なので、ここでは**対象 GⅠ より前**の走だけ
- `past_runs_manifest.csv` の列：`horse_id, horse_name, run_date, race_code, venue, surface, distance, target_gi_race_code,
  target_gi_date`。`run_date < target_gi_date` を必ず満たす（スクリプトで検査して違反は 0 件であること）。同じ馬が複数の GⅠ に
  出ていれば行を分ける
- 測定はレース単位（1 レースの映像で出走馬全員が取れる）。`race_code` で重複を除いた一覧がオーナーに頼む映像の一覧
- まず件数（馬数・走数・ユニークなレース数）を出して Issue に報告し、映像の用意の量をオーナーが判断できるようにする

## 4. 報告（Issue #5 にコメント）

1 回目は手順 1 の結果だけ：模式図の観察（1.1 の決定事項）、読み取り率、JC・CC の区間誤差の表（交差の較正で）、ゴール照合、
「使える精度か」の案と、届かない場合の切り分け。オーナーの判断を待って手順 2 へ。

## 完了の条件

- [ ] `layouts.json`、`digit_labels.csv`、`scripts/broadcast/*.py`
- [ ] `docs/laps/broadcast-validation.md`（JC・CC の精度）と Issue #5 へのコメント
- [ ] （合格後）2026 年 GⅠ の `data/laps/broadcast/*.json` と `index.json`
- [ ] （合格後）`past_runs_manifest.csv` と件数の報告

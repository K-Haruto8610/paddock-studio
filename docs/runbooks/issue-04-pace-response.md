# Issue #4 ローカル手順：各馬ラップによる区間ペース応答の測定（設計変更版）

前提：[README.md](README.md) の 0〜2、[issue-03-official-laps.md](issue-03-official-laps.md) の経路が動くこと。ブランチは `exp/laps-official`（#3 と同じ）。

この作業は**表と記述を積むだけ**。「信号あり/なし」の判定はしない（同条件で複数レースたまるまで保留）。

## 1. 蓄積（GⅠ ごとに繰り返す）

対象は 2026 年の残りの GⅠ（`data/g1_races.json` の順。次は 12/13 阪神JF）。各レースで、公表の翌日夜以降に：

```powershell
git pull --ff-only
python -I scripts/laps/fetch_official.py --list
python -I scripts/laps/fetch_official.py --race <RACE_CODE>
python -I scripts/laps/ingest_official.py <RACE_CODE>
python -I scripts/laps/check_official.py <RACE_CODE>
python -I scripts/laps/race_table.py                  # 下の 2 を全レースで作り直す
git add data/laps/official docs/laps && git commit -m "Official laps: <レース名> <日付>"
```

- DB にそのレースの結果（`race_shosai`・`umagoto_race_joho`）が入っていることが前提（照合に使う）。入っていなければ DB の更新を
  オーナーに頼み、それまでは PDF の取得までにとどめる
- `data/laps/official/index.json` は 1 レース 1 行：`race_code, name, date, venue, surface, distance, going, field_size,
  n_segments, checks_ok（bool）, ingested_at`。この一覧が「取り込んだレースの一覧」

## 2. レース間の表（`scripts/laps/race_table.py` → `docs/laps/race-table.csv` と `docs/laps/race-table.md`）

1 レース 1 行。**条件の列を必ず併記**し、md では条件（芝/ダ × 距離帯 × 馬場）でグループ分けして並べる。条件の違う行どうしの
差や相関は書かない。

| 列 | 定義 |
|---|---|
| race_code, name, date | |
| surface, distance, distance_band, going, venue, field_size | 条件。距離帯は 〜1400 / 1600〜1800 / 2000〜2200 / 2400〜（`distance_band`） |
| leader_600_1200 | **先頭**の 600〜1200m の所要秒。先頭 = 各地点で累積タイムが最小の馬（地点ごとに入れ替わってよい）。= `min累積(1200) − min累積(600)`。公式ハロンタイムからの同じ値も `leader_600_1200_official` として並べる |
| leader_600_1200_per200 | 上を 3 で割った値（距離の違うレースを同じ表に置くための補助。比較には使わない） |
| final600_mean, final600_sd | 完走馬の終盤 600m（`sum(segments[-3:])`）の平均と標本 SD |
| final600_leader | 先頭（ゴール時の 1 着馬ではなく、残り 600m 地点で先頭の馬）の終盤 600m |
| collapse_n, collapse_rule | 「終盤で大きく崩れた馬」の頭数と、使った規則の名前 |
| first400_fastest_no, first400_fastest_final600_rank | 出だし 0〜400m が最速の馬の馬番と、その馬の終盤 600m の順位（レース内） |
| last200_drop_max_no, last200_drop_max_sec | 最終 200m − その前の 200m が最大の馬と、その値 |

**崩れの規則**（閾値は作業を進めながら決める方針のため、最初は次の 2 つを並べて両方の頭数を出し、どちらを主にするかはオーナー判断）：

- `R1`：終盤 600m がレースの完走馬の中央値 + 1.5 秒以上
- `R2`：最終 200m − その前の 200m ≥ +1.0 秒

規則を変えたら表の全行を作り直し、規則の変更履歴を `docs/laps/race-table.md` の末尾に残す。**新しいレースを見てから規則を
変えない**（変えるときは変更日と理由を書き、変更前の数字も残す）。

距離が 1200m 以下のレースは 600〜1200m が終盤と重なるので `leader_600_1200` を空欄にし、`notes` に書く。

## 3. レース内の記述（`docs/laps/race-notes.md` に 1 レース 1 節）

中盤（600〜1200m）は見ない。各レースで次だけを書く：

1. 出だし 0〜400m の上位 3 頭（速い順）と、それぞれの終盤 600m の順位・最終 200m の落ち
2. 最終 200m で大きく落とした馬（`R2` に当たる馬、無ければ落ちの上位 3 頭）の馬番・馬名・着順・出だし 0〜400m の順位
3. 公式の前半 3F・1000m 通過・上がり 3F（レースの値）

脚質のラベルは付けない（ラップに無い）。「逃げ」「差し」などの語を使わず、「0〜400m 最速」「残り 600m 地点で先頭」のように
地点で書く。

## 4. 報告（Issue #4 にコメント、レースを足すたびに 1 コメント）

- 足したレースの照合結果（#3 の `check_official.py` の要約）
- `docs/laps/race-table.md` の該当グループの表（条件の同じ行だけ）
- 3 の記述
- 末尾に「判定：保留（同条件 n レース）」と、その時点の同条件の件数

## 完了の条件（継続作業なので区切りごと）

- [ ] 阪神JF を取り込み、表と記述を更新、Issue #4 にコメント
- [ ] 以後 GⅠ ごとに同じ
- [ ] 同条件（同じ芝ダ・距離帯・馬場区分）が 3 レース以上たまったら、判定に進むかをオーナーに諮る（諮るだけで判定はしない）

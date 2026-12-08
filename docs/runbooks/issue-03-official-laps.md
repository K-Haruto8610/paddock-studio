# Issue #3 ローカル手順：JRA 各馬ラップタイムの取り込み（ジャパンC・チャンピオンズC）

前提：[README.md](README.md) の 0（準備）・1（置き場所）・2（規律）。ブランチは `exp/laps-official`。

## 出典（2026-12-08 確認）

- JRA の告知（2026-11-23）：GⅠ の各馬ラップタイムを、トラッキング（衛星測位）に基づく**参考値**として**レース翌日**に
  公式サイトで公表する。ジャパンC（11/29）から開始、以後 GⅠ で原則継続。成績表の公式記録とは異なり得る
  （https://www.jra.go.jp/news/202611/112302.html）
- 読み方の解説：https://www.jra.go.jp/datafile/seiseki/laptime/mikata.html 。PDF の一覧は `https://www.jra.go.jp/datafile/seiseki/laptime/`
  （解説ページのパンくず）。個々の PDF の URL の規則は解説ページに無いので、一覧ページのリンクから取る
- PDF の構成（解説ページより）
  - 1 ページ目「ラップタイム表」：**トラッキング値（参考）** = 各区間タイム・テン 3F・1000m 通過・上がり 4F・上がり 2F・
    前半/後半の最高速度。**公式値** = 走破タイム・上がり 3F・ハロンタイム（＝レースのラップタイム）。1 ハロン = 200m。
    区間数が奇数のときは中央の区間を前半に数える。各項目の上位 3 頭は赤の濃淡（同値で 3 頭を超えることあり）
  - 2 ページ目「位置取り図」：200m ごとに**先頭との差を 0.1 秒単位**で示す。差が一定以上の馬は下端に差の数字つきで置く
    （例 +4.6）。競走中止馬は中止地点まで

## 手順

### 1. PDF の取得（`scripts/laps/fetch_official.py`）

```powershell
python -I scripts/laps/fetch_official.py --list                       # 一覧ページから（レース名, 日付, PDF URL）を表示
python -I scripts/laps/fetch_official.py --race 2026112905050812      # ジャパンC
python -I scripts/laps/fetch_official.py --race 2026120607040211      # チャンピオンズC
```

- 取得は `scripts/jra_client.py` の `fetch` と同じ作法（2.5 秒間隔・キャッシュ）。ただし `fetch` は HTML を文字列で返すので、
  PDF 用にバイト列を返す関数を `jra_client.py` に**追加せず**、`scripts/laps/` 側に同じ作法の小さな関数を書く（既存の生成経路の
  ファイルを変えないため）
- 保存先：`outputs/laps/pdf/<RACE_CODE>.pdf`（git 管理外）。SHA-256 と取得日時と URL を JSON の `source` に書く
- 一覧ページのレース名・日付と `data/g1_races.json`・DB の `race_shosai`（`KAISAI_NEN+KAISAI_GAPPI`、`KEIBAJO_CODE`、`KYORI`）を
  突き合わせて `RACE_CODE` を決める。一致しなければ止めて報告
- 一覧ページが取れない・PDF が未公表のとき：`--list` の結果を報告に貼り、経路（スクリプトと検査）だけコミットする（Issue の指示どおり）

### 2. PDF → JSON（`scripts/laps/ingest_official.py`）

```powershell
python -I scripts/laps/ingest_official.py 2026112905050812 2026120607040211
```

- `pdfplumber` の `page.extract_tables()` で 1 ページ目の表を読む。うまく切れない場合は `page.extract_words()` の座標で列を組む
- 表の見出しの文字列で列を同定する（列の位置を決め打ちしない）。見出しの読み取り結果は `--dump-header` で表示できるようにする
- 赤の網掛け（上位 3 頭）は値に影響しないので読まない
- 2 ページ目（位置取り図）は**取れれば**各馬の `gap_to_leader_sec`（200m ごと）として保存する。#5 の模式図の検証にそのまま
  使えるため。読み取りが難しければ省略し、`notes` に「位置取り図は未取り込み」と書く
- 出力は下の形式で `data/laps/official/<RACE_CODE>.json`。あわせて `data/laps/official/index.json` に 1 行足す

#### 形式（`paddock.laps-official/v1`）

```json
{
  "schema": "paddock.laps-official/v1",
  "source": {"kind": "jra_official_pdf", "url": "...", "sha256": "...", "fetched_at": "2026-12-08T21:00:00+09:00",
             "note": "トラッキングに基づく参考値（JRA）。区間・テン3F・1000m・上がり4F/2F・最高速度は参考値、走破タイム・上がり3Fは公式値"},
  "race": {"race_code": "2026120607040211", "name": "チャンピオンズカップ", "date": "2026-12-06",
           "venue_code": "07", "venue": "中京", "surface": "dirt", "distance": 1800, "track_code": "23",
           "going": "重", "field_size": 16},
  "segment_edges_m": [0, 200, 400, 600, 800, 1000, 1200, 1400, 1600, 1800],
  "horses": [
    {"finish": 1, "number": 5, "name": "...", "horse_id": "2021xxxxxx", "status": "finished",
     "segments_200m_sec": [12.5, 11.0, 12.6, 12.4, 12.5, 12.4, 12.1, 12.0, 12.8],
     "time_sec": 110.3, "first_3f_sec": 36.1, "pass_1000m_sec": 61.0,
     "last_4f_sec": 49.3, "last_3f_sec": 36.9, "last_2f_sec": 24.8,
     "top_speed_first_half_kmh": 62.1, "top_speed_second_half_kmh": 60.4,
     "gap_to_leader_sec": [0.0, 0.3, ...],
     "origin": {"segments_200m_sec": "tracking", "time_sec": "official", "last_3f_sec": "official",
                "first_3f_sec": "tracking", "pass_1000m_sec": "tracking", "last_4f_sec": "tracking",
                "last_2f_sec": "tracking"}}
  ],
  "leader_laps_official_sec": [12.5, 11.0, ...],
  "checks": {"...": "下の 3 で埋める"},
  "notes": []
}
```

- 値の例は形を示すための仮の数字。`race` の各値は DB から引いて PDF と照合する（PDF だけに頼らない）
- `segment_edges_m`：距離が 200 で割り切れないレース（有馬記念 2500m など）は最初の区間が `距離 mod 200`。PDF の区切りをそのまま写し、
  区間数 = `len(segment_edges_m) - 1` を照合する（JC 12 区間、CC 9 区間）
- `horse_id` は DB の `KETTO_TOROKU_BANGO` を馬番で引いて入れる（PDF には無い）
- `status`：`finished` / `stopped`（競走中止。区間は中止地点まで、以後は `null`）/ `scratched`（取消・除外。行を残して区間は空）
- 公式値と参考値を混同しないよう、`origin` を必ず持つ

### 3. 照合（`scripts/laps/check_official.py`、必須）

```powershell
python -I scripts/laps/check_official.py            # data/laps/official/*.json 全部
```

各レース・各馬で次を計算し、JSON の `checks` と標準出力に書く。**値は直さない。** 外れは一覧で出す。

| 検査 | 内容 | 合格の目安（外れても止めずに記録） |
|---|---|---|
| 頭数 | 完走馬の行数 = DB の完走頭数（`IJO_KUBUN_CODE` が正常の頭数）、馬番の集合が一致 | 完全一致 |
| 区間数 | 全馬で `len(segments) = len(edges) - 1` | 完全一致 |
| 合計 = 走破タイム | `sum(segments) − time_sec` | 丸めの範囲。各区間 0.1 秒丸めなら理論上 ±0.05×区間数、実務上 **|差| ≤ 0.1 秒**で合格、超えたら列挙 |
| 上がり 3F | `sum(segments[-3:]) − last_3f_sec`（公式） | |差| ≤ 0.1 秒 |
| 上がり 4F・2F・テン 3F・1000m | 区間からの再計算と PDF の参考値 | |差| ≤ 0.1 秒（同じトラッキング由来なのでほぼ一致のはず） |
| 公式との照合 | PDF の走破タイム = DB の `SOHA_TIME`、上がり 3F = `KOHAN_3F`、ハロンタイム = DB の `LAP_TIME1..n` | 完全一致 |
| 先頭の整合 | 各 200m 地点の全馬の累積タイムの最小 ≒ 公式ハロンタイムの累積 | 記録のみ（トラッキングと公式計時の差として報告） |
| 着順 | 累積タイムの順位（ゴール）と確定着順の不一致 | 記録のみ（同着・ハナ差で入れ替わり得る） |

`npm run test:py:static` に組み込むかは報告のあとで判断（今回は単体のスクリプトにとどめる）。

### 4. 公開済み予想との比較（`scripts/laps/compare_forecast.py`、最初の使い道＝検証だけ）

```powershell
python -I scripts/laps/compare_forecast.py 2026120607040211 2026112905050812
# -> docs/laps/compare-2026120607040211.md、docs/laps/compare-2026112905050812.md（表と図の元データ CSV も同じ場所）
```

比較の相手は `public/data/pace_forecasts.json`（`main` の公開値。読むだけ）。

**チャンピオンズC（v4 + P2）**
- 予想側は各馬の `horses[n].v4.split200`（200m ごとの**累積**秒、1000 サンプルの代表値）と `v4.marks`、レースの `pace`
  （`label: "H"`、`early: -1.03`、`v4.prior`・`v4.q`）
- 実測側は累積 = `cumsum(segments_200m_sec)`
- 出すもの
  1. 各馬・各 200m 地点の累積の誤差（予想 − 実測）と区間の誤差（差分の差）。馬 × 区間の表と、区間ごとの平均・SD・最大
  2. **先頭馬（パイロマンサー）基準の切り分け**：パイロマンサーの実測区間 vs その馬の予想区間を並べ、ペースの外れ（H と読んで
     実測 1000m 通過 61.0 の中だるみ）がどの区間で生じたか。前半 3F・600〜1000m・1000〜1200m・終盤 600m に分けて誤差を合計する
  3. **上がりの偏り（+1.76 秒）**：各馬の上がり 3F の予想 − 実測の平均が +1.76 秒になることを再現し（再現できなければ定義の違いを
     書く）、その偏りが「先頭の時計の外れ（全馬共通の成分）」と「先頭からの差の外れ（馬ごとの成分）」のどちらから来るかを、
     各馬の累積誤差 = 先頭の累積誤差 + 先頭との差の誤差 に分解して示す
- `v4.split200` の 1 サンプル代表値の定義（中央値か平均か）は `scripts/v4/c_card.py`・`simulator.py` で確認して報告に書く

**ジャパンC（v2.0）**
- v2.0 は区間タイムを出さない。比べられるのは (a) 各角の先頭からの馬身差 `positions[].gap`、(b) 上がり 3F `last3`、
  (c) レースのペース `pace.label: "M"` / `early: -0.64`
- (a) 角の位置（m）は `scripts/v4/courses.py` の `race_course` で求め、実測側はその地点の先頭との差（秒）を累積タイムの線形補間で
  出す。馬身 ↔ 秒は既存の約束「1 秒 = 5 馬身」（README の「ゴールは…1 秒＝5 馬身」）で換算し、換算の仮定を報告に明記する
- (b) `last3` − 実測上がり 3F（公式）。平均・SD・最大と、着順上位 5 頭の個別
- (c) `pace.early` の定義（単位・基準）は `scripts/pace_model.py` を読んで報告に書き、実測の前半 3F・1000m 通過と並べる

### 5. 報告（Issue #3 にコメント）

- 取り込んだ 2 レースの照合表（3 の表の各検査の最大の差と外れの件数）
- CC の切り分けの要約（区間ごとの誤差の表 + 3〜5 行の記述）、JC の比較の要約
- 漏れ検査（README 2-3）の結果、`public/data`・モデルに差分が無いこと
- 判断事項（例：`check_official.py` を CI に入れるか、位置取り図を取り込むか）

## 完了の条件

- [ ] `data/laps/official/2026112905050812.json`（18 頭 × 12 区間）と `2026120607040211.json`（16 頭 × 9 区間）、`index.json`
- [ ] `check_official.py` の出力（外れがあれば列挙）
- [ ] `docs/laps/compare-*.md` の 2 本
- [ ] Issue #3 へのコメント

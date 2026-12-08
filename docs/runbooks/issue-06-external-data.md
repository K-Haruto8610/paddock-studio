# Issue #6 ローカル手順：DB に無い情報の取得（調教・クッション値・気象・コース標高）

前提：[README.md](README.md) の 0〜2。ブランチは `exp/external-data`。項目は独立に進め、**項目ごとに** Issue #6 へコメントする。

どの項目も「保存と一覧化」まで。特徴量化・モデル組み込みはしない。一覧は `docs/external-data/README.md` に項目ごとの節を持ち、
各節に「出典 URL・取得日・期間・件数・欠損・時点の規則（いつ観測できる情報か）・ファイルの場所」を書く。

## 1. 調教データ（JRA-VAN の坂路・ウッドチップ）

### 1.1 有無の確認（読み取り専用、`scripts/external/check_training.py`）

```powershell
python -I scripts/external/check_training.py
```

スクリプトがすること（`SHOW` と `SELECT` だけ。`scripts/v4/check_columns.py` と同じ接続の作法）：

1. `SHOW TABLES` から名前に `CHOKYO`・`HANRO`・`SAKURO`・`WOOD`・`SLOP`・`TRAINING` を含む表を拾う（大小文字は無視）。
   調教**師**の列（`CHOKYOSHI_*`）とは別物なので、表名で探す
2. 見つかった表ごとに `SHOW COLUMNS`、年別の行数、日付列の最小・最大、馬の ID 列（血統登録番号）の有無
3. 結果を `outputs/external/training_check.json` に保存し、要約を表示

### 1.2 分岐

- **表があり、行も入っている** → 1.3 へ
- **表はあるが空、または期間が欠けている** → mykeiba 側の取得設定の問題の可能性。オーナーに確認を頼む項目：
  mykeiba の取得対象（JV-Link のデータ種別）に**坂路調教（データ種別 `SLOP`）**と**ウッドチップ調教（`WOOD`）**が
  入っているか、セットアップ（過去分の一括取得）を実行したか。**取り込みは mykeiba 本体の機能でオーナーが行う**
  （このリポジトリのスクリプトは DB に書かない）
- **表が無い** → mykeibadb がこのデータ種別に対応していないか、版が古い可能性。mykeibadb の版と、対応表（mykeibadb の
  ドキュメントのテーブル一覧）をオーナーに確認してもらう。並行して JRA-VAN DataLab の契約でこのデータ種別が提供範囲内かを
  確認（JRA-VAN の「データ種別一覧」）。どちらが原因かを切り分けて報告する
- データ種別名・提供範囲・ウッドチップの提供開始年は、上の公式資料で**確認した結果**を報告に書く（推測で書かない）

### 1.3 保存（`scripts/external/export_training.py`）

```powershell
python -I scripts/external/export_training.py --from 2020-01-01
```

- 出力：`outputs/external/training/training.parquet`（大きいので git 管理外。スクリプトで再現できる）
- 列：`horse_id`（血統登録番号）、`date`、`time`（あれば）、`place`（美浦/栗東）、`kind`（坂路/ウッド）、各区間タイム
  （元の列名のまま + 秒に直した列）、コース・方向（ウッドにあれば）
- **時点の規則**：あるレースに使える調教は `date < レースの日付`（同日の調教は使えない扱い。厳密に前日以前）。この規則で
  「レースごとの最終追い切り（レース日の 14 日前〜前日で最も新しい 1 本、坂路とウッドを別に）」を引く関数を
  `scripts/external/training_view.py` に置き、2026 年 GⅠ の出走馬分だけを `data/external/training/gi2026_last_works.csv` として
  コミットする（一覧と目視確認用。量が小さい）
- 検査：`gi2026_last_works.csv` の全行で `work_date < race_date` であること（違反 0 件）、出走馬のうち調教が引けない馬の数

## 2. クッション値（JRA 公式）

### 出典（2026-12-08 確認）

- 開催ごとの一覧 PDF：`https://www.jra.go.jp/keiba/baba/archive/<年>pdf/<場>NN.pdf`（例 `2026pdf/tokyo04.pdf` = 2026 年
  第 4 回東京）。中身は「開催日次・測定月日・曜日・使用コース（A/B…）・芝クッション値（測定時刻と値）・含水率（測定時刻、
  芝とダートのゴール前・4 コーナー）」。開催日は朝 7:00 ごろの測定、金曜にも測定がある
- 解説：https://www.jra.go.jp/keiba/baba/kaisetsu/ （前日・当日の値を「馬場情報」で公表）

### 手順（`scripts/external/fetch_cushion.py`）

```powershell
python -I scripts/external/fetch_cushion.py --probe          # 場 × 年 × 回で存在する PDF の一覧（HEAD 相当、キャッシュ）
python -I scripts/external/fetch_cushion.py --from 2020      # PDF を取得して読む
```

- 場の名前は `sapporo hakodate fukushima niigata tokyo nakayama chukyo kyoto hanshin kokura` を試し、実際に存在した名前を
  スクリプトの表に固定する。回は 01〜06（または開催の実績から DB で引く：`race_shosai` の `KEIBAJO_CODE`・`KAISAI_KAI`）
- **遡れる範囲の確認**：2026 年から年を下げて、PDF が存在する最も古い年を `--probe` で特定し報告する
- PDF は `pdfplumber` で表を読む。読み取り結果は 1 開催ごとに PDF の行数と一致することを検査
- 出力：`data/external/cushion/cushion.csv`（1 行 = 1 測定）
  `date, weekday, venue_code, kai, nichi(開催日でなければ空), course_layout(A/B/C/D), cushion, cushion_time,
  moisture_turf_goal, moisture_turf_4c, moisture_dirt_goal, moisture_dirt_4c, moisture_time, source_url, source_sha256`
- レースとの対応表：`data/external/cushion/race_cushion.csv`（`race_code` → その日の朝の測定。**同日朝の測定はレース前に公表
  されるので使える情報**として扱い、`observed_before_post = true` を持たせる。発走時刻は DB `race_shosai.HASSO_JIKOKU`）
- 欠損（開催日なのに値が無い、ダート単独の日など）は空のまま残し、件数を報告

## 3. 気象（気象庁の過去データ）

### 手順（`scripts/external/fetch_weather.py`）

1. **観測点の選定**（一度だけ）：気象庁の「アメダス観測所一覧」（https://www.jma.go.jp/jma/kishou/know/amedas/kaisetsu.html
   にある地点一覧の CSV）から、各競馬場の座標に最も近く、**風・気温・降水量**を観測している地点を選ぶ。競馬場の座標は
   公式所在地から地図で取り、`data/external/weather/venues.json` に（場コード・名前・緯度・経度・選んだ地点の
   都府県番号 `prec_no`・地点番号 `block_no`・距離 km・選定理由）を書く。最寄りが 10km を超える場は報告で目立たせる
2. **取得**：過去の気象データ検索の 10 分値のページ（`https://www.data.jma.go.jp/stats/etrn/view/10min_a1.php?prec_no=..&block_no=..&year=..&month=..&day=..`、
   気象台など官署は `10min_s1.php`）。URL の形と表の列は実際のページで確かめてから固定する。1 場 × 1 開催日 = 1 ページなので、
   `race_shosai` から（場, 日付）の組を重複なく作って取得する（`jra_client.py` と同じ間隔とキャッシュ、ラベル `jma`）
3. **レース単位にする**：発走時刻（`HASSO_JIKOKU`）について
   - `pre_*`：発走時刻**以前**で最も近い 10 分値の風速・風向・気温（発走前に観測できる値）
   - `post_*`：発走時刻を含む 10 分値（記録用。発走時点の値なので「レース中の条件」として区別）
   - 降水量：発走前 1 時間・3 時間・当日 0 時から発走までの合計、前日の合計
4. 出力：`data/external/weather/weather_10min/<場>/<年>.csv`（取得した 10 分値をそのまま。大きすぎれば outputs に置いて
   要約だけコミット）と `data/external/weather/race_weather.csv`（1 行 = 1 レース）
5. 検査：レースの何 % に値が付いたか（欠測の 10 分値は気象庁の記号のまま `raw_flag` に残す）

風向をホームストレッチに対する向かい風・追い風に直す計算は**特徴量化にあたるので今回はしない**。

## 4. コース標高（JRA 公式のコース案内、一度きり）

### 現状

- 取得済み：東京（手読み）、中山・京都・阪神・中京の芝（`scripts/digitize_jra_courses.py`）。中京はダートも
- 未取得：**中山・京都・阪神のダート**と、**札幌・函館・福島・新潟・小倉の全コース**（v4 設計書 6.1 の可用表、B4 で
  未取得 9,676 レースが較正から外れた）

### 手順

1. 出典は `references/jra/README.md` と同じ `https://www.jra.go.jp/facilities/race/<venue>/course/index.html`。未取得のコースの
   高低断面図の画像を `references/jra/<venue>/` に保存（既存の 4 場と同じ置き方。出典と取得日を README に追記）
2. 読み取りは `scripts/digitize_jra_courses.py` の断面図の読み取り（図枠の目盛りで高さを校正、平坦と一定勾配の折れ線に
   当てはめ）を**関数として呼ぶ**新しいスクリプト `scripts/external/digitize_elevation.py` で行う。既存スクリプトは
   `app/courseData.ts`（表示の生成経路）を書き換えるので**実行しない**
3. 出力：`data/external/elevation/<venue>_<kind>.json`（`[残り距離 m, 相対高さ m]` の折れ線、`app/courseData.ts` の `profiles` と
   同じ向き・同じ単位）と、可用表 `data/external/elevation/availability.csv`（場 × 芝ダ × 内外：取得済み／未取得／直線）
4. 検査：断面図の高低差が JRA の数値（コース案内に書かれた高低差）と一致するか（`scripts/check_geometry.mjs` の高低差の
   検査と同じ考え方）、1 周の始点と終点の高さの一致、目視の重ね描きを `outputs/external/elevation-check/` に出す
5. `scripts/v4/elevation.py` の `profiles()` に新しいデータを読ませるかは**別途の判断**（v4 の経路を変えるため）。報告の
   判断事項に入れる

## 5. テキスト（調教師・騎手コメント、次走への言及）：**着手しない**

収集はせず、論点の整理だけを `docs/external-data/text-sources.md` に書いて報告する。整理する観点：

- 候補の収集先ごとに：提供元、利用規約の該当条項（自動取得・複製・再配布の可否）、`robots.txt`、API や公式配信の有無、
  有料会員向けかどうか
- 著作権：コメント記事は著作物。情報解析のための複製（著作権法 30 条の 4）の範囲と、規約（契約）で禁止されている場合の扱い
- 保存してよい形（原文を残すか、抽出した構造化情報だけを残すか）と、このリポジトリ（公開範囲）に置けるか
- DERBY ROOM は対象外（従来どおり教師・検証専用）

法的判断はしない。論点と出典の条文・規約の引用（URL つき）を並べ、可否はオーナー判断とする。

## 報告（項目ごとに Issue #6 へコメント）

各コメントに：出典 URL・取得日・期間・件数・欠損・時点の規則・ファイルの場所・検査結果・判断事項。

## 完了の条件

- [ ] 1：`training_check.json` の要約と分岐の結果（取り込めない場合は原因の切り分け）。取り込めた場合は `gi2026_last_works.csv`
- [ ] 2：`cushion.csv`・`race_cushion.csv`、遡れた最古の年
- [ ] 3：`venues.json`・`race_weather.csv`
- [ ] 4：未取得コースの `data/external/elevation/*.json` と `availability.csv`
- [ ] 5：`text-sources.md`
- [ ] `docs/external-data/README.md` の一覧

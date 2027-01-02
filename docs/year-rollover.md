# K0　正式予想の年上限と対象日の受け渡し（2027-01-02）

**2026 年の 3 戦で、基準版と変更版の 17 ファイルが全バイト一致した。年境界 4 例も登録値どおりだった。**

検索年の上限は対象日 D の年。 両事前予想は D より前の履歴を使い、v4 は翌日未満のデータから対象の出馬表だけを当日分として残す。12 月 31 日も上限は D の年になる。履歴の起点、特徴量、学習・較正の締切、保存モデルは変更していない。

**1 月の予想の前に K8 と DB の更新が必要。** 保存履歴の不足 253 戦は K0 では直していない。ダートの展開別予想が停止する既存の問題は K9 が扱う。制作機の固定版は未変更。

| 版 | 役割 |
|---|---|
| `65ea148ab376e6238ff1b33ddc19b484b023012b` | 起点の origin/main。作業枝は `codex/year-rollover` |
| [当初登録](year-rollover-prereg.md) `56da62f33d710728aba7ca0f3fc1b7a30b781e55` | 変更範囲、入力、合成例、停止条件 |
| `49903e0eb3e200693696f398f997ddfccb20c20f` | 保存履歴の不足を報告。Opus 検収後に K8 を分離 |
| [再登録](year-rollover-prereg-2.md) `520ca26135db9c4fc7be8a46a41ad8ec0e8cca45` | K9 分離後の 3 戦と照合方法。Opus が実装前に commit・push。変更前の実行コードと入力一覧は 3 戦とも同じ |
| `f687bb471dfa26412d6391a3be77457180ab04bb` | 修正・試験・比較用スクリプト。Opus が再現に使ったコードとの一致を検収し、commit・push 済み |

最初は保存表の不足、次にチャンピオンズカップの変更前の異常終了で停止した。Opus が前者を K8、後者を K9 に分け、変更後の結果を見る前に比較条件を再登録した。

## 正式経路の棚卸しと修正

上限を変更した SQL は馬柱、P2、騎手等の履歴、レーティング、v4 走表、年齢群の 6 か所。

ファイルは特記以外 `scripts/` 配下。左の行は再登録版、矢印の先は変更版。年の検索は日付を検査したうえで 4 桁の文字列を SQL の `%s` に渡す。下限は 2020 年。年単位で読んだ後の日付フィルターを維持した。絞り込みを SQL に移すと、除外前の行数を使う `excludedRows` の意味が変わる。

| 箇所 | 入力、日付の扱い、判定 |
|---|---|
| `fetch_entries.py:155–188,227–235`、`g1_master.py:26–52`、`check_entries.py:24` | 取得期間の両端を日付で指定。年ごとの開催場変更をマスターで照合。年の固定上限なし。保存済み出馬表と合成例を使用 |
| 制作側 `tasks/official_forecast.py`、`publish_race.py:40–45,56–76,91–107` | 固定版で開催 ID と出馬表を照合し、両事前予想に D、v4 に D+1 を渡す。当日だけ発走前観測を別途取得。過去再現では外部に接続しない |
| `build_forecasts.py:107,117` → 110,123、`pace_model.py:117,1446` → 119,1451 | 記名競走を 2026 年までしか読まなかった。両方の `--race` に対象日を必須とし、ID・出馬表日付を照合。D の年まで読み、履歴は厳密に D 未満。対象走を指定しない学習用 CLI の従来動作は維持 |
| `pace_model.py:232` → 235 | 騎手等の全競走履歴にも D の年を指定。現行の正式経路は `load_history` を呼ばない。`experiment_jockey_class_margin.py:51–53` と同じ位置引数と結合を試験。騎手特徴の追加なし |
| `rating_index.py:24–34` → 25–46 | 平地全走のレーティング。事前予想は `load_runs(D)`、出馬表は `load_card_runs(D+1)`。両者の検索年は D の年。引数の省略はエラー。診断用 `retro_gi.py:95` の明示的な `None` は全期間指定として残した |
| `v4/data.py:63` → 65、`v4/c_card.py:69–95,107,117,174` → 70–99,111,122,179 | 走表と年齢群の 2026 年上限を撤去。`forecast_dates.py` で排他的上限から D を復元。別の同日競走は除外し、対象結果を伏せる。レーティング表も同じ ID に限定。結果のある前日以前の最終日を `resultsThrough` に記録 |
| 変更後 `v4/c_card.py:210–222`、`race_day.py:136,213,249`、`jra_track.py:30` | 初海外走は日付パラメーターで抽出し、書込先を隔離。当日観測は開催日・馬場・発走前の時刻を照合。同日先行競走の確定値は当日観測専用 |
| `v4/track_load.py:37,134–149,183`、`v4/wet_fit.py:81–95` | 20200101 から `resultsThrough` までの同一馬場種別・有効な完走が対象。締切が D 以降なら拒否。血統、本人と騎手の履歴に対象結果を足さない |
| `v4/regime_card.py:22–34,64`、`v4/c_common.py:36`、`v4/simulator.py:815–845,906–911` | 展開別は開催 ID と日付を照合。20250101 は時計区分の参照締切。公開用の 20261231 は検証窓の末日で、出馬表からの publish に適用されない |
| `v4/whatif_stage.py:17–21`、`build_race_conditions.py:70–72`、`check_dataset.py:7–16`、`check_published.mjs:46–65`、`app/dataSchema.ts:7–8` | 16 桁の ID・8 桁の日付、開催場、過去走を照合。コース履歴の 2019 年と公開データの 20251231 は下限。2027 年を拒む上限なし。マイル CS の実走リプレイ欠落の既存注記は今回の予想入力と別 |
| 対象外（K8） | `context_index.py:54` の固定上限は保存資産の作り直しで使う。**K8 で直す**。正式予想の出馬表用の年齢群は `v4/c_card.py` で直接取得する |
| 対象外 | 学習・較正の 20250601、20250901、20260101 等。実験・診断の `count_years.py`、`diagnose_db2.py`、`diagnose_db3.py`、`experiment_f0_context.py`、`experiment_jockey_class_margin.py`、`v4/check_columns.py`、外部気象取得の `external/jma_weather.py`。いずれも正式予想の対象走と履歴を選ぶ経路外 |

**直前開催の確定成績を確認する処理は正式経路に見当たらない。** `publish_race.py:14–15` は反映の遅れを説明する。最大日が D より前であることは確認するが、直前の開催日程や全件数との照合は行わない。委任票の指示に従い追加していない。

## 2026 年の再現と全バイト比較

比較は同じ保存入力から再現した基準版と変更版の間で行った。3 戦の保存予想、確定出馬表、DB で日付・場・馬場種別・距離と出走馬を照合。DB と出馬表では馬番・登録番号も照合した。事前予想の元になった平地結合は 2020〜2026 年の 324,778 行。馬柱の履歴行数は各 JSON の `model.historyRows`。馬場状態は確定後の DB の値に置き換えていない。

| 対象 ID | 条件 | D／排他的上限 | 履歴行数／最終結果日 | 実測 |
|---|---|---|---|---|
| `2026092706040911` | 中山 芝 1,200 m、16 頭 | 20260927／20260928 | 83,089／20260926 | 展開別 1,000 試行。上位 3 区分の標本数 97・104・75 |
| `2026112208050611` | 京都 芝 1,600 m、18 頭 | 20261122／20261123 | 84,913／20261121 | 展開別 1,000 試行。上位 3 区分の標本数 171・108・55 |
| `2026120607040211` | 中京 ダート 1,800 m、16 頭 | 20261206／20261207 | 85,466／20261205 | 通常版 1,000 試行。展開別は両版で同じ例外 |

**全 17 ファイルで相違 0 件。** 公開形式 6、両事前予想 6、What-If 3、芝の全試行 2。ファイルをバイト列として直接比較した。ID、全馬、過去走の日付、P2 適用先、生成時刻、試行数、芝の上位展開と試行ファイルの対応を検査。通常版と芝の展開別でスキップは 0。ダートの③は両版とも `RuntimeError: unsupported clock draws: 75/1000`。これは再登録で指定した例外の一致であり、ダートの展開別予想は作成できていない。

| 競走 | ID 別の相対パス | バイト数 | 両版共通の SHA-256 | 差のあるバイト数 |
|---|---|---:|---|---:|
| スプリンターズ S | `forecasts.json` | 17242 | `c1a78bf420a7da66be912850df02ba999e77fa3d6cc55aaf37f6c354983d0cd4` | 0 |
| スプリンターズ S | `pace_v20.json` | 6039 | `096a3fa816859bd008637f95d97f27423bb9718c568991e453f2d4178458183e` | 0 |
| スプリンターズ S | `v4/forecasts.json` | 17333 | `b21af45d2fb7c081862cf9ed510134f2bf41fb7f79199dd5ebacb527c957b665` | 0 |
| スプリンターズ S | `v4/pace_forecasts.json` | 40090 | `7714d9dc0a5961d6ae749a19e14e3e09391587324b2db6cc46fe0776fde9f9a7` | 0 |
| スプリンターズ S | `v4/regime-trials/<ID>.json` | 3292109 | `0059aea6a221a5d67210d8568ee67f528b321422e9b385abdf9eebc1eb19c047` | 0 |
| スプリンターズ S | `v4/what-if/<ID>.json` | 512657 | `d017fb6fcb98892c8d52de1e887a9572dc5038bdc2071a3f6fd3068da33e7a5d` | 0 |
| マイル CS | `forecasts.json` | 18460 | `58473556dd4a76934d0e2fc728c514688c3011f1ed8d9f4b3b85f951690aa917` | 0 |
| マイル CS | `pace_v20.json` | 6681 | `ff4cbc525a637f9f9645105f03d8c8a41cb6e72b0d5bd8f665af1a9ddae2e1d7` | 0 |
| マイル CS | `v4/forecasts.json` | 18603 | `93b0b9ff0f3b72de34ef31d77223a24b5e586deeac5e469b5c0e98e42eccdb3f` | 0 |
| マイル CS | `v4/pace_forecasts.json` | 45347 | `dd1f9b82c19fac7fc26bc03e4e086ba8f6be99f6793e9710ddb1992d6258654c` | 0 |
| マイル CS | `v4/regime-trials/<ID>.json` | 4433943 | `0c7ccae3e8fac98c93c26974fffcce854ddbe5a580a3c007c8ee60595d5b4f38` | 0 |
| マイル CS | `v4/what-if/<ID>.json` | 582702 | `f184e18fdc543c1ad71000970449e10ff6b8af5f68d54c9663ca6785ed067c64` | 0 |
| チャンピオンズカップ | `forecasts.json` | 15588 | `1cbc0c1abc2c3a7f19edca2c4565b192b6711e527e56c6a9e062eaff2a501490` | 0 |
| チャンピオンズカップ | `pace_v20.json` | 9684 | `10d18195d0d2d32cae06a69cfb90994165257a830cf2275fba5bf5d43634936c` | 0 |
| チャンピオンズカップ | `v4/forecasts.json` | 15683 | `a3678893350599fbfdcb46acc9a0dc03b6eff7cd8ff6dbd6caef4ca494c98027` | 0 |
| チャンピオンズカップ | `v4/pace_forecasts.json` | 17258 | `cbb76325566ba27e39ddac1196c733418bb35da0df1b4488df9605b0816ac0ac` | 0 |
| チャンピオンズカップ | `v4/what-if/<ID>.json` | 906778 | `9c172f3273294f9b85b8d13dbe52e39c11541edaa4404707e8c5354935f39afb` | 0 |

## 年境界の合成試験

[CI の検査](../tests/test_workflow_year_rollover.py) は標準ライブラリで `publish_race.generate` の引数、事前予想と出馬表の日付判定、6 か所の SQL と年パラメーター、日付の省略・矛盾を直接検査する。外部依存を代替し、SQL は送信直前で捕捉した。[制作機の検査](../tests/test_year_rollover_machine.py) は pandas 等を使い、DB 応答、出馬表、血統、馬柱のモデル出力などを合成する。実際の読み込み・集計関数を通し、P2 は推論前の特徴量を比較した。保存モデルを使った全体検査は上記の過去再現で行った。

全例とも対象は 1 戦 6 頭、6 騎手。表は実測で、[登録した期待値](year-rollover-prereg.md)との差はすべて 0。対象以外の同日競走と翌日競走は各 0 行。年齢群は 2、レース番号は 11。着順・時計・通過・ラップ・馬体重等の有無を変えた 2 通りで、履歴・発走前特徴量・レーティング・適性・騎手履歴・締切に差はなかった。

| 対象日 D | v4 上限（未満） | SQL の上限年 | 履歴の戦数／行数 | 各馬の良／道悪 | 各騎手の騎乗 | resultsThrough |
|---|---|---|---|---|---:|---|
| 20270101 | 20270102 | 2027 | 2／12 | 1／1 | 2 | 20261231 |
| 20270105 | 20270106 | 2027 | 3／18 | 2／1 | 3 | 20270104 |
| 20271231 | 20280101 | 2027 | 1／6 | 1／0 | 1 | 20271230 |
| 20280101 | 20280102 | 2028 | 2／12 | 1／1 | 2 | 20271231 |

```powershell
$py = 'E:/horserace_yosou/paddock-venv/Scripts/python.exe'
& $py -B -m unittest discover -s tests -p test_workflow_year_rollover.py
& $py -I -B -X utf8 tests/test_year_rollover_machine.py
& $py -B scripts/check_contracts.py
```

## 制作側の固定版切り替え案（未適用）

対象は制作ルートの `tasks/official_forecast.py`。切り替えはオーナーが判断する。現在の固定版にも制作資産にも変更を加えていない。

```diff
-COMMIT = '3e1413025213fc5c4c2e33b0e0a88be0c45d8623'
+COMMIT = 'f687bb471dfa26412d6391a3be77457180ab04bb'
@@
-SOURCES = 'cc91cde3996e081ea8f5214522c405a51f331a9297c0ec7681e75202a83f91cf'
+SOURCES = 'e6d7cd1fc06f5a9951a46bab7f998eb8dce933341a4b63b5ed074d53c1e2ccef'
```

`scripts/**/*.py` と `app/alignmentData.ts`、`app/courseData.ts`、`app/silkRegistrations.json` を対象に、パスから SHA-256 への辞書を `json.dumps(paths, sort_keys=True).encode()` で直列化し、再度 SHA-256 を取った。Opus は `sources.py` で Git blob を読み、Codex は基準・作業ツリー・再現用コピーの改行を LF にそろえて別に計算した。現行 179 件、候補 180 件の双方で件数と上記の値が一致した。切替先は検収済みのコード版。K8 と DB 更新、K9 の対応状況を確認してから運用を判断する。

## JV-DB と保存資産の記録（K8）

Opus が GⅠ マスターの相違・未知・欠落を各 0 件と確認した。制作機の `E:/horserace_yosou/paddock-studio/outputs` を読み取り、JV-DB と競走 ID を照合した。2026 年の JRA 平地（場 01〜10、トラック 10〜29）で、着順 01〜18 が 1 頭以上ある競走を数えた。判定単位は競走で、全馬の成績の完全性は別途確認が必要。

| 比較したもの | 実測 |
|---|---|
| JV-DB の競走詳細／馬毎レース情報 | 4,692 行／60,249 行。収録末日はともに 2026-12-27 |
| 2 表の平地結合 | 47,083 行、3,394 戦。うち確定着順あり 3,296 戦、最終 2026-12-20 |
| 保存競走表と保存遷移表 | 2026 年はともに 3,043 戦、最終 2026-11-29。全期間の競走 ID 集合も両表で一致 |
| DB の確定着順ありから保存表の ID を除いた差 | 11/28 に 23 戦、11/29 に 9 戦、11/30 に 11 戦、12/5・6・12・13・19・20 に各 35 戦。計 253 戦。11/28 より前は 0 戦 |
| DB の 12/26・27 | 各 23 戦の行があるが、確定着順ありは各 0 戦。上の 253 戦に含めない。2027 年の行もまだない |

**DB の更新だけでは保存表の不足は解消しない。**

1. [出馬表処理](../scripts/v4/c_card.py) の変更前 296 行が公開用の `Sim` を作る。[共通処理](../scripts/v4/c_common.py) 91〜108 行は `transitions.pkl` を読み込む。[シミュレーター](../scripts/v4/simulator.py) 441・453 行はその表から馬・区分別の累積値 `self.pgm` を作る。
2. 同 341〜362・538 行は、出馬表が渡された場合も、対象日より前の S1〜S3 の区間始点の秒差を走ごとに平均し、馬・区分ごとの過去平均を引く。保存表にない走は集計できない。620〜621 行で現在の秒差からこの平均を引いた `effort_proxy` が方策に渡る。公開用 seed 42 の S1・S2・S3 はいずれもこの列の係数が非ゼロ。通常予想（829 行）と[展開別予想](../scripts/v4/regime_card.py) 79 行が同じ処理を使う。
3. `c_card.history_rows`（141〜155 行）は DB から対象馬の過去走を読み直すが、そこで作るのは最初の観測点などの履歴。これで `self.pgm` を更新する処理はない。`resultsThrough` が DB の最終結果日でも、区間別の過去平均がその日までそろっている保証はない。

253 戦は抽出前の差分。各走の観測条件を通過する区間の件数や、特定の予想値が何秒変わるかは未測定。

### K8 で更新する範囲

- 制作側で 12/26・27 の確定成績を取り込み、次の対象日 D より前の直近開催までの収録を確認する。対象走の出馬表も必要。新年最初の開催に対しては少なくとも 12/27 までを照合する。
- `outputs/v4/transitions.pkl` の履歴は **11/28 から**再照合する。DB 確定済みの 12/20 までの差と、DB 更新後の 12/26・27 以降の確定分を対象にする。11/29 は 14 戦が既存のため、単純な末尾追加では不足と重複が生じ得る。競走・馬番・区間のキーで既存分と照合する。
- 現行の[遷移表作成処理](../scripts/v4/transitions.py) 508〜533 行は `runs.pkl`、`races.pkl`、`pace_expect.pkl`、`figure.pkl` を使い、走表とペース・能力の元データ末日がそろうことを要求する。更新時には年齢群の参照範囲と、`figure_b2.pkl`・`c/ability.pkl` の競走 ID と馬番の対応も確認する。学習・較正の締切や係数を動かす根拠はない。ここでは作成コマンドを実行していない。

### 保存資産の内訳

| 制作機 outputs 配下 | 全期間の行数 | 2026 年の行数 | 最終日と用途 |
|---|---:|---:|---|
| v4/races.pkl、v4/pace_expect.pkl | 各 23,025 | 各 3,043 | 20261129。競走条件・尺度、遷移表のペース |
| v4/runs.pkl、v4/figure_b2.pkl、v4/c/ability.pkl | 各 319,481 | 各 42,136 | 20261129。走・能力。走表で着順のある競走は 23,025 戦、未確定の出馬表だけの競走は 0 戦 |
| v4/transitions.pkl | 1,365,146 | 180,279 | 20261129。上記の履歴と締切前のコース型等。作成条件の today は 20261205 |
| v4/c/overseas_first.pkl | 267 | 34 | 20261213。各馬の初海外出走。出馬表実行ごとに書き出すため比較時は隔離する |
| v3/v20_sel_seed42.pkl | 3,049 | 0 | 20250831。235 戦、P2 係数の選定用 |

公開用 B2・ペースの尺度は 20250601 より前。方策 S0〜S3 は 20260101 より前、実測の末日 20251228。較正は 2025 年 6〜8 月の 300 戦。これらの固定期間を新しい履歴の不足と区別する。

## 実行時の入力と手順

作業場所は `E:/horserace_yosou/work/year-rollover`、以下の相対コマンドは `tree` から実行する。Windows 11、指定 Python 3.14.3、NumPy 2.4.4、pandas 3.0.2、LightGBM 4.6.0、PyMySQL 1.1.2、torch 2.15.0+cu132。前処理は直列、`PADDOCK_LOW_MEMORY=1`、`FIGB2_DEVICE=cpu`。OMP、OpenBLAS、MKL、NumExpr、BLIS、LOKY の並列数をそれぞれ 1 に指定した。

- 比較用の [replay_k0.py](../tests/replay_k0.py) は `publish_race.generate` から、対象 ID と D を両事前予想に渡す。v4 は同じ版が作った馬柱と P2 を使い、`--today D+1 --blank-results --K 1000 --seed 42 --what-if --going 未発表 --regimes models/regime/regime-model.json`。3 戦とも保存出馬表に馬場状態の記録はない。当日観測の再取得なし。出力に使う時刻だけを各対象日の日本時間 12 時に固定した。
- 各版に `scripts`、`data/g1_races.json`、`data/entries`、参照表 3 件、`models` と制作機の管理外入力 12 件を実体コピー。変更前の各 `inputs.json` は同じ 240 ファイルを指し、一覧自体の SHA-256 は `4ab1cda4d5ce803618099ac3fd4338a94db2aeb36814df9d121af96ca88a0791`。変更版は 241 ファイル、一覧は `033d3633593cfd155b40116ca06d675de7e488fa8400692b20c1c0e91c5308fd`。スクリプト以外の 64 ファイルを全件照合。各戦ごとに `V4_C_OUT` を別に作り、海外走の抽出も隔離。保存モデルと係数は更新せず、既存の `pace_expect.fit_at` の一時推定をそのまま実行した。
- 初回の基準は `baseline` に保存。最初の起動では出力先の二重作成、次いで 1 戦目の v4 起動前に整数引数の受け渡しで失敗した。比較用スクリプトを修正し、実行済みの事前予想を残して未実行の処理から続行した。マイル CS は `mile-base`。チャンピオンズカップは初回の両事前予想をそのまま `dirt-base` にコピーし、通常版の基準だけを追加した。変更版は `candidate` で全件を再生成。実際の命令と記録は同階層の `baseline.log`、`baseline-rest.log`、`mile-base.log`、`dirt-base.log`、`candidate.log`。
- **再登録②の実装上の補足**　変更前から `simulator.publish` は出馬表を渡すと `regime_model=None` でも `regime_card.py:66` で `Path(None)` を開こうとする。両版で同じ比較スクリプトが `simulator.py` の内容を照合した上で、メモリー上の比較用関数だけで 841〜844 行の展開別予想の付与を `regime_model is not None` の場合に限定した。`c_card.main` の出馬表・P2・馬場、通常シミュレーション、入力記録、What-If、JSON の書き出しはそのまま。出力後の項目削除や丸めはない。③は元の関数を通し、基準の例外は対象 ID とログの SHA-256 も照合する。

次のコマンドは比較時の手順を示す。再検収では末尾の保存結果を照合する検査を使い、再現計算を繰り返さない。

```powershell
$py = 'E:/horserace_yosou/paddock-venv/Scripts/python.exe'
$assets = 'E:/horserace_yosou/paddock-studio/outputs'
# 基準の手順。実行時の保存先とは異なる新規の出力先を例示。
$base = '../baseline/source'
& $py -I -B -X utf8 tests/replay_k0.py --source $base --assets $assets --race 2026092706040911 --race 2026112208050611 --out ../turf-review
& $py -I -B -X utf8 tests/replay_k0.py --source $base --assets $assets --race 2026120607040211 --reuse ../baseline --out ../dirt-review
# 変更版の実行時は --out ../candidate を指定。
& $py -I -B -X utf8 tests/replay_k0.py --source . --assets $assets --out ../candidate --compare ..
```

## 検収と未確認事項

- **実測**　Codex が再現し、Opus が別に 17 ファイルと例外を照合した。K0 の CI 用 5 件は標準ライブラリだけで、制作機用 2 件は指定 Python で確認した。依存不足によるスキップはない。Opus の検収記録でも workflow 65 件、agent 56 件、制作機用 2 件、contracts・dataset・entries・contention は終了値 0。サンドボックス内での PC 起動試験 1 件の失敗は、PowerShell が起動用スクリプトを拒否したため。設定を変えずに Opus の結果と区別した。
- **確認していないこと**　ダートで展開別予想まで通した全バイト比較、2027 年の実データでの予想、発走前の外部取得、更新後の DB・保存履歴、K8・K9 の修正結果、固定版を切り替えた制作機での動作。正式予想作成、公開、マージは行っていない。
- **提出後**　Git は Opus が代行。報告と索引を含む版の空の作業ツリーでの検査、main 宛て Draft PR、product-ci・tests・freshness・review-binding の結果は未確認。

## 検収用の検査一覧

制作機の入力ルートは `E:/horserace_yosou/paddock-studio`。DB の識別子は 2026 年の平地結合の収録末日と行数。保存履歴の検査は更新前の DB を対象とする。**全バイト照合では保存済みの両版と例外ログを読むだけで、レースを再計算しない。** 基準の SHA-256 を入力に固定し、変更版はその基準とバイト列を直接比較する。

```paddock-checks
{"id":"k0-contracts","env":"ci","argv":["python","-B","scripts/check_contracts.py"]}
{"id":"k0-boundary","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_workflow_year_rollover.py"]}
{"id":"k0-synthetic","env":"machine","argv":["python","-I","-B","-X","utf8","tests/test_year_rollover_machine.py"],"inputs":[]}
{"id":"k0-saved-history-20270102","env":"machine","argv":["python","-B","-X","utf8","-c","import os, sys\nfrom pathlib import Path\nos.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1')\nimport pandas as pd, pymysql\nsys.path.insert(0,'scripts')\nfrom build_forecasts import settings\np=Path('E:/horserace_yosou/paddock-studio/outputs/v4')\nt=pd.read_pickle(p/'transitions.pkl')\ns=set(t.RACE_CODE)\nassert s==set(pd.read_pickle(p/'races.pkl').index)\nprint('transitions',len(t),len(s),t.date.max())\nwith pymysql.connect(**settings.pymysql_kwargs) as c, c.cursor() as q:\n    q.execute(\"\"\"SELECT r.RACE_CODE,COUNT(*),MAX(CASE WHEN u.KAKUTEI_CHAKUJUN BETWEEN '01' AND '18' THEN 1 ELSE 0 END) FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE) WHERE r.KAISAI_NEN='2026' AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29' GROUP BY r.RACE_CODE\"\"\")\n    rows=q.fetchall()\ndone={k for k,n,f in rows if f}\nprint('DB',sum(n for k,n,f in rows),len(rows),len(done),max(done)[:8])\nfrom collections import Counter\nprint('absent by day',sorted(Counter(k[:8] for k in done-s if k[:8]>='20261128').items()))\nprint('earlier',len([k for k in done-s if k[:8]<'20261128']))\nprint('stale', len([k for k in done-s if k[:8]>='20261128']))\nassert (len(t),len(s),t.date.max(),sum(n for k,n,f in rows),len(rows),len(done),max(done)[:8],len(done-s),min(done-s)[:8]) == (1365146,23025,'20261129',47083,3394,3296,'20261220',253,'20261128'), 'K0 snapshot changed'"],"inputs":[{"path":"outputs/v4/races.pkl","sha256":"cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc"},{"path":"outputs/v4/transitions.pkl","sha256":"bc8a160f7fb4715370c37ae1d57eebbe9e9126c2d3c99d6cfa56a342abaa0bc5"},{"db":"mykeiba","last_date":"2026-12-27","rows":47083}]}
{"id":"k0-saved-bytes","env":"machine","argv":["python","-I","-B","-X","utf8","-c","from pathlib import Path\nimport json, sys\nroot = Path(sys.argv[1])\ntarget = root / 'candidate'\nmanifest = json.loads((target / 'inputs.json').read_bytes())\nassets = lambda m: {k:v for k,v in m.items() if not k.startswith('scripts/')}\ncount = 0\nfor code, folder in [('2026092706040911','baseline'),('2026112208050611','mile-base'),('2026120607040211','dirt-base')]:\n    base = root / folder\n    assert assets(json.loads((base / 'inputs.json').read_bytes())) == assets(manifest)\n    files = ['forecasts.json', 'pace_v20.json', 'v4/forecasts.json', 'v4/pace_forecasts.json', f'v4/what-if/{code}.json']\n    if folder != 'dirt-base':\n        files.append(f'v4/regime-trials/{code}.json')\n    for rel in files:\n        assert (base / code / rel).read_bytes() == (target / code / rel).read_bytes(), (code,rel)\n        count += 1\nmsg = 'unsupported clock draws: 75/1000'\nlines = (root / 'baseline-rest.log').read_text(encoding='utf-16').splitlines()\nassert [s for s in lines if s.startswith('RuntimeError:')] == ['RuntimeError: ' + msg]\nassert (target / '2026120607040211/exception.txt').read_text(encoding='utf-8') == msg\nassert count == 17\nprint('K0', count, 'files identical, K9', msg)","E:/horserace_yosou/work/year-rollover"],"inputs":[{"path":"outputs/v3/v20_sel_seed42.pkl","sha256":"b4a1fbe954ad4f0e2218b94713f5871acd30d9cfe3510a4e7c087bceccc7559a"},{"path":"outputs/v4/b2_models.pkl","sha256":"e526478875e810e8d90e5c0ce6316922fef3dde92707a95d1c9b37203b423cb0"},{"path":"outputs/v4/c/ability.pkl","sha256":"e602aec85bfd9e260b0245a90452b9b75dd7113225f042676711923222bd8331"},{"path":"outputs/v4/c/calib_s42.json","sha256":"7234592ce41364c14a19989adc2f87ec379a8ecd758b5b3a91396550099ac4b0"},{"path":"outputs/v4/c/policy_pub_S0_s42.pt","sha256":"7651908194860842e96117a8d4226641c3f8823271f4844afd503939f81b7c61"},{"path":"outputs/v4/c/policy_pub_S1_s42.pt","sha256":"1a9383b5bff61681ae0515d82c1580598fe5207e0be94e83d629bcdee9f0626a"},{"path":"outputs/v4/c/policy_pub_S2_s42.pt","sha256":"96dfb7b5d14591f6d405b6a0032eecff6aa6c2c4dbacd0524cc86cc569f96e68"},{"path":"outputs/v4/c/policy_pub_S3_s42.pt","sha256":"34be0b48fa43865b14d6702e69673d9248c05162e6ac4f016dd6badc06166acf"},{"path":"outputs/v4/figure_b2.pkl","sha256":"1bd9aa1a2997dfeabd2567290e4faa3c9df5bd1a0b6032ab84b127b4ea3525af"},{"path":"outputs/v4/races.pkl","sha256":"cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc"},{"path":"outputs/v4/schema.json","sha256":"0692bccd7f399f5483f23cf0bfb91113eedf7355fd71e718368245e4433fb54c"},{"path":"outputs/v4/transitions.pkl","sha256":"bc8a160f7fb4715370c37ae1d57eebbe9e9126c2d3c99d6cfa56a342abaa0bc5"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/inputs.json","sha256":"4ab1cda4d5ce803618099ac3fd4338a94db2aeb36814df9d121af96ca88a0791"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/inputs.json","sha256":"4ab1cda4d5ce803618099ac3fd4338a94db2aeb36814df9d121af96ca88a0791"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/inputs.json","sha256":"4ab1cda4d5ce803618099ac3fd4338a94db2aeb36814df9d121af96ca88a0791"},{"path":"E:/horserace_yosou/work/year-rollover/baseline-rest.log","sha256":"8e4cbb2e7e0796da59e6555b45020e36a8d339e547edbc0a8a58cbc53aab88b9"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/forecasts.json","sha256":"c1a78bf420a7da66be912850df02ba999e77fa3d6cc55aaf37f6c354983d0cd4"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/pace_v20.json","sha256":"096a3fa816859bd008637f95d97f27423bb9718c568991e453f2d4178458183e"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/v4/forecasts.json","sha256":"b21af45d2fb7c081862cf9ed510134f2bf41fb7f79199dd5ebacb527c957b665"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/v4/pace_forecasts.json","sha256":"7714d9dc0a5961d6ae749a19e14e3e09391587324b2db6cc46fe0776fde9f9a7"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/v4/regime-trials/2026092706040911.json","sha256":"0059aea6a221a5d67210d8568ee67f528b321422e9b385abdf9eebc1eb19c047"},{"path":"E:/horserace_yosou/work/year-rollover/baseline/2026092706040911/v4/what-if/2026092706040911.json","sha256":"d017fb6fcb98892c8d52de1e887a9572dc5038bdc2071a3f6fd3068da33e7a5d"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/forecasts.json","sha256":"58473556dd4a76934d0e2fc728c514688c3011f1ed8d9f4b3b85f951690aa917"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/pace_v20.json","sha256":"ff4cbc525a637f9f9645105f03d8c8a41cb6e72b0d5bd8f665af1a9ddae2e1d7"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/v4/forecasts.json","sha256":"93b0b9ff0f3b72de34ef31d77223a24b5e586deeac5e469b5c0e98e42eccdb3f"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/v4/pace_forecasts.json","sha256":"dd1f9b82c19fac7fc26bc03e4e086ba8f6be99f6793e9710ddb1992d6258654c"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/v4/regime-trials/2026112208050611.json","sha256":"0c7ccae3e8fac98c93c26974fffcce854ddbe5a580a3c007c8ee60595d5b4f38"},{"path":"E:/horserace_yosou/work/year-rollover/mile-base/2026112208050611/v4/what-if/2026112208050611.json","sha256":"f184e18fdc543c1ad71000970449e10ff6b8af5f68d54c9663ca6785ed067c64"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/2026120607040211/forecasts.json","sha256":"1cbc0c1abc2c3a7f19edca2c4565b192b6711e527e56c6a9e062eaff2a501490"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/2026120607040211/pace_v20.json","sha256":"10d18195d0d2d32cae06a69cfb90994165257a830cf2275fba5bf5d43634936c"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/2026120607040211/v4/forecasts.json","sha256":"a3678893350599fbfdcb46acc9a0dc03b6eff7cd8ff6dbd6caef4ca494c98027"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/2026120607040211/v4/pace_forecasts.json","sha256":"cbb76325566ba27e39ddac1196c733418bb35da0df1b4488df9605b0816ac0ac"},{"path":"E:/horserace_yosou/work/year-rollover/dirt-base/2026120607040211/v4/what-if/2026120607040211.json","sha256":"9c172f3273294f9b85b8d13dbe52e39c11541edaa4404707e8c5354935f39afb"},{"path":"E:/horserace_yosou/work/year-rollover/candidate/inputs.json","sha256":"033d3633593cfd155b40116ca06d675de7e488fa8400692b20c1c0e91c5308fd"}]}
```

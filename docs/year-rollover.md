# K0　年上限の調査と保存履歴の不足（2027-01-02 中断）

**1 月の予想の前に DB の更新が必要。さらに、DB で確定着順のある 253 戦の ID が正式予想に使う保存遷移表にない。** 委任票の「保存済み資産の更新が必要」に該当するため、基準予想の作成前に停止した。モデル、データ、コード、制作機の固定版はいずれも変更していない。

基準は `65ea148ab376e6238ff1b33ddc19b484b023012b`。[事前登録](year-rollover-prereg.md) は `56da62f33d710728aba7ca0f3fc1b7a30b781e55`（`codex/year-rollover`）。Opus が登録書だけの commit・push と認証を確認し、再開を指示した。設計枝 `d0c05af` 第 5 節 K0 に対応する。以下の行番号は登録版。

## 停止の根拠

制作機の `E:/horserace_yosou/paddock-studio/outputs` を読み取り、JV-DB と競走 ID を照合した。2026 年の JRA 平地（場 01〜10、トラック 10〜29）で、着順 01〜18 が 1 頭以上ある競走を数えた。判定単位は競走で、全馬の成績の完全性は別途確認が必要。

| 比較したもの | 実測 |
|---|---|
| JV-DB の競走詳細／馬毎レース情報 | 4,692 行／60,249 行。収録末日はともに 2026-12-27 |
| 2 表の平地結合 | 47,083 行、3,394 戦。うち確定着順あり 3,296 戦、最終 2026-12-20 |
| 保存競走表と保存遷移表 | 2026 年はともに 3,043 戦、最終 2026-11-29。全期間の競走 ID 集合も両表で一致 |
| DB の確定着順ありから保存表の ID を除いた差 | 11/28 に 23 戦、11/29 に 9 戦、11/30 に 11 戦、12/5・6・12・13・19・20 に各 35 戦。計 253 戦。11/28 より前は 0 戦 |
| DB の 12/26・27 | 各 23 戦の行があるが、確定着順ありは各 0 戦。上の 253 戦に含めない。2027 年の行もまだない |

**DB の遅れと保存表の遅れは別々に扱う。** 前者については、Opus が DB 更新を別作業とし、K0 を進めてよいと判断済み。後者は DB だけを更新しても解消しない。

1. [出馬表処理](../scripts/v4/c_card.py) 296 行が公開用の `Sim` を作る。[共通処理](../scripts/v4/c_common.py) 91〜108 行は `transitions.pkl` を読み込む。[シミュレーター](../scripts/v4/simulator.py) 441・453 行はその表から馬・区分別の累積値 `self.pgm` を作る。
2. 同 341〜362・538 行は、出馬表が渡された場合も、対象日より前の S1〜S3 の区間始点の秒差を走ごとに平均し、馬・区分ごとの過去平均を引く。保存表にない走は集計できない。620〜621 行で現在の秒差からこの平均を引いた `effort_proxy` が方策に渡る。公開用 seed 42 の S1・S2・S3 はいずれもこの列の係数が非ゼロ。通常予想（829 行）と[展開別予想](../scripts/v4/regime_card.py) 79 行が同じ処理を使う。
3. `c_card.history_rows`（141〜155 行）は DB から対象馬の過去走を読み直すが、そこで作るのは最初の観測点などの履歴。これで `self.pgm` を更新する処理はない。`resultsThrough` が DB の最終結果日でも、区間別の過去平均がその日までそろっている保証はない。

253 戦は抽出前の差分。各走の観測条件を通過する区間の件数や、特定の予想値が何秒変わるかは未測定。

## 更新が必要な範囲と再開条件

- 制作側で 12/26・27 の確定成績を取り込み、次の対象日 D より前の直近開催までの収録を確認する。対象走の出馬表も必要。新年最初の開催に対しては少なくとも 12/27 までを照合する。
- `outputs/v4/transitions.pkl` の履歴は **11/28 から**再照合する。DB 確定済みの 12/20 までの差と、DB 更新後の 12/26・27 以降の確定分を対象にする。11/29 は 14 戦が既存のため、単純な末尾追加では不足と重複が生じ得る。競走・馬番・区間のキーで既存分と照合する。
- 現行の[遷移表作成処理](../scripts/v4/transitions.py) 508〜533 行は `runs.pkl`、`races.pkl`、`pace_expect.pkl`、`figure.pkl` を使い、走表とペース・能力の元データ末日がそろうことを要求する。更新時には年齢群の参照範囲と、`figure_b2.pkl`・`c/ability.pkl` の競走 ID と馬番の対応も確認する。学習・較正の締切や係数を動かす根拠はない。ここでは作成コマンドを実行していない。
- 遷移表を更新する案と、出馬表経路で当該履歴だけを DB から毎回作る案では、参照する履歴や過去の再現値が変わり得る。年の上限だけを変える登録範囲を超えるため、Opus 経由でオーナー判断を待つ。旧資産と入力を保全し、両版で使う同一資産を確定する。条件が変わる場合は再登録し、再開の合図を受けて棚卸しから再検査する。

## 停止までに確認した正式経路

| 箇所 | 2027 年への影響と扱い |
|---|---|
| `fetch_entries.py`、`check_entries.py`、制作側 `tasks/official_forecast.py`、`publish_race.py` | 当日と開催 ID、出馬表日付を照合。両事前予想へ D、v4 へ排他的上限 D+1 を渡す。年末でも対象年は D の年 |
| `build_forecasts.py:117`、`pace_model.py:117` | 馬の記名競走履歴の検索が 2026 年止まり。両 CLI の `--today` 省略時に実行日を使う箇所も要確認 |
| `rating_index.py:32`、`v4/data.py:63`、`v4/c_card.py:107`（いずれも scripts 配下） | 全平地のレーティング、対象走を含む走表、年齢群が 2026 年止まり |
| `pace_model.py:232` | 騎手等の履歴取得にも同じ上限。票で名指しされた関数だが、現行の `--race` はこの関数を呼ばない。直接の利用者は実験スクリプト。v4 は騎手コードと保存方策を使う。新しい特徴量は加えない |
| 当日の馬場・道悪適性 | `c_card.py:69–95,197` は対象以外の同日結果を除き、結果のある最大日を記録。`track_load.py:137–143,186` は 20200101 から記録日までを使い、対象日以降なら拒否。当日の先行競走は別の観測 |
| 展開別予想・公開 JSON | `regime_card.py` の 20250101 は時計基準用。`c_common.WINDOWS['pub']['end']` の 20261231 は検証窓で、出馬表の publish を制限しない。公開 JSON 検査までの網羅確認は中断 |
| 対象外 | 学習・較正の 20250601・20250901・20260101 等。実験・診断用の `context_index.py`、`count_years.py`、`diagnose_db2.py`、`diagnose_db3.py`、`experiment_f0_context.py`、`experiment_jockey_class_margin.py`、`v4/check_columns.py`、外部気象取得の `external/jma_weather.py` は変更しない |

**直前開催の確定成績を確認する処理は正式経路に見当たらない。** `publish_race.py:14–15` は反映の遅れを説明する。最大日が D より前か確認する処理、当日の先行結果を確認する処理はあるが、開催日程と最大日・全件数を照合して欠落を止める仕組みは確認できなかった。再開指示どおり今回は追加しない。

### 保存資産の内訳

| 制作機 outputs 配下 | 全期間の行数 | 2026 年の行数 | 最終日と用途 |
|---|---:|---:|---|
| v4/races.pkl、v4/pace_expect.pkl | 各 23,025 | 各 3,043 | 20261129。競走条件・尺度、遷移表のペース |
| v4/runs.pkl、v4/figure_b2.pkl、v4/c/ability.pkl | 各 319,481 | 各 42,136 | 20261129。走・能力。走表で着順のある競走は 23,025 戦、未確定の出馬表だけの競走は 0 戦 |
| v4/transitions.pkl | 1,365,146 | 180,279 | 20261129。上記の履歴と締切前のコース型等。作成条件の today は 20261205 |
| v4/c/overseas_first.pkl | 267 | 34 | 20261213。各馬の初海外出走。出馬表実行ごとに書き出すため比較時は隔離する |
| v3/v20_sel_seed42.pkl | 3,049 | 0 | 20250831。235 戦、P2 係数の選定用 |

公開用 B2・ペースの尺度は 20250601 より前。方策 S0〜S3 は 20260101 より前、実測の末日 20251228。較正は 2025 年 6〜8 月の 300 戦。これらの固定期間を新しい履歴の不足と区別する。

## 再照合と未実施事項

Python は `E:/horserace_yosou/paddock-venv/Scripts/python.exe`。制作機で下記の入力ルートを `E:/horserace_yosou/paddock-studio` として指定する。DB の識別日は結合の収録末日、確定着順の末日は別に検査する。この一覧は中断時の差を再現するためのもの。更新後は件数が変わるため、旧入力と照合する。

```paddock-checks
{"id":"k0-saved-history-20270102","env":"machine","argv":["python","-B","-X","utf8","-c","import os, sys\nfrom pathlib import Path\nos.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1')\nimport pandas as pd, pymysql\nsys.path.insert(0,'scripts')\nfrom build_forecasts import settings\np=Path('E:/horserace_yosou/paddock-studio/outputs/v4')\nt=pd.read_pickle(p/'transitions.pkl')\ns=set(t.RACE_CODE)\nassert s==set(pd.read_pickle(p/'races.pkl').index)\nprint('transitions',len(t),len(s),t.date.max())\nwith pymysql.connect(**settings.pymysql_kwargs) as c, c.cursor() as q:\n    q.execute(\"\"\"SELECT r.RACE_CODE,COUNT(*),MAX(CASE WHEN u.KAKUTEI_CHAKUJUN BETWEEN '01' AND '18' THEN 1 ELSE 0 END) FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE) WHERE r.KAISAI_NEN='2026' AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29' GROUP BY r.RACE_CODE\"\"\")\n    rows=q.fetchall()\ndone={k for k,n,f in rows if f}\nprint('DB',sum(n for k,n,f in rows),len(rows),len(done),max(done)[:8])\nfrom collections import Counter\nprint('absent by day',sorted(Counter(k[:8] for k in done-s if k[:8]>='20261128').items()))\nprint('earlier',len([k for k in done-s if k[:8]<'20261128']))\nprint('stale', len([k for k in done-s if k[:8]>='20261128']))\nassert (len(t),len(s),t.date.max(),sum(n for k,n,f in rows),len(rows),len(done),max(done)[:8],len(done-s),min(done-s)[:8]) == (1365146,23025,'20261129',47083,3394,3296,'20261220',253,'20261128'), 'K0 snapshot changed'"],"inputs":[{"path":"outputs/v4/races.pkl","sha256":"cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc"},{"path":"outputs/v4/transitions.pkl","sha256":"bc8a160f7fb4715370c37ae1d57eebbe9e9126c2d3c99d6cfa56a342abaa0bc5"},{"db":"mykeiba","last_date":"2026-12-27","rows":47083}]}
```

- **実行**　Opus が登録版の commit・push、GⅠ マスター照合（相違・未知・欠落は各 0 件）と DB 集計を代行。再開後は Codex からも SELECT で接続でき、保存表と競走 ID を比較した。登録対象 2 戦の保存予想・確定出馬表の存在、DB の日付・場・距離・トラックと各 16 頭の馬番・登録番号を確認した。
- **未実施**　資産の停止条件により、2 戦の基準保存・変更後再現・全バイト比較、年上限の修正、合成試験、CI、Draft PR は未実施。DB には接続できたため接続不可時の代行スクリプトの対象ではない。Git 操作・正式検収は Opus 担当。
- **固定版**　制作側は COMMIT `3e1413025213fc5c4c2e33b0e0a88be0c45d8623`、SOURCES `cc91cde3996e081ea8f5214522c405a51f331a9297c0ec7681e75202a83f91cf` のまま。修正版が存在しないため切替先は未確定。登録書の SHA は切替先に使わない。
- **手作業による補完**　なし。保存履歴を DB の値で補ったり、予想や入力を手で変更したりしていない。

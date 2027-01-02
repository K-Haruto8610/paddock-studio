# K8　保存済みの過去走の表の更新（2027-01-02）

**改訂条件で表は合格。** 2026-12-27 までの平地を収録し、旧表から **299 戦、4,240 出走、18,847 区間** 増えた。旧条件で既存値をすべて再現し、説明できない差は 0 行。発走前の列が変わった既存行は 11/29 の 6 戦 8 頭で、11/28 より前は 0 行。年齢群だけの訂正で予想値が変わった馬は 5 戦 83 頭中 0 頭。競走追加で通常版の数値が変わったのは朝日杯 FS、ホープフル S、有馬記念。予想 1〜3 位は 5 戦とも同じだった。

根拠は 2027-01-02 の委任票、設計 5 節 K8、[K0 の不足記録](year-rollover.md#jv-db-と保存資産の記録k8)。作業枝は `codex/table-refresh`、起点は `7a6992f2f14469f83067f721b6680a9a7033928b`。当日用の固定版 `3e1413025213fc5c4c2e33b0e0a88be0c45d8623` は未変更。係数や採否基準を選び直す実験は行っていない。

作業場所は `E:/horserace_yosou/work/table-refresh`。旧表は `E:/horserace_yosou/paddock-studio/outputs`、新表は作業場所の `new/outputs`。委任票末尾の改訂に基づき、初回の停止を検収した後に再開した。表の検査を終えた 16:35 JST に委任票に全 9 ファイルの SHA-256 を記載してから予想比較に進んだ。K10 の参照先はこの新表。当日用への切り替え、正式予想、公開、マージは行っていない。独立検収と Git 操作の担当は Claude Opus 5.6。

## 旧い値の再現と差の内訳

旧キャッシュの最終日は 11/15。旧競走表のうち 83 戦がキャッシュに無く、42 戦が 2 歳戦だった。旧条件ではキャッシュにない競走を当時の既定値（年齢群 2、古馬）として再現した。現行の [欠落検査](../scripts/v4/figure_index.py#L68) はそのまま残した。

| 比較条件 | 競走 | 年齢群 | 保存先（作業場所から） |
|---|---:|---|---|
| 旧条件の再計算 | 23,025 | 旧キャッシュ、83 戦が欠落 | `audit/legacy/` |
| 年齢群だけ訂正 | 23,025 | 正しい年齢群 | `age/outputs/v4/` |
| 競走だけ追加 | 23,324 | 旧キャッシュのまま、83＋299 戦が欠落 | `audit/added/` |
| 新表 | 23,324 | 正しい年齢群 | `new/outputs/v4/` |

B1 は 319,481 行 × 82 列、B2 は同 70 列、能力表は同 11 列を旧条件で再計算し、**保存値との差は各 0 セル**。遷移表も旧競走の区間に絞って履歴を再計算し、1,365,146 行 × 67 列が一致した。競走 ID・馬番・区間番号を該当する表ごとに照合し、数値の丸めや許容差を用いず、欠損位置も比較した。旧値で差を埋めた箇所はない。

| 既存行で新表と値が違う原因 | B1 | B2 | 能力表 |
|---|---:|---:|---:|
| 平滑化列だけ | 34,917 | — | — |
| 平滑化以外の差は年齢群だけ（11/21・22・23） | 992 | 992 | 992 |
| 年齢群と同日の競走追加の両方（11/29） | 191 | 191 | 191 |
| 同日の追加だけ、または説明不能 | 0 | 0 | 0 |
| 変更行数 | **36,100** | **1,183** | **1,183** |
| 変更セル数 | 349,887 | 22,593 | 1,218 |

- **年齢群と日の時計**。公開系で年齢群だけ直すと、クラス別基準タイムが 40 戦で変わった。[日の時計](../scripts/v4/figure_index.py#L162) は同日・同場・同じ芝ダートの自分以外の競走から求めるため、補正値は 83 戦で変化した。競走追加の影響は 11/29 の追加 9 戦と同じグループの既存 14 戦。旧年齢群と正しい年齢群の両方でこの 14 戦を確認した。11/28 の追加走から翌日の既存出走への同馬の持ち越しはない。
- 旧新それぞれの基準タイム、他競走の偏差、補正秒を組み直し、公開系・P1・P2 の 4 条件の全走で `F` を照合した。発走前の差は同じ馬の過去の `F` が変わる場合に限定し、当該走の `F` の差だけでは認めなかった。B2 の `F` は各条件の B1 と同値。能力表の `rho` は 1,183 行で変わるが、その走が終わった後の値である。
- **平滑化**。[後の走から前へ計算する列](../scripts/v4/figure_index.py#L279) だけの 34,917 行のうち、旧条件から各要因を単独で動かすと、競走追加だけで変わるのが 25,666 行、年齢群だけが 5,192 行、どちらでも変わるのが 4,059 行。4 条件で 9 列ずつ、各馬の観測回数から分散と係数を再計算して後ろ向きにたどり直し、全件一致した。平滑化値は発走前の入力に使わない。
- **遷移表**。既存 29 区間の `figure_pre` だけが変化した。全区間で B1 の公開系 p を保存型の float32 にした値に一致し、年齢群だけ直した版と新表の既存区間は全列一致した。

作業場所の `audit/{figure,figure_b2,ability}-effects.jsonl` に既存の全変更行を収録。各 `changes` の値の順序は上の 4 条件と同じ。`audit/clock-evidence.jsonl` に公開系の補正前後、`audit/clocks.json` に全系統の件数がある。初回停止時の新旧値 `figure-diff-rows.jsonl` と `diff-figure.jsonl` も保全した。

## 発走前の列が変わった全 8 頭

すべて 11/29。表中は公開系 p の旧値 → 新値。前走欄は競走 ID と馬番。年齢群だけの訂正で下記の新値となり、競走だけを追加した場合は全行が旧値のままだった。`figure_sd` と観測数の差は 0 行。

| 競走 ID・馬番 | 血統登録番号 | 前走 | B1 figure_pre | B2・能力表 figure_pre | 能力表 fig_pre_ctx | 区間数 |
| --- | --- | --- | --- | --- | --- | --- |
| 2026112905050803・2 | 2024102094 | 2026112303030606・10 | -0.40456410970654677 → -0.41179967600818124 | -0.3959726993098249 → -0.40289899536801577 | -0.3950640013928894 → -0.4019902974510802 | 3 |
| 2026112905050803・10 | 2024102832 | 2026112305050604・6 | -0.5704263337059213 → -0.5750937517272684 | -0.5485361053442501 → -0.5531090207566888 | -0.5389713873793112 → -0.5435443027917498 | 3 |
| 2026112905050803・12 | 2024100472 | 2026112103030503・13 | -0.18949270602764062 → -0.20013096255994256 | -0.200399228966903 → -0.20875498410778515 | -0.18867050598996318 → -0.19702626113084534 | 3 |
| 2026112905050804・3 | 2024105183 | 2026112303030606・3 | -0.14371746946749686 → -0.14926266594555526 | -0.15345599236787494 → -0.15902470985547898 | -0.17873083415562557 → -0.18429955164322964 | 3 |
| 2026112905050807・1 | 2022105993 | 2026112305050607・9 | -0.21610450720444313 → -0.22044253177237805 | -0.28800693720590176 → -0.2922407168793013 | -0.22196904039051785 → -0.2262028200639174 | 3 |
| 2026112908050802・7 | 2024103729 | 2026112305050601・1 | -0.4895428270387738 → -0.4941935878035551 | -0.4891062229369384 → -0.49355819595602557 | -0.4724874011971912 → -0.47693937421627836 | 4 |
| 2026112908050804・4 | 2023101577 | 2026112208050606・8 | -0.11342532286040069 → -0.11264193878843942 | -0.19270029674034234 → -0.19189863326688225 | -0.10094416673989712 → -0.10018252768773481 | 4 |
| 2026112908050807・1 | 2021106180 | 2026112108050507・14 | -0.13596117341209796 → -0.13658384054189643 | -0.20994133403647988 → -0.21046581493607536 | -0.13866672928015872 → -0.1391912101797542 | 6 |

B2 の公開系 p の `b_pre_*` は速い流れ 6 頭、距離延長 4 頭、重・不良 3 頭、休み明け 3 頭で変化し、能力表の `b_fast` は前者の 6 頭で変化した。`audit/{figure,figure_b2,ability}-pre.jsonl` に全系統・変種の発走前の全変更列、`audit/transition-pre.jsonl` に全 29 区間のキーと値を記録した。`cause` は出走全体の分類で、発走後に限って同日の競走追加の影響もある。

## 追加範囲と作り方

JV-DB の `race_shosai` と `umagoto_race_joho` を競走 ID で結合し、2020 年以降、場 01〜10、トラック 10〜29、2026-12-28 未満を対象にした。K0 と同じく、着順 01〜18 が 1 頭以上ある競走を確定済みと数えた。結合は 324,778 行、23,401 戦。確定済みは 23,324 戦で、最終日は 12/27 の 23 戦。2027 年 1/4・5 はそれぞれ 23 戦、確定済み 0 戦で、新表に含まない。

| 保存表 | 旧行数 | 新行数 | 旧行で値が違う行数 |
|---|---:|---:|---:|
| v4/races.pkl | 23,025 | 23,324 | 0 |
| v4/runs.pkl | 319,481 | 323,721 | 0 |
| f0-context/runs.pkl（年齢群の元、未確定を含む） | 319,342 | 324,778 | 0 |
| v4/pace_expect.pkl | 23,025 | 23,324 | 0 |
| v4/figure.pkl | 319,481 | 323,721 | **36,100** |
| v4/figure_b2.pkl | 319,481 | 323,721 | 1,183 |
| v4/c/ability.pkl | 319,481 | 323,721 | 1,183 |
| v4/transitions.pkl | 1,365,146 | 1,383,993 | 29 |

作成した v4 の 7 表は、追加 ID が DB 確定済みと旧表との差集合に一致。不足 0、余分 0、表のキー重複 0。11/28 に 23 戦、11/29 に 9 戦、11/30 に 11 戦、12/5・6・12・13・19・20 に各 35 戦、12/26・27 に各 23 戦を追加した。[K0](year-rollover.md)の 253 戦に 46 戦を加えた **299 戦**。昇順 ID 一覧 `added-ids.txt` の SHA-256 は `9c7392e8f7b33ed2b424a7876a0f5951d8a4c5e77a4961787cec8bf586e33360`。

追加競走の DB 結合は 4,242 行。うち `2026122006050606`（血統登録番号 `2024103922`）と `2026122706050806`（同 `2024102219`）は馬番 00・着順 00 が各 1 行。[従来の馬番 1〜18 の条件](../scripts/v4/data.py#L88)により追加は **4,240 行**。年齢群用キャッシュは確定成績表とは対象が異なり、新旧とも未確定の 77 戦を含む。新キャッシュは旧キャッシュに 382 戦（83＋299）を追加し、新競走表で年齢群が欠ける競走は 0 戦。

- [data.py](../scripts/v4/data.py) の抽出、拡張、レーティングの手順に `today=20261228` を指定。馬体重補完は 2025-06-01 未満の年齢・性別 30 区分と全体中央値 472 kg が旧スキーマに一致してから適用した。初回は pandas が文字列を Arrow 方式で保存したため、各文字列と索引が変わらないことを照合してデータ列と行索引を旧表と同じ Python 方式にそろえた。列名自体を格納する索引には内部方式の違いが残る。列名の順序・値と各データ列の型・値を個別に照合した。データ値の手補完なし。
- [context_index.load_runs](../scripts/context_index.py#L47) は排他的な上限日を必須とし、直前の日から検索年を決める。異なる締切のキャッシュを拒否する。従来の保存版を読む呼出元 4 ファイルは `cached_runs()` に変更し、日付を推測した再取得は行わない。初回の旧キャッシュ照合で作業ツリー側の空の保存先を参照したため、制作機側の旧ファイルを明示して比較した。
- ペースは公開系のコース標準 105 区分と補完用 29 区分が保存済みの値に一致。推定器本体の保存がないため [fit_at](../scripts/v4/pace_expect.py#L140) で 2025-06-01 より前の 16,418 戦だけを学習し、締切以降の旧 4,992 戦の `pe_public` と `pace_public` が全件一致した後で追加分に適用した。既存の期間内推定値を保持し、期間外の新行は P1・P2 の対象外。
- 公開系・P1・P2 の B1 は旧表の parameters と pace_coefficients、B2 は b2_models.pkl のパラメーターと尺度を使った。b2_kept_buckets.json の採用 4 項（速い流れ、距離延長、重・不良、休み明け）がモデルと一致した。モデルの推定・項の選び直しはしていない。
- 遷移表は旧 schema.json にある 4 角分の記号の秒を使用した。標識ごとの中央値・四分位範囲などは 2025-06-01 より前に限定し、旧新で全区分が一致した。開始状態の抽出検査は 300 戦 1,021 区間で違反 0。
- [check_tables.py](../scripts/v4/check_tables.py) は対象日を必須とし、DB の確定済みと 7 表の ID を比較する。同じ件数でも別の競走があれば終了コード 1。2027-01-04 を指定すると旧表はいずれも 11/29 が最終日（14 戦）、各 299 戦不足で終了コード 1。新表は 12/27 が最終日（23 戦）、全表で不足・余分 0、終了コード 0。[合成試験 5 件](../tests/test_workflow_tables.py) は既存 CI の test_workflow*.py で収集される。ローカルでは 5 件と、これを含む workflow 70 件、契約検査を実行した。

## 前日までで作り直す検査

12 月の全開催日について、当日以降の成績を履歴から外し、当日の対象行は結果を空にして、同じ競走 ID・馬番・区間番号で突き合わせた。出走前レーティングの値は前日までで作り、保存表の対象者を選ぶ正常走フラグだけを合わせた。前走馬体重・補完区分、公開ペース、B1・B2 各 36 列、能力表の発走前成分、遷移表の履歴等 23 列、走行時の過去の区間別平均秒差を照合した。`effort_proxy` は定義に含む当該区間の始点の秒差を残し、引き算に使う履歴を前日で切った。

| 対象日 | 過去走の最終日 | 競走 | 出走 | 区間 | 履歴の不一致 | 空欄式との丸め差 |
| --- | --- | --- | --- | --- | --- | --- |
| 20261205 | 20261130 | 35 | 456 | 2119 | 0 | 42 |
| 20261206 | 20261205 | 35 | 457 | 2084 | 0 | 86 |
| 20261212 | 20261206 | 35 | 472 | 2163 | 0 | 67 |
| 20261213 | 20261212 | 35 | 483 | 2226 | 0 | 44 |
| 20261219 | 20261213 | 35 | 517 | 2386 | 0 | 52 |
| 20261220 | 20261219 | 35 | 540 | 2482 | 0 | 32 |
| 20261226 | 20261220 | 23 | 353 | 1539 | 0 | 22 |
| 20261227 | 20261226 | 23 | 334 | 1447 | 0 | 27 |
| 計 | — | 256 | 3,612 | 16,446 | 0 | 372 |

**保存時の計算順では差が 0 行。** `fig_pre_ctx` の保存値は速い流れの項を一度加え、最後に引く。当日を空にしてこの加減算を省いた値と直接比べると、3,612 行のうち 372 行で丸め差があり、最大絶対差は 1.1102230246251565 × 10⁻¹⁶。前日までの状態から速い流れの有無の両方をあらかじめ計算し、実際の保存区分も別に再計算した。保存順の値は全行一致し、空欄との差はすべて速い流れの行で発生した。許容差で除外した行はない。日別の記録は `audit/cut-*.json`、空欄と保存値の全組は `audit/context-representation-*.jsonl`。

## 12 月の GⅠ で該当した馬

保存出馬表と DB で血統登録番号・馬番・騎手を照合した。11/21〜29 に 2 歳戦を走ったのは次の 14 頭。旧表にその走があった 9 頭は年齢群訂正で `F_public` が変化し、残り 5 頭の該当走は今回追加された。チャンピオンズ C と有馬記念は 0 頭。阪神 JF は範囲の確認だけを行い、予想比較には含めていない。

| GⅠ | 馬番・馬名 | 11 月の競走 ID・馬番 | 旧表での扱い |
| --- | --- | --- | --- |
| 阪神 JF | 2 ラプチュラス | 2026112205050509・8 | 年齢群の訂正対象 |
| 阪神 JF | 10 タプティ | 2026112908050809・2 | 未収録 |
| 阪神 JF | 11 サルーミアモール | 2026112205050503・10 | 年齢群の訂正対象 |
| 朝日杯 FS | 7 ティフォシ | 2026112305050611・6 | 年齢群の訂正対象 |
| 朝日杯 FS | 9 カレンハウ | 2026112108050509・7 | 年齢群の訂正対象 |
| 朝日杯 FS | 16 レッドレヴェリー | 2026112905050809・9 | 未収録 |
| ホープフル S | 1 ノヴァヴェローチェ | 2026112808050711・8 | 未収録 |
| ホープフル S | 2 オンユアマークス | 2026112305050611・12 | 年齢群の訂正対象 |
| ホープフル S | 4 ショウナンガレオン | 2026112305050611・10 | 年齢群の訂正対象 |
| ホープフル S | 6 サトノセブンス | 2026112208050605・11 | 年齢群の訂正対象 |
| ホープフル S | 8 ポルトブルー | 2026112808050711・7 | 未収録 |
| ホープフル S | 12 ショウナンバトレニ | 2026112808050711・3 | 未収録 |
| ホープフル S | 16 アラータス | 2026112205050502・13 | 年齢群の訂正対象 |
| ホープフル S | 17 イドム | 2026112103030507・7 | 年齢群の訂正対象 |

これは履歴上の該当範囲。固定版の `c_card.ability_rows` は年齢群を毎回 DB から読み、当日の能力を計算し直す。`Sim.simulate` も出馬表の能力・観測数を使う。保存版の能力表から取る発揮度の分布と能力の上下限は 2026-01-01 未満で固定され、3 条件で同値だった。保存表に誤りがあった 9 頭すべての当日予想が誤っていたとは言えない。元データは `audit/exposure.json` と `audit/cards.json`。

## 予想への影響

固定版の `scripts` と `app` 参照ファイル計 179 件の K0 方式の SHA-256 は `cc91cde3996e081ea8f5214522c405a51f331a9297c0ec7681e75202a83f91cf`。`work/year-rollover/baseline/source` のコピーを `impact/source` に置き、保存済みの v2.0・B2 モデル、方策、較正等を照合した。対象の入力は以下のとおり。競走ごとに同一の出馬表、v2.0 の予想と P2、結果を消した当日行、前日までの履歴を使い、読み込む表だけを切り替えた。

- スプリンターズ S・チャンピオンズ C・朝日杯 FS は `tree/data/entries`、ホープフル S は `work/Hopeful-20261226/studio/data/entries` の保存版。有馬記念は `work/Arima-day-20261227/official/ordinary/entries.json` を用いた。`work/Arima-20261224` 版とも全頭の枠・馬番・血統登録番号等が一致し、騎手名の表記差 5 件を記録した。
- 固定版の `build_forecasts.py` と `pace_model.py` に `--race` と対象日を指定。`c_card.fields` は翌日を排他的上限とし、当日の他競走を除外、対象の結果を空にした。馬場は保存出馬表の値を使い、記録のないものは固定版の「未発表」。追加の当日馬場データ・外部取得・人の展開指定は使わず、当時の公開物の完全再現や実着順との比較は行っていない。
- `Sim('pub', 42)`、`K=1000`、各戦の乱数は `[42, 0]`。通常版は `simulate`、`race_json`、`clip_race`、`whatif_index.make_index`、展開別は `regime_card.regimes` を変更せず呼んだ。勝率は各試行の最速タイムとの差が 10⁻⁹ 秒以内の割合。平均着順と 4 角平均順位は試行ごとの順位を平均した。予想 1〜3 位は `finish.rank`、すなわち各試行の先頭とのゴール秒差の中央値順（同値は馬番順）。
- 走行に使う `effort_proxy` は、区間の始点の秒差から、その馬の過去走の同じ区間区分の平均を引く。`lookup_past_mean` が読むのは対象日より前の遷移だけ。下表の「履歴差」はこの平均値の変わった馬番。相手の走りも変わるため、予想値に差が出る馬はこの馬番に限られない。

**年齢群だけの訂正で予想値が変わった馬は 5 戦 83 頭中 0 頭。競走追加で通常版の数値が変わったのは朝日杯 FS、ホープフル S、有馬記念。予想 1〜3 位は 5 戦とも同じだった。**

| 競走 | 頭数 | 成績の最終日 | 馬場 | 履歴差の馬番 | 上位・旧 | 上位・年齢群訂正 | 上位・新 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| スプリンターズ S | 16 | 20260926 | 未発表 | なし | 9 → 13 → 6 | 9 → 13 → 6 | 9 → 13 → 6 |
| チャンピオンズ C | 16 | 20261205 | 未発表 | なし | 10 → 13 → 4 | 10 → 13 → 4 | 10 → 13 → 4 |
| 朝日杯 FS | 18 | 20261219 | 未発表 | 5・15・16 | 14 → 8 → 9 | 14 → 8 → 9 | 14 → 8 → 9 |
| ホープフル S | 17 | 20261220 | 重 | 1・5・6・7・8・12 | 10 → 4 → 9 | 10 → 4 → 9 | 10 → 4 → 9 |
| 有馬記念 | 16 | 20261226 | 稍重 | 1・2・6・7・8・10・12・16 | 1 → 10 → 2 | 1 → 10 → 2 | 1 → 10 → 2 |

各指標は旧表から新表へ変わった頭数と最大絶対差。勝率差はパーセントポイント、平均着順と 4 角の差は順位。最後の列は展開別の全試行の比較。

| 競走 | 勝率 | 平均着順 | 4 角平均順位 | 予想順位の変化頭数 | 展開別 |
| --- | --- | --- | --- | --- | --- |
| スプリンターズ S | 0 頭 / 0.0 | 0 頭 / 0.000 | 0 頭 / 0.000 | 0 | 同一 |
| チャンピオンズ C | 0 頭 / 0.0 | 0 頭 / 0.000 | 0 頭 / 0.000 | 0 | 対象外 |
| 朝日杯 FS | 10 頭 / 0.2 | 17 頭 / 0.126 | 18 頭 / 0.286 | 0 | 変化 |
| ホープフル S | 13 頭 / 0.4 | 17 頭 / 0.227 | 17 頭 / 2.029 | 2 | 変化 |
| 有馬記念 | 8 頭 / 0.4 | 16 頭 / 0.110 | 16 頭 / 0.504 | 0 | 作成不可 |

スプリンターズ S は通常版の未丸めの走行配列のハッシュ、出力、順位全試行、集計、展開別予想とその全試行が 3 条件で同一。順位全試行は K0 保存版ともバイト単位で一致した。チャンピオンズ C は指定どおり通常版だけで、全試行が一致した。

最も大きく位置が変わったのはホープフル S の 6 番サトノセブンス。4 角平均は 12.487 位から 10.458 位、平均着順は 11.861 着から 11.634 着になった。同レースの 1 番ノヴァヴェローチェと 11 番スタースポットが予想 8・9 位を入れ替えた。これが 5 戦で唯一の予想順位の変化だった。

有馬記念の展開別は、芝 2,500 m の時計区分の基準が必要な 100 戦に対して 50 戦だったため、3 条件とも作成できなかった。通常版の比較には現在の DB で確認できた 12/26 までの成績を共通で使った。12/27 当時の保存版は 12/20 までだったので、当時の配信値との差を表の更新に帰すことはできない。

## 全馬の通常版の比較

各欄は **旧表と年齢群だけ直した表の共通値 → 新表（差）**。旧表から年齢群訂正までの差は全馬 0 で、括弧内が年齢群訂正から新表への差、かつ旧表から新表への差。プラスの順位差は後ろへの移動。勝率の括弧内はパーセントポイント。

### スプリンターズ S　2026092706040911

予想上位（旧・年齢群訂正）　9 スターアニス、13 パンジャタワー、6 ワールズエンド。新表は同順。

| 馬番・馬名 | 勝率（%） | 平均着順 | 4 角平均順位 | 予想順位 |
| --- | --- | --- | --- | --- |
| 1 レッドモンレーヴ | 1.1 → 1.1（0.0） | 11.396 → 11.396（0.000） | 15.057 → 15.057（0.000） | 16 → 16 |
| 2 アイサンサン | 2.5 → 2.5（0.0） | 8.746 → 8.746（0.000） | 9.129 → 9.129（0.000） | 8 → 8 |
| 3 ママコチャ | 3.3 → 3.3（0.0） | 8.626 → 8.626（0.000） | 10.373 → 10.373（0.000） | 7 → 7 |
| 4 ジューンブレア | 1.0 → 1.0（0.0） | 11.617 → 11.617（0.000） | 4.634 → 4.634（0.000） | 14 → 14 |
| 5 サウンドモリアーナ | 2.3 → 2.3（0.0） | 9.012 → 9.012（0.000） | 6.515 → 6.515（0.000） | 10 → 10 |
| 6 ワールズエンド | 11.0 → 11.0（0.0） | 6.096 → 6.096（0.000） | 5.792 → 5.792（0.000） | 3 → 3 |
| 7 ペアポルックス | 0.6 → 0.6（0.0） | 11.497 → 11.497（0.000） | 11.695 → 11.695（0.000） | 15 → 15 |
| 8 エーティーマクフィ | 4.1 → 4.1（0.0） | 8.031 → 8.031（0.000） | 11.639 → 11.639（0.000） | 6 → 6 |
| 9 スターアニス | 42.1 → 42.1（0.0） | 3.063 → 3.063（0.000） | 10.023 → 10.023（0.000） | 1 → 1 |
| 10 レイピア | 7.2 → 7.2（0.0） | 6.645 → 6.645（0.000） | 9.623 → 9.623（0.000） | 4 → 4 |
| 11 ルガル | 1.4 → 1.4（0.0） | 10.130 → 10.130（0.000） | 9.892 → 9.892（0.000） | 13 → 13 |
| 12 ブラックチャリス | 2.5 → 2.5（0.0） | 9.411 → 9.411（0.000） | 7.428 → 7.428（0.000） | 11 → 11 |
| 13 パンジャタワー | 8.7 → 8.7（0.0） | 5.824 → 5.824（0.000） | 9.178 → 9.178（0.000） | 2 → 2 |
| 14 ウインカーネリアン | 1.6 → 1.6（0.0） | 9.835 → 9.835（0.000） | 5.811 → 5.811（0.000） | 12 → 12 |
| 15 フリッカージャブ | 7.6 → 7.6（0.0） | 6.903 → 6.903（0.000） | 4.430 → 4.430（0.000） | 5 → 5 |
| 16 ピューロマジック | 3.0 → 3.0（0.0） | 9.168 → 9.168（0.000） | 4.781 → 4.781（0.000） | 9 → 9 |

### チャンピオンズ C　2026120607040211

予想上位（旧・年齢群訂正）　10 ロードクロンヌ、13 ダブルハートボンド、4 パイロマンサー。新表は同順。

| 馬番・馬名 | 勝率（%） | 平均着順 | 4 角平均順位 | 予想順位 |
| --- | --- | --- | --- | --- |
| 1 ヴァルツァーシャル | 5.7 → 5.7（0.0） | 7.944 → 7.944（0.000） | 10.405 → 10.405（0.000） | 9 → 9 |
| 2 ドンインザムード | 4.8 → 4.8（0.0） | 7.944 → 7.944（0.000） | 6.361 → 6.361（0.000） | 7 → 7 |
| 3 テンカジョウ | 0.2 → 0.2（0.0） | 12.618 → 12.618（0.000） | 12.529 → 12.529（0.000） | 16 → 16 |
| 4 パイロマンサー | 9.3 → 9.3（0.0） | 6.897 → 6.897（0.000） | 4.831 → 4.831（0.000） | 3 → 3 |
| 5 シルバーレシオ | 8.4 → 8.4（0.0） | 6.728 → 6.728（0.000） | 8.344 → 8.344（0.000） | 4 → 4 |
| 6 カズタンジャー | 0.4 → 0.4（0.0） | 12.448 → 12.448（0.000） | 12.094 → 12.094（0.000） | 15 → 15 |
| 7 ラムジェット | 1.3 → 1.3（0.0） | 9.907 → 9.907（0.000） | 12.036 → 12.036（0.000） | 13 → 13 |
| 8 ペリエール | 3.9 → 3.9（0.0） | 8.424 → 8.424（0.000） | 8.163 → 8.163（0.000） | 11 → 11 |
| 9 バトルクライ | 0.2 → 0.2（0.0） | 12.442 → 12.442（0.000） | 13.543 → 13.543（0.000） | 14 → 14 |
| 10 ロードクロンヌ | 26.3 → 26.3（0.0） | 4.326 → 4.326（0.000） | 5.000 → 5.000（0.000） | 1 → 1 |
| 11 ミッキーファイト | 4.3 → 4.3（0.0） | 8.145 → 8.145（0.000） | 7.320 → 7.320（0.000） | 10 → 10 |
| 12 ウィルソンテソーロ | 9.0 → 9.0（0.0） | 6.758 → 6.758（0.000） | 9.166 → 9.166（0.000） | 5 → 5 |
| 13 ダブルハートボンド | 12.9 → 12.9（0.0） | 5.803 → 5.803（0.000） | 4.108 → 4.108（0.000） | 2 → 2 |
| 14 ハピ | 1.4 → 1.4（0.0） | 9.987 → 9.987（0.000） | 12.314 → 12.314（0.000） | 12 → 12 |
| 15 ルヴァレドクール | 3.9 → 3.9（0.0） | 8.277 → 8.277（0.000） | 5.783 → 5.783（0.000） | 8 → 8 |
| 16 ムルソー | 8.0 → 8.0（0.0） | 7.352 → 7.352（0.000） | 4.003 → 4.003（0.000） | 6 → 6 |

### 朝日杯 FS　2026122009050611

予想上位（旧・年齢群訂正）　14 ボーデコール、8 イッペイ、9 カレンハウ。新表は同順。

| 馬番・馬名 | 勝率（%） | 平均着順 | 4 角平均順位 | 予想順位 |
| --- | --- | --- | --- | --- |
| 1 ニシノフランケン | 4.6 → 4.6（0.0） | 8.547 → 8.545（-0.002） | 16.390 → 16.405（+0.015） | 8 → 8 |
| 2 ブルージェイ | 5.0 → 4.9（-0.1） | 8.087 → 8.082（-0.005） | 6.000 → 6.011（+0.011） | 6 → 6 |
| 3 レゾルーティオ | 5.5 → 5.6（+0.1） | 7.723 → 7.738（+0.015） | 7.488 → 7.494（+0.006） | 5 → 5 |
| 4 サトノハクマイ | 2.7 → 2.6（-0.1） | 10.712 → 10.718（+0.006） | 8.897 → 8.914（+0.017） | 14 → 14 |
| 5 ブレイクソロ | 2.4 → 2.3（-0.1） | 9.701 → 9.823（+0.122） | 9.972 → 10.031（+0.059） | 12 → 12 |
| 6 ロンドンガーズ | 1.0 → 0.9（-0.1） | 11.890 → 11.885（-0.005） | 5.676 → 5.680（+0.004） | 16 → 16 |
| 7 ティフォシ | 1.0 → 1.0（0.0） | 11.623 → 11.658（+0.035） | 8.395 → 8.400（+0.005） | 15 → 15 |
| 8 イッペイ | 17.1 → 17.3（+0.2） | 5.125 → 5.119（-0.006） | 8.763 → 8.782（+0.019） | 2 → 2 |
| 9 カレンハウ | 7.8 → 8.0（+0.2） | 7.000 → 7.000（0.000） | 7.914 → 7.922（+0.008） | 3 → 3 |
| 10 トウシンマジック | 3.0 → 2.9（-0.1） | 9.073 → 9.031（-0.042） | 12.945 → 12.974（+0.029） | 9 → 9 |
| 11 ブラッドバローズ | 1.4 → 1.4（0.0） | 10.956 → 10.959（+0.003） | 3.822 → 3.824（+0.002） | 13 → 13 |
| 12 ラスゲアード | 6.5 → 6.4（-0.1） | 7.646 → 7.657（+0.011） | 7.637 → 7.652（+0.015） | 4 → 4 |
| 13 シェフザーデ | 4.5 → 4.5（0.0） | 8.559 → 8.554（-0.005） | 7.535 → 7.542（+0.007） | 7 → 7 |
| 14 ボーデコール | 31.7 → 31.8（+0.1） | 3.888 → 3.879（-0.009） | 10.088 → 10.105（+0.017） | 1 → 1 |
| 15 ホウキフジ | 0.1 → 0.1（0.0） | 15.298 → 15.172（-0.126） | 14.587 → 14.301（-0.286） | 17 → 17 |
| 16 レッドレヴェリー | 0.0 → 0.0（0.0） | 16.270 → 16.286（+0.016） | 13.718 → 13.762（+0.044） | 18 → 18 |
| 17 レッチュベルク | 2.8 → 2.8（0.0） | 9.346 → 9.347（+0.001） | 9.463 → 9.476（+0.013） | 10 → 10 |
| 18 ディープリメンバー | 2.9 → 2.9（0.0） | 9.556 → 9.547（-0.009） | 11.710 → 11.725（+0.015） | 11 → 11 |

### ホープフル S　2026122606050711

予想上位（旧・年齢群訂正）　10 キャピタルストーン、4 ショウナンガレオン、9 オンザボー。新表は同順。

| 馬番・馬名 | 勝率（%） | 平均着順 | 4 角平均順位 | 予想順位 |
| --- | --- | --- | --- | --- |
| 1 ノヴァヴェローチェ | 4.9 → 4.8（-0.1） | 7.638 → 7.816（+0.178） | 7.031 → 7.691（+0.660） | 8 → 9 |
| 2 オンユアマークス | 8.5 → 8.7（+0.2） | 6.926 → 6.875（-0.051） | 10.444 → 10.505（+0.061） | 5 → 5 |
| 3 デアグランツ | 8.1 → 8.4（+0.3） | 6.168 → 6.134（-0.034） | 10.594 → 10.678（+0.084） | 4 → 4 |
| 4 ショウナンガレオン | 20.5 → 20.3（-0.2） | 4.778 → 4.769（-0.009） | 6.452 → 6.470（+0.018） | 2 → 2 |
| 5 トロカアニマダ | 0.8 → 1.2（+0.4） | 11.293 → 11.313（+0.020） | 14.812 → 14.895（+0.083） | 13 → 13 |
| 6 サトノセブンス | 1.2 → 1.4（+0.2） | 11.861 → 11.634（-0.227） | 12.487 → 10.458（-2.029） | 14 → 14 |
| 7 ベルウッドディープ | 2.2 → 2.1（-0.1） | 9.755 → 9.787（+0.032） | 8.184 → 8.299（+0.115） | 10 → 10 |
| 8 ポルトブルー | 0.8 → 0.8（0.0） | 10.878 → 10.910（+0.032） | 4.785 → 4.958（+0.173） | 12 → 12 |
| 9 オンザボー | 13.2 → 12.9（-0.3） | 5.989 → 6.001（+0.012） | 6.598 → 6.624（+0.026） | 3 → 3 |
| 10 キャピタルストーン | 21.0 → 20.6（-0.4） | 4.451 → 4.464（+0.013） | 5.835 → 5.834（-0.001） | 1 → 1 |
| 11 スタースポット | 5.1 → 5.3（+0.2） | 7.426 → 7.419（-0.007） | 7.796 → 7.845（+0.049） | 9 → 8 |
| 12 ショウナンバトレニ | 1.4 → 1.5（+0.1） | 10.200 → 10.322（+0.122） | 7.804 → 8.295（+0.491） | 11 → 11 |
| 13 アゴルディーノ | 4.8 → 4.6（-0.2） | 7.558 → 7.536（-0.022） | 11.689 → 11.782（+0.093） | 7 → 7 |
| 14 ダノンカンタービレ | 0.0 → 0.0（0.0） | 14.635 → 14.644（+0.009） | 7.484 → 7.523（+0.039） | 17 → 17 |
| 15 ソブリオ | 7.3 → 7.3（0.0） | 7.098 → 7.043（-0.055） | 9.202 → 9.236（+0.034） | 6 → 6 |
| 16 アラータス | 0.1 → 0.1（0.0） | 13.181 → 13.189（+0.008） | 10.865 → 10.905（+0.040） | 16 → 16 |
| 17 イドム | 0.1 → 0.0（-0.1） | 13.165 → 13.144（-0.021） | 10.938 → 11.002（+0.064） | 15 → 15 |

### 有馬記念　2026122706050811

予想上位（旧・年齢群訂正）　1 クロワデュノール、10 マスカレードボール、2 ダノンデサイル。新表は同順。

| 馬番・馬名 | 勝率（%） | 平均着順 | 4 角平均順位 | 予想順位 |
| --- | --- | --- | --- | --- |
| 1 クロワデュノール | 22.8 → 22.8（0.0） | 4.389 → 4.391（+0.002） | 4.089 → 4.084（-0.005） | 1 → 1 |
| 2 ダノンデサイル | 14.5 → 14.3（-0.2） | 4.936 → 4.937（+0.001） | 7.589 → 7.632（+0.043） | 3 → 3 |
| 3 エコロディノス | 0.3 → 0.3（0.0） | 12.127 → 12.118（-0.009） | 5.269 → 5.239（-0.030） | 13 → 13 |
| 4 アドマイヤテラ | 2.0 → 2.0（0.0） | 9.400 → 9.405（+0.005） | 8.443 → 8.369（-0.074） | 9 → 9 |
| 5 ファミリータイム | 0.7 → 0.7（0.0） | 10.106 → 10.084（-0.022） | 8.535 → 8.476（-0.059） | 11 → 11 |
| 6 ヴェルテンベルク | 0.4 → 0.5（+0.1） | 11.885 → 11.881（-0.004） | 14.195 → 14.180（-0.015） | 14 → 14 |
| 7 コスモキュランダ | 0.2 → 0.2（0.0） | 10.829 → 10.797（-0.032） | 5.253 → 5.197（-0.056） | 12 → 12 |
| 8 メイショウタバル | 2.6 → 2.7（+0.1） | 8.647 → 8.649（+0.002） | 3.248 → 3.267（+0.019） | 8 → 8 |
| 9 スティンガーグラス | 0.1 → 0.1（0.0） | 12.213 → 12.192（-0.021） | 10.843 → 10.771（-0.072） | 15 → 15 |
| 10 マスカレードボール | 21.8 → 22.2（+0.4） | 4.203 → 4.193（-0.010） | 8.777 → 8.744（-0.033） | 2 → 2 |
| 11 レガレイラ | 12.3 → 12.2（-0.1） | 4.978 → 4.991（+0.013） | 7.852 → 7.793（-0.059） | 4 → 4 |
| 12 ヘデントール | 1.4 → 1.4（0.0） | 9.584 → 9.605（+0.021） | 11.539 → 11.520（-0.019） | 10 → 10 |
| 13 ロブチェン | 8.5 → 8.2（-0.3） | 5.827 → 5.824（-0.003） | 5.433 → 5.408（-0.025） | 5 → 5 |
| 14 ジュウリョクピエロ | 4.2 → 4.4（+0.2） | 7.288 → 7.250（-0.038） | 11.827 → 11.775（-0.052） | 7 → 7 |
| 15 バステール | 8.1 → 7.9（-0.2） | 5.967 → 5.952（-0.015） | 12.071 → 12.004（-0.067） | 6 → 6 |
| 16 ゴリアット | 0.1 → 0.1（0.0） | 13.621 → 13.731（+0.110） | 11.037 → 11.541（+0.504） | 16 → 16 |

## 証跡と再検査

Windows、指定の `E:/horserace_yosou/paddock-venv/Scripts/python.exe`（3.14.3）、pandas 3.0.2、NumPy 2.4.4。BLAS・OpenMP・NumExpr は各 1、個別の推定処理は最大 4 スレッド、同時に最大 2 件。初回の workflow 試験で Windows TEMP を一時使用し、ログに出た一時ディレクトリの消滅を確認した。再開後は作業場所の `tmp` を使用。DB は読取のみ。制作機の表・モデル・公開物・入力・制作ルートの tasks は変更していない。

全 9 ファイルの一覧 `new.sha256` の SHA-256 は `f8f7d212531c1ade6fdda0c5a21ddd2f11392f62321181f2de5a20dd0374bf92`。

| 作業場所からのパス | SHA-256 |
| --- | --- |
| new/outputs/f0-context/runs.pkl | `4717467f7911e0e833aa1108602dc69bd362f3a69dca41f8d7d47e0084b7764c` |
| new/outputs/v4/c/ability.pkl | `6e27bc1b93cc5a470eecd5d5157e2d921c510d4cacc889982044ee296304c2cc` |
| new/outputs/v4/figure.pkl | `a4f76363314d41f002db111a80eefacd6438411478680add008481a022647f56` |
| new/outputs/v4/figure_b2.pkl | `867469169eafd9cd6e478520cc76dcfea1000feb4ca792cc2a2a1c6f3820518f` |
| new/outputs/v4/pace_expect.pkl | `6023d729c10051f30a8d167aff849ca31393d7eec5197567ce22143a600784d9` |
| new/outputs/v4/races.pkl | `2c348de29119ad7a56479e830eca1aadb71b7f1c979a1b38a53cce8c95ffe5f6` |
| new/outputs/v4/runs.pkl | `4f5c67617f39b5e2fcedd3560fd56f0709bade05097ca00d4ce666a4fcd3674b` |
| new/outputs/v4/schema.json | `2346ca7780175b7fd3fb5bc7886cae945c1a81c4282a4c81b2bbe8c8d680d370` |
| new/outputs/v4/transitions.pkl | `44064bcb3fa045671f881b9fe7f8b799430baf7e936af8ba5bad116828f58fef` |

`audit/evidence.sha256` は旧表、比較用の各表、差分、打ち切り検査、作成補助を、`impact/inputs.json` と `impact/evidence.sha256` は走行コード・モデル・入力と全 15 組の比較結果を固定する。`impact/<競走ID>/{old,age,new}/` に通常版、順位全試行、集計値と、作成できた展開別の全試行を収録。`audit/stage1.sha256` は初回停止時の 6 件の履歴で、切り替えには使用しない。

表作成の補助は順に `build_base.py`、`context_index.load_runs('20261228', refresh=True, cache_dir=...)`、`build_pace.py`、`build_figure.py`。再開時は `k8_cases.py` の `figure`、`figure_b2`、`ability` を各 `legacy age added full` で実行し、各段階で `audit_effects.py` を実行した。遷移は `k8_transitions.py generate controls`、打ち切りは `k8_cut.py source` と `k8_cut.py check`、判定は `k8_gate.py`。予想比較の実行手順は `k8_impact.py`、`k8_sim.py`、`k8_december.py` に残した。これらは作業場所の記録用で、合格版に上書き実行しない。

提出後に Opus が `python scripts/rerun_checks.py worktree --sha <提出SHA> --report docs/table-refresh.md --inputs-root E:/horserace_yosou/paddock-studio` で再検査する。下記は保存した全条件の表・各変更値と区分、日別記録、入力と出力のハッシュ、全馬の順位・勝率集計を照合し、DB と新旧表で不足判定をやり直す。日別計算や 1,000 試行自体の再生成は行わない。DB 識別子の件数は上記平地の結合行数。

```paddock-checks
{"id":"k8-workflow-tables","env":"ci","argv":["python","-B","-m","unittest","tests.test_workflow_tables"]}
{"id":"k8-contracts","env":"ci","argv":["python","-B","scripts/check_contracts.py"]}
{"id":"k8-old-tables-stale","env":"machine","argv":["python","-I","-B","-X","utf8","-c","import os,sys,subprocess\nos.environ.update(OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',OMP_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')\np=subprocess.run([sys.executable,'-I','-B','-X','utf8','scripts/v4/check_tables.py','--today','2027-01-04','--tables','E:/horserace_yosou/paddock-studio/outputs/v4'],stdout=subprocess.PIPE,encoding='utf8')\nprint(p.stdout)\nassert p.returncode==1 and '20261227（23 戦）、計 23324 戦' in p.stdout and p.stdout.count('不足 299、余分 0')==7"],"inputs":[{"db":"mykeiba","last_date":"2026-12-27","rows":324778},{"path":"outputs/v4/races.pkl","sha256":"cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc"},{"path":"outputs/v4/runs.pkl","sha256":"d0be3e0387f04c87cc0320e08d5d11596374d8a40d372699c46c040e50692ea6"},{"path":"outputs/v4/pace_expect.pkl","sha256":"4db4e2ec2c87626b2b1a5d7fd6761786d5eefb8068ca29f3124a7cb746b9af96"},{"path":"outputs/v4/figure.pkl","sha256":"a2dea30f2d741f036bd26cff44995288b28765970be5de5ed032b7b299b4c374"},{"path":"outputs/v4/figure_b2.pkl","sha256":"1bd9aa1a2997dfeabd2567290e4faa3c9df5bd1a0b6032ab84b127b4ea3525af"},{"path":"outputs/v4/c/ability.pkl","sha256":"e602aec85bfd9e260b0245a90452b9b75dd7113225f042676711923222bd8331"},{"path":"outputs/v4/transitions.pkl","sha256":"bc8a160f7fb4715370c37ae1d57eebbe9e9126c2d3c99d6cfa56a342abaa0bc5"}]}
{"id":"k8-fresh","env":"machine","argv":["python","-I","-B","-X","utf8","-c","import os,sys,subprocess\nos.environ.update(OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',OMP_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')\np=subprocess.run([sys.executable,'-I','-B','-X','utf8','scripts/v4/check_tables.py','--today','2027-01-04','--tables','E:/horserace_yosou/work/table-refresh/new/outputs/v4'],stdout=subprocess.PIPE,encoding='utf8')\nprint(p.stdout)\nassert p.returncode==0 and '20261227（23 戦）、計 23324 戦' in p.stdout and p.stdout.count('不足 0、余分 0')==7"],"inputs":[{"db":"mykeiba","last_date":"2026-12-27","rows":324778},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/f0-context/runs.pkl","sha256":"4717467f7911e0e833aa1108602dc69bd362f3a69dca41f8d7d47e0084b7764c"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/c/ability.pkl","sha256":"6e27bc1b93cc5a470eecd5d5157e2d921c510d4cacc889982044ee296304c2cc"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/figure.pkl","sha256":"a4f76363314d41f002db111a80eefacd6438411478680add008481a022647f56"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/figure_b2.pkl","sha256":"867469169eafd9cd6e478520cc76dcfea1000feb4ca792cc2a2a1c6f3820518f"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/pace_expect.pkl","sha256":"6023d729c10051f30a8d167aff849ca31393d7eec5197567ce22143a600784d9"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/races.pkl","sha256":"2c348de29119ad7a56479e830eca1aadb71b7f1c979a1b38a53cce8c95ffe5f6"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/runs.pkl","sha256":"4f5c67617f39b5e2fcedd3560fd56f0709bade05097ca00d4ce666a4fcd3674b"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/schema.json","sha256":"2346ca7780175b7fd3fb5bc7886cae945c1a81c4282a4c81b2bbe8c8d680d370"},{"path":"E:/horserace_yosou/work/table-refresh/new/outputs/v4/transitions.pkl","sha256":"44064bcb3fa045671f881b9fe7f8b799430baf7e936af8ba5bad116828f58fef"}]}
{"id":"k8-all-rows","env":"machine","argv":["python","-I","-B","-X","utf8","-c","from pathlib import Path\nimport hashlib,json,os,gc\nos.environ.update(OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',OMP_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')\nimport numpy as np,pandas as pd\nr=Path('E:/horserace_yosou/work/table-refresh')\na=r/'audit'\ndef j(p):return json.loads(p.read_bytes())\ndef sha(p):\n    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()\ndef verify(name):\n    for row in (r/name).read_text(encoding='utf8').splitlines():\n        h,p=row.split('  ',1)\n        assert sha(r/p)==h,p\nverify('new.sha256')\nverify('audit/evidence.sha256')\nold=r.parents[1]/'paddock-studio/outputs/v4'\nnew=r/'new/outputs/v4'\nage=r/'age/outputs/v4'\nextra=set((r/'added-ids.txt').read_text().splitlines())\nassert len(extra)==299 and len(list((r/'new').rglob('*.*')))==9\ndef get(base,name):return pd.read_pickle(base/(name+'.pkl'))\ndef compare(name,n,cells,added):\n    x,y=[get(p,name) for p in (old,new)]\n    if name=='../f0-context/runs':\n        k=['RACE_CODE','UMABAN']\n        x,y=x.set_index(k),y.set_index(k)\n        assert x.index.is_unique and y.index.is_unique and x.index.isin(y.index).all()\n        z=y.reindex(x.index)\n    else:\n        codes=y.RACE_CODE if 'RACE_CODE' in y else y.index\n        mask=codes.isin(extra)\n        assert set(codes[mask])==extra\n        z=y.loc[~mask]\n        if 'RACE_CODE' in y:z=z.reset_index(drop=True)\n    assert len(y)-len(x)==added and y.date.max()=='20261227'\n    assert x.columns.equals(z.columns) and x.dtypes.equals(z.dtypes) and x.index.equals(z.index)\n    if 'lead' in x:\n        for i,k in zip(x.pop('lead'),z.pop('lead')):\n            assert i is k or (i.dtype==k.dtype and np.array_equal(i,k,equal_nan=True))\n    changed={}\n    for c in x:\n        if x[c].equals(z[c]):continue\n        assert n>0,c\n        u,v=x[c],z[c]\n        for i in np.flatnonzero(~(u.eq(v).fillna(False)|(u.isna() & v.isna())).to_numpy(dtype=bool)):\n            changed.setdefault(int(i),{})[c]=[u.iat[i],v.iat[i]]\n    assert (len(changed),sum(map(len,changed.values())))==(n,cells)\n    print(name,len(x),len(y),n,cells,flush=True)\n    if not n:return\n    if name=='transitions':\n        t=get(age,name)\n        assert all(t[c].equals(z[c]) for c in z)\n        assert all(set(v)=={'figure_pre'} for v in changed.values())\n        got={(x.RACE_CODE.iat[i],int(x.UMABAN.iat[i]),int(x.seg_no.iat[i])):v['figure_pre'] for i,v in changed.items()}\n        assert got=={(b['RACE_CODE'],b['UMABAN'],b['seg_no']):b['figure_pre'] for b in map(json.loads,(a/'transition-pre.jsonl').open())}\n        return {(c,u) for c,u,s in got}\n    legacy=get(a/'legacy',name)\n    assert x.columns.equals(legacy.columns) and x.index.equals(legacy.index) and all(x[c].equals(legacy[c]) for c in x)\n    del legacy\n    m=get(age,name)\n    t=get(a/'added',name)\n    t=t[~t.RACE_CODE.isin(extra)].reset_index(drop=True)\n    cols=['RACE_CODE','UMABAN']\n    assert m[cols].equals(x[cols]) and t[cols].equals(x[cols])\n    path=name.split('/')[-1]\n    summary=j(a/(path+'-summary.json'))\n    assert not summary['unexplained'] and not summary['pre_before_1128']\n    assert summary['causes']==dict(age=992,**{'age+same_day':191},**({'smoothing_only':34917} if name=='figure' else {}))\n    pre=set()\n    ix={(x.RACE_CODE.iat[i],x.UMABAN.iat[i]):i for i in changed}\n    from collections import Counter\n    causes=Counter()\n    arrays={c:(m[c].to_numpy(),t[c].to_numpy()) for c in m}\n    for entry in map(json.loads,(a/(path+'-effects.jsonl')).open()):\n        k=(entry['race'],entry['number'])\n        i=ix.pop(k)\n        assert x.horse.iat[i]==entry['horse'] if 'horse' in x else True\n        b=changed.pop(i)\n        assert b.keys()==entry['changes'].keys()\n        aa=ad=False\n        for c,(u,v,w,f) in entry['changes'].items():\n            assert [u,f]==b[c] and v==arrays[c][0][i] and w==arrays[c][1][i]\n            if not c.startswith('nofeat_smoothed_'):\n                aa|=u!=v or w!=f\n                ad|=u!=w or v!=f\n            if c.startswith(('figure_pre','figure_sd','b_pre_','n_obs_before','nofeat_filtprev')) or c in ('b_fast','fig_pre_ctx'):\n                assert u==w and v==f and k[0][:8]=='20261129'\n                pre.add(k)\n        assert (not ad or k[0][:8]=='20261129') and (not aa or '20261121'<=k[0][:8]<='20261129')\n        label='age+same_day' if aa and ad else 'age' if aa else 'same_day' if ad else 'smoothing_only'\n        assert label==entry['cause']\n        causes[label]+=1\n    assert not changed and not ix and causes==summary['causes']\n    return pre\nkeys=[]\nfor args in [('races',0,0,299),('runs',0,0,4240),('../f0-context/runs',0,0,5436),('pace_expect',0,0,299),('figure',36100,349887,4240),('figure_b2',1183,22593,4240),('c/ability',1183,1218,4240),('transitions',29,29,18847)]:\n    k=compare(*args)\n    if k:keys.append(k)\n    gc.collect()\nassert len(keys)==4 and len(keys[0])==8 and all(z==keys[0] for z in keys)\ncut=[j(p) for p in sorted(a.glob('cut-*.json'))]\nassert len(cut)==8 and all(v['history_end']<v['day'] and v['history_mismatch']==0 for v in cut)\nassert [sum(v[q] for v in cut) for q in ('races','runs','segments','blank_context_roundoff')]==[256,3612,16446,372]\nassert j(a/'smoothing.json')['single_change']=={'addition':25666,'both':4059,'age':5192}\nassert j(a/'clocks.json')['public']['age->full']['correction_changed']==14\nprint('K8 exact comparisons complete')\n"],"inputs":[{"path":"E:/horserace_yosou/work/table-refresh/new.sha256","sha256":"f8f7d212531c1ade6fdda0c5a21ddd2f11392f62321181f2de5a20dd0374bf92"},{"path":"E:/horserace_yosou/work/table-refresh/audit/evidence.sha256","sha256":"5d2c82b4e34f6eb5a17007d5cbe9284fc52a8b2494ee453de5f5714bf737ad1b"}]}
{"id":"k8-five-races","env":"machine","argv":["python","-I","-B","-X","utf8","-c","from pathlib import Path\nimport hashlib,json,sys\nroot=Path('E:/horserace_yosou/work/table-refresh')\nfolder=root/'impact'\ndef read(p):return json.loads(p.read_bytes())\ndef sha(p):\n    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()\ncards=read(root/'audit/cards.json')\nsprint,cc,asahi,hopeful,arima=codes=['2026092706040911','2026120607040211','2026122009050611','2026122606050711','2026122706050811']\ndef one(code):\n    base=folder/code\n    snap=cards[code]\n    assert sha(Path(snap['path']))==snap['sha256']==sha(folder/'source/data/entries'/(code+'.json'))\n    runners={h['number']:h['name'] for h in read(Path(snap['path']))['horses'] if h['status']=='entered'}\n    versions=[]\n    hashes=[]\n    for tag in ('old','age','new'):\n        d=base/tag\n        m=read(d/'metrics.json')\n        w=read(d/'whatif.json')\n        r=read(d/'ordinary.json')\n        assert m['inputs']==r['v4']['inputs'] and m['inputs']['resultsThrough']<code[:8]\n        assert m['inputs']['going']==(snap['going'] or '未発表') and m['fit_end']=='20260101'\n        assert r['v4']['samples']==1000 and w['nums']==sorted(runners)\n        n=len(runners)\n        last=w['finish']\n        turn=next(t['rank'] for t in w['corners'] if t['corner']==4)\n        for arr in [last,turn]:\n            assert len(arr)==n*1000 and all(sorted(arr[i:i+n])==list(range(1,n+1)) for i in range(0,len(arr),n))\n        assert len(m['rows'])==n==snap['horses']\n        for k,z in enumerate(m['rows']):\n            num=z['number']\n            horse=r['horses'][str(num)]\n            assert w['nums'][k]==num and z['name']==runners[num]\n            assert z['finish']==sum(last[k::n]) and z['corner4']==sum(turn[k::n])\n            assert z['wins']/1000==horse['v4']['winProb'] and z['rank']==horse['finish']['rank']\n        assert m['top3']==sorted(runners,key=lambda i:r['horses'][str(i)]['finish']['rank'])[:3]\n        if not m['regime_skip']:\n            assert len(read(d/'trials.json')['trials'])==read(d/'regimes.json')['samples']==1000\n        versions.append(m)\n        hashes.append({p.name:sha(p) for p in d.glob('*.json')})\n    x,y,z=versions\n    assert all(x[k]==y[k]==z[k] for k in ['clip','rho_sha','inputs','prior','regime_skip'])\n    if code==sprint:assert len(hashes[0])==5 and hashes[0]==hashes[1]==hashes[2]\n    out={'code':code,'top3':[v['top3'] for v in versions],'through':x['inputs']['resultsThrough'],'going':x['inputs']['going'],'regime_skip':x['regime_skip'],'n':n}\n    out['age_identical']=hashes[0]==hashes[1]\n    out['all_identical']=hashes[0]==hashes[2]\n    out['regime_identical']=hashes[0].get('trials.json')==hashes[2].get('trials.json') if not x['regime_skip'] else None\n    for label,l,h in [('age',x,y),('added',y,z),('net',x,z)]:\n        changes={k:[b[k]-a[k] for a,b in zip(l['rows'],h['rows'])] for k in ['wins','finish','corner4','rank']}\n        diff={k:sum(x!=0 for x in arr) for k,arr in changes.items()}\n        maxima={k:max(map(abs,arr)) for k,arr in changes.items()}\n        gap=[w['nums'][i] for i in range(n) if any(l['past'][s][i]!=h['past'][s][i] for s in ('S1','S2','S3'))]\n        out[label]=dict(diff=diff,maxima=maxima,gap=gap)\n    print(code,out['top3'],out['age_identical'],out['net'],out['regime_skip'],flush=True)\n    return out\nif __name__=='__main__':\n    if sys.argv[1:]==['build']:\n        result=[one(c) for c in codes]\n        (folder/'summary.json').write_text(json.dumps(result,indent=1,ensure_ascii=False),encoding='utf8')\n    else:\n        for row in (folder/'evidence.sha256').read_text(encoding='utf8').splitlines():\n            h,p=row.split('  ',1)\n            assert sha(root/p)==h,p\n        for p,h in read(folder/'inputs.json').items():assert sha(folder/p)==h,p\n        assert [one(c) for c in codes]==read(folder/'summary.json')\n        exp=read(root/'audit/exposure.json')\n        assert len(exp)==14 and sum(e['saved'] for e in exp)==9 and all(e['changed'] for e in exp if e['saved'])\n        print('K8 verified',sum(cards[c]['horses'] for c in codes),'horses')\n"],"inputs":[{"path":"E:/horserace_yosou/work/table-refresh/impact/evidence.sha256","sha256":"44208a20dbff7f6df1461ef2b4eaca803f40ebec76ecf35cb4d11f0ddd451b1d"},{"path":"E:/horserace_yosou/work/table-refresh/impact/inputs.json","sha256":"430098302f6d1868550712e55aaec95d03e68b840d6d4d187b1bbe7488f0642a"}]}
```

## 未確認事項と当日用に切り替える手順案（未適用）

1. Opus が独立検収と提出版での再実行を行う。提出版 CI と `npm test` 一式は未確認。初回の workflow 試験で Git を使うテストは一時リポジトリ内で実行された。作業ツリーの Git 操作はしていない。K10 は記載のハッシュを確認して新表を参照できる。
2. 当日用への切り替えはオーナー承認後に行う。旧版を一式で復元できるように保全し、別の場所に検収済みの 9 ファイルを相対パスごと配置する。モデル・較正・方策とその他の参照資産は固定する。
3. SHA-256 を照合し、`python -I scripts/v4/check_tables.py --today <次の対象日> --tables <候補のoutputs/v4>` を行う。新たな確定成績による不足があればその時点で更新と照合をやり直す。検査と承認を終えてから参照先を一括で切り替え、不整合があれば予想作成を止めて旧版一式に戻す。

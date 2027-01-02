# K6　2027 年の検証に使う Q5e-27 の固定

**旧 Q5e は 20 本すべて保存済みとバイト単位で一致した。** その確認後、2026 年 12 月 27 日までの **15,563 戦・217,478 出走**で Q5e-27 の 20 本を学習した。12 月の確認は読み込み・抽選・確率だけ。成績と採否は未測定。

| 固定対象 | SHA-256 |
|---|---|
| 20 本の台帳 `q5e27/sha256.txt` | `9a3d5187dfd0a73c27537996c78cff4cc1f6f7755072b9b3886556f41a631f12` |
| Q5e-27 固定記録 `q5e27/fixed.json` | `21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380` |
| 併記用 Q5e 固定記録 `../corner4/q5e/fixed.json` | `13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab` |
| 再現記録 `replay/matched.json` | `c2ab77db36cedacc5e72dccc2618ba4ddd8140e5dfac8bdb525d0106628cd5fa` |

実行は 2027-01-02（日本時間）、ファイル名は委任票の指定。根拠は [K6 事前登録](2027-01-02-forward-prereg.md)（版 `6467c17d35013797d9472799270899f0c87a03e8`）と [Q5e の報告](2027-01-02-corner4-try3.md)（起点 `8b8f634ddbcb82eeda008860069f7dbd8ce9d081`）。以下の作業場所は `E:/horserace_yosou/work/forward/`。学習物と入力は作業ツリー外に置いた。作成は Codex。提出版の検収・push は Claude Opus 5.6 が担当する。

## 1　登録と入力の点検

判定対象は Q5e-27 のみ。Q5e は既存の 20 本を併記に使い、再現物とは入れ替えない。[K2 の対象と T0](2027-01-02-first-corner-prereg.md)、[着順の学習](2027-01-02-first-corner-try2-prereg.md)、[K4 の 46 列](2027-01-02-ability-prereg.md)、[K3 の段と列順](2027-01-02-corner4-prereg.md)、[正規乱数](2027-01-02-corner4-try2-prereg.md)、[5 系列の平均](2027-01-02-corner4-try3-prereg.md)を既存コード・固定記録と照合した。K6 の学習期間は 2021-07-01〜2026-12-27。K2 で評価期の間に置いた 2025 年 6〜8 月もこの期間に入る（708 戦）。2027 年の出走・結果は使っていない。

| 照合した台帳 | 件数 | SHA-256 |
|---|---:|---|
| `../table-refresh/new.sha256` | 9 | `f8f7d212531c1ade6fdda0c5a21ddd2f11392f62321181f2de5a20dd0374bf92` |
| `../corner4/q5cv/sha256.txt` | 98 | `ced90d1ded00eab0cde434cba3b7e2c2eec78bee6cab2d9f4a57e4af70556882` |
| `../corner4/q5e/sha256.txt` | 71 | `e35a73f49700a8be884963b4e3499ce19a4a4b43c471733352823ac4d8473639` |
| `../corner4/q5escore/sha256.txt` | 288 | `c15985f8ec8f055647e75300aa92b32c735df94eaeafa72c2a5a273ebb684362` |
| `../ability/cv/sha256.txt` | 107 | `d85848d6ca448e079e64a60a3cd21a6c59d404e198e347575661dd7bf512eae9` |

採点台帳のうち 287 件はそのまま一致。残る K3 報告は、台帳作成後に Opus が加えた第 14 節の検収記録をメモリ上で除くと台帳値 `9b969fbb811db83607088765ba92e2db228ba23f065e3f43c3dd5ae0dd570453` と一致した。検収節のある版もこのツリーと改行をそろえて照合した。原本の変更なし。学習物・コード・表にこの差はない。

### 対象と履歴

K8 の `../table-refresh/new/outputs/v4/` から JRA 平地（場 01〜10、トラック 10〜29）の学習期間内 18,307 戦を取り出した。1,200 m 以上で 17,594 戦、8 頭以上で 17,159 戦、さらに **元の全行**が正常で `fin, soha, t600, c4_order` に欠測がないものが 15,563 戦。取消・除外を先に落として対象に戻していない。`complete`、頭数、馬番、日付、競走・馬のキー、勝ち馬、角番号の統一と 0 始まりの置換を検査。最初の角は `c1_order` から `c3_order` までの最初の非欠測。4 角は `c4_order`。着順は `fin`、学習時の同着は従来の馬番順。

| 年 | 戦数 | 出走行 | OP 以上 | 開催日 |
|---|---:|---:|---:|---:|
| 2021（7 月から） | 1,391 | 19,380 | 107 | 54 |
| 2022 | 2,864 | 39,614 | 231 | 108 |
| 2023 | 2,847 | 39,884 | 236 | 107 |
| 2024 | 2,785 | 38,786 | 223 | 106 |
| 2025 | 2,809 | 39,690 | 231 | 109 |
| 2026 | 2,867 | 40,124 | 235 | 111 |
| 合計 | **15,563** | **217,478** | **1,263** | **595** |

実際の初日は 2021-07-03、最終日は 2026-12-27。履歴は 2020-01-05 からの表を使い、各馬の対象日より厳密に前で切った。

- K2 は `../stakes-review/flags.pkl` を K10 台帳、全キー、正常区分と照合。実出走履歴 322,565 行は異常区分 1・2・3 のみを除く。K4 は正常かつ着順のある 321,546 行。どちらも対象外の過去走を含む。
- K4 の血統はローカル DB `kyosoba_master2` の父・母父を `../ability/cv_input.py::pedigree` で SELECT した 40,509 頭。旧血統表の全馬で照合し、全桁 0 は登録どおり同じ鍵にした。体重は発走前の保存値 `bw_prior`。当日体重・増減・人気・オッズ・払戻・マイニング予測は入力に含めていない。
- 能力・B2・遷移表・ペース期待の公開系の締切は 2025-06-01 のまま。遷移表を許可列と照合し、S0 の履歴と `pace_expected` を用いた。2021-07-03、2025-01-05、2026-12-27 の 342・348・304 行で、K2・K4 の履歴をそれぞれ 2021-06-27、2024-12-28、2026-12-26 までに切って再構成した 87 列が一括計算と完全一致した。

### 2024 年末までの全列比較

`../corner4/q5cv/frame.pkl` の第 3 期学習分（最終日 2024-12-28、9,887 戦・137,664 行）と競走コード・馬番順で比較した。**発走前 87 列と教師 3 列の 12,389,760 セル、補助列を含む旧表の全 123 列の 16,932,672 セルとも差は 0**。欠測位置も同一、数値の許容差なし。K2 の行列・着順、K4 の Z も別に照合した。K8 の年齢群訂正 83 戦は 2026 年 11 月分。旧学習期間の差として列挙する行はない。

保存した `input/frame.pkl` はキーと日付、87 列、`fin, first, c4_order` の 93 列。`input/inputs.json` に列ごとの差の件数、欠測、対象数、履歴の点検、入力元と版を記録した。

| ファイル | SHA-256 |
|---|---|
| `input/inputs.json` | `71cded117be8dd2ee7f7ae53d6abbaa2a790b5580b8652de8ec2b3272727308d` |
| `input/frame.pkl` | `265c1ac845b3f2f81e2df5b3d330db425c7aa43d34889618d715ce1774b24a4f` |
| `input/pedigree.pkl` | `a34daaa12b7dac19f669371dc619735068b952c1ac8a383890e64c7f3c08c0b9` |
| `input/december.pkl` | `389be650be41db9c88cfe34e3d289d23f933a82f2e2f7a8cd2723a30e82abb68` |
| `../corner4/q5cv/frame.pkl` | `e411701c17db9113fb2d6037cfb92665180271e7d8a3b8cb5f684bd0ed86cec1` |

## 2　再現と固定の順序

1. 22:43:25〜22:44:10 に **旧入力で** 学習し、`replay/models/` へ別保存した。最初の角・直接予測は `../ability/cv/models/`、4 角・ゴールは `../corner4/q5cv/models/` の第 3 期と照合。各段 5/5、計 20/20 でファイル全体と SHA-256 が一致した。
2. 別コマンドで再現記録、20 本の実体、入力と学習コードを再照合してから、22:44:18〜22:45:27 に新入力で 20 本を学習した。各ファイルを再読込して列順、系列、木の数を検査し、再現の一致も再確認して固定した。学習中に候補や倍率を選び直していない。

Python 3.14.3、NumPy 2.4.4、pandas 3.0.2、SciPy 1.17.1、LightGBM 4.6.0。CPU、並行 2 プロセス × 各 10 スレッド。各 200 木、学習率 0.05、葉 31、最小 200 行、列・行サンプリングとも 0.8、行抽出の頻度 1、`deterministic=True, force_col_wise=True`。系列は全段 42〜46。

| 段 | 学習コード | 列順 | PL の対象 |
|---|---|---|---|
| 最初の角 | [chain_strength.fit](../../scripts/v4/chain_strength.py) | X（87 列） | 全頭 |
| 4 角 | [chain_corner4.fit](../../scripts/v4/chain_corner4.py) | X, first_in（88 列） | 全頭 |
| ゴール | chain_corner4.fit | X, first_in, c4_in（89 列） | 上位 3 着 |
| 直接予測 | chain_strength.fit | X（87 列） | 上位 3 着 |

X は K2 の G134_M0（41 列）に K4 の Z（46 列）を続ける。段別の列名全件は `q5e27/fixed.json` の `columns` に保存。`first_in, c4_in` は 0 始まりの順位を頭数で割る。学習時のみ実測、予想時は抽選した順位を使う。

### 20 本の SHA-256

`q5e27/sha256.txt` の全行。パスは `q5e27/` からの相対、ファイル名昇順、区切りは空白 2 個、改行は LF、最終改行あり。

```text
3fc3f9984add75b2b5c75a1bb00eb67155d44e42362f5764fb5aa4c37499126e  models/c4_s42.txt
85e29588d52b501f8bb8c9775474c746bcb56197c5ea2ddbd29c7c1ca7cc6236  models/c4_s43.txt
b41a1d45e7a987feec3870b0d022ed32f3438a181df6ffe5493bdea23cea8148  models/c4_s44.txt
02305c7d8a2695b6ed8de21a5fe013432aeb4de3a6a6d448bfb423fd7eea8eed  models/c4_s45.txt
dd0917d2768754f9b98fdd33ceb224c98055be90093b2e9d7f36545d68a516c5  models/c4_s46.txt
27057497ad9bcb623fa6f11ec9e9fe80fdc654481ab0951d68a4c1bcb87ef0a1  models/direct_s42.txt
7bfad58a1d36a770b4d9b8c98c0b197155586bcad263930e820c080722e70885  models/direct_s43.txt
8f5a9e02770044963a0249a735074b7b9f6e5526d7a3c99dd7aee608db8e5084  models/direct_s44.txt
78f0b51249a7ed73041bcd52006b5adc425223927cc0927a6a79cdad87ac0b28  models/direct_s45.txt
cef244f926fbc6382bf5abb2ab060e6453e22296c2b420723b8b275862bc0ac4  models/direct_s46.txt
ee4ea6c0dcb16ff1f7454ab093605f47ca1c3e8b40deddf87ed1242858952285  models/first_s42.txt
f85ba2c37b1f583b68957a4eb4fb4db5be2118776d4a94756ff3ef2c0adabaf5  models/first_s43.txt
195d0fb7049094ed47286b6bb83dfd9802f195bb46740ca08bf9ac76e38ae30c  models/first_s44.txt
cbe6fb6e3dca42057ad584721802004ebc62e9d4e094c418084b015cdf3df4ee  models/first_s45.txt
f03419bce6130e72919aea67fe5ebac01e0c86fa868b118127e6b758dc4c0244  models/first_s46.txt
2a8b83d5107f238283c4f0b9a336a6e82ab8ee5abaeb7499a2f6e816386fa852  models/goal_s42.txt
ec246518fbe18ca50f6c3ac7d44d193ba520074fb9db1e43d22ba27177e50ed2  models/goal_s43.txt
893cf9e551d9ac58c74aa6b3dc3535c9a00a181bdbca28740c9265e628a683a1  models/goal_s44.txt
7ee8ea0faefbbeec9255835c25c6c97ed3cb5a1ef89cc2c3a3d2fc8945236b7f  models/goal_s45.txt
c20800a11ff50fe1172d9daf942dc0617650c0c4e0166c5c13e4409c9ef6e4ca  models/goal_s46.txt
```

## 3　12 月の読み込み確認

[予想コード](../../scripts/v4/forward_q5e.py)の `load_frozen(name, fixed_path, fixed_sha256)` に `Q5e` または `Q5e-27` を明示する。名前の既定値はない。固定記録の SHA-256、設定、各 20 本の SHA-256、系列、列名と順、木の数を検査する。`predict(model, frame, *, threads)` の入力は `RACE_CODE, UMABAN` に X を続けたもの。実測角・着順など追加の列は拒否する。K3 の再現時だけ、直線分の乱数を確保する末尾の `straight` 列を渡せる。

1 回の呼び出しを 1 期間として `default_rng(s)` から始め、頭数、競走コード、馬番の昇順。頭数ごとに最初の角・4 角の標準正規乱数、ゴールの Gumbel 乱数をこの順に各 512 本引く。角はそれぞれ生点数 5 本の平均を使い、k1 = 1.00、k4 = 0.95。ゴールは系列ごとに 1 本。直接予測の生点数 5 本の平均から、折れ点 10%、g1 = 1.32、g2 = 1.08 の目標勝率 c を作る。展開別の勝率の平均を c に合わせる。返り値は系列・頭数別のキー、各順位、調整後の確率、平均勝率・平均着順・3 着内確率、調整記録など。

2026-12-05〜27 の学習対象全 8 日、233 戦、3,299 出走を 1 期間として 2 版それぞれ 5 系列で確認した。`input/december.pkl` に実績列はない。全競走・馬番を照合し、各版 1,165 戦・系列、596,480 組の抽選で最初の角・4 角・着順がすべて順位の置換だった。下表は全系列の最大値。

| 確認した量 | 条件 | Q5e | Q5e-27 |
|---|---:|---:|---:|
| 調整回数 | 2,000 以下 | 12 | 14 |
| 平均勝率と c の絶対差 | 1e−10 未満 | 9.99012e−11 | 9.95132e−11 |
| 各抽選の勝率の和と 1 の絶対差 | 1e−9 以下 | 6.66134e−16 | 6.66134e−16 |
| 平均勝率の和と 1 の絶対差 | 1e−9 以下 | 1.11022e−15 | 8.88178e−16 |
| 3 着内確率の和と 3 の絶対差 | 1e−9 以下 | 0 | 0 |

系列別の記録は `december-check.json`（SHA-256 `cfdce8e46729f7ebb770bdb640eabe4d701394de091f52de804f6f1b9e9894ae`）。学習に使った競走なので、着順・角の実績と突き合わせた成績は計算していない。

## 4　作り直しと再検査

作業場所の補助コードと版は次のとおり。新規作成は同じ `work/` 直下の空の別フォルダーで、同じ版・改行の `tree/` と下記 3 ファイル、隣の入力元を保ち、指定 Python で順番に実行する。既存の固定物には上書きしない。入力作成には K4 と同じローカル DB が必要。学習物はファイルで比較する。再現記録と固定記録には実行時刻も入る。

| 手順 | 補助コードの SHA-256 |
|---|---|
| `python -B k6_sources.py` | `92fdea06aadc1b6ce08fde21f4aaf2041e9e55bdcbc6593e885133fd2e009f27` |
| `python -B k6_input.py` | `1012023730cb34cc85481b9a1a3d878097639ac8b911374eda641462474da2ac` |
| `python -B k6_fit.py replay` の後、一致を確認して `python -B k6_fit.py train` | `7f967b9b53495593adeadf0bfe7c544afd3d7124ddcfbb4e37d2925b763f6d4b` |

**保存物だけの再検査**は下の一覧の `k6-freeze`。提出版の [制作機用検査](../../tests/check_forward_freeze.py) が固定記録から入力・再現記録・台帳と 20 本ずつの SHA-256 をたどり、旧版と再現物を全バイト比較し、両版の 12 月の確認をやり直す。DB 照会・再学習・採点は行わない。

[合成試験](../../tests/test_forward_q5e.py) 6 件と既存の連鎖試験 74 件を実行した。合成試験は両形式の読み込み、改変・混入・未指定の拒否、飛び馬番、少頭数、直線の乱数枠、40 戦をまたぐ分割、系列別の抽選・調整を含む。引数の静的検査も実行した。

```paddock-checks
{"id":"k6-forward","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_forward_q5e.py"]}
{"id":"k6-chain","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_chain*.py"]}
{"id":"k6-contracts","env":"ci","argv":["python","-B","scripts/check_contracts.py"]}
{"id":"k6-verdict","env":"ci","argv":["python","-B","scripts/check_verdict.py"]}
{"id":"k6-freeze","env":"machine","argv":["python","-B","tests/check_forward_freeze.py","--folder","E:/horserace_yosou/work/forward","--fixed-sha256","21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380","--threads","10"],"inputs":[{"path":"E:/horserace_yosou/work/forward/q5e27/fixed.json","sha256":"21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380"},{"path":"E:/horserace_yosou/work/forward/q5e27/sha256.txt","sha256":"9a3d5187dfd0a73c27537996c78cff4cc1f6f7755072b9b3886556f41a631f12"},{"path":"E:/horserace_yosou/work/forward/input/december.pkl","sha256":"389be650be41db9c88cfe34e3d289d23f933a82f2e2f7a8cd2723a30e82abb68"},{"path":"E:/horserace_yosou/work/corner4/q5e/fixed.json","sha256":"13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab"}]}
```

## 5　範囲と引き継ぎ

- **独立点検**　2027-01-02、作成と別の Codex 担当が K8 から対象を独立抽出し、全キーと教師 3 列、旧学習分の保存 93 列、再現物と台帳、列順・木の数・系列、12 月の集計と予想コードを点検した。独立担当による再学習・予想の再実行はしていない。
- **手作業での補完**　なし。既存の入力・学習物、当日用経路、公開物、設計・採否条件を変更していない。
- **未確認・未実施**　Opus の提出版検収、CI、push と発走前の期限確認。Git 操作は委任票により Opus が担当。区切り③の DB 出馬表からの作り直し、K3 の保存予想との照合、2027 年の予想と採点、当日用への切り替えは今回の範囲外。
- **期限**　登録・学習物の SHA-256・コードを 2027-01-04 の最初の発走前に push する。間に合わなければ [登録 1 節](2027-01-02-forward-prereg.md#1-確かめ方) に従い、push 翌日以降の開催から数えて除外日を報告する。③は push 後の開始合図を待つ。

## 検収（Claude Opus 5.6、2027-01-02）

**検収：合格。この版を push した時点で固定とする。** 別のプログラムで確かめた（制作機 `work/forward-claude/check.py`、SHA-256 `d857018575e89916b425fa42bcc08620bc29835f5b84818d9ae37b3d3aec4653`）。

- **対象**　K8 の表から条件どおりに選び直し、15,563 戦・217,478 出走の集合が一致。2027 年の行は 0
- **教師**　着順・最初の角・4 角が走表と全行一致。2025 年 6 月以降の 62,581 行の着順は DB とも一致
- **入力**　2025 年 9 月以降の 3,774 戦・52,901 行の 87 列を、K4 の採点時の入力と比べた。違いは 2026-11-22〜29 の 12 列だけで、K8 が訂正した旧い表の年齢群の誤り（83 戦）の影響がある時期に限られる。能力の列で最大 0.022
- **学習物**　20 本の SHA-256、木の数、台帳が一致。制作機用の検査 `k6-freeze` も通った
- **確かめていない**　Q5e-27 の成績（登録どおり、2027 年の競走で測る）

## 判定欄

今回は固定のみ。下の件数は判定用に採点した戦数で、学習戦数は含めない。A〜C の数値は算出していない。

```paddock-verdict
{"task":"K6","kind":"探索","verdict":"採否なし","matched":true,"seeds":5,"scopes":{
"all":{"races":0,"rows":{"first_tau:past":null,"c4_tau:past":null,"fin_tau:ability":null,"win_ll:ability":null,"brier3:ability":null,"win_ll:direct":null,"fin_tau:v4":null,"win_ll:v4":null,"win_ll_given_first:direct":null}},
"op":{"races":0,"rows":{"first_tau:past":null,"c4_tau:past":null,"fin_tau:ability":null,"win_ll:ability":null,"brier3:ability":null,"win_ll:direct":null,"fin_tau:v4":null,"win_ll:v4":null,"win_ll_given_first:direct":null}}}}
```

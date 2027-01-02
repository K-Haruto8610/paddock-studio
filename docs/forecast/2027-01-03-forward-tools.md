# K6　過去走の表、発走前の87列、予想保存の再現確認

2027-01-03 付、区切り③。作成側の実行は 2027-01-02 JST。[登録](2027-01-02-forward-prereg.md) 3・4 節に従い、2026 年までのデータで検査した。**3 項目とも再現条件を満たした。** 探索・採否なし。2027 年の競走は処理していない。

| 検査 | 対象と結果 | 実測時間 |
|---|---|---:|
| [表更新](../../scripts/v4/refresh_tables.py) | 2026-12-27 までの 23,324 戦。K8 の 8 表でキー・列順・値・欠測位置の差 0 | 更新 174.575 秒、全表照合 10.329 秒 |
| [入力作成](../../scripts/v4/forward_inputs.py) | 11/28〜12/27 の 313 戦・4,419 出走を生成。K4 の新表分 274 戦・3,896 出走の 87 列は 338,952 セルすべて一致 | 作成 18.272 秒、独立した 3 日の検算と K4 照合 107.786 秒 |
| [予想保存](../../scripts/v4/forward_replay.py) | Q5e の K3 対象 302 戦・4,274 出走、5 系列。保存入力でも新しい入力を用いても、勝率・位置確率の最大絶対差 0 | 保存入力 18.843 秒、新規入力 18.518 秒。照合込みで各 22.335 秒、21.998 秒 |
| Q5e-27 の保存確認 | 期間全体 313 戦で保存し、同じ入力から再実行して 143 ファイルの SHA-256 が一致 | 初回 19.123 秒 |

各時間は個別の経過時間。入力作成は保存までを含み、入力台帳の 18.218 秒は保存直前まで。表の独立工程を並行し、予想照合 2 通りも並行した。予想は各 4 スレッド、全体で同時 20 スレッド以内。初回の表更新は二重に起動せず、前のプロセスの終了コード 0、`refresh3/tables.log` 末尾、`complete.json` を確認して引き継いだ。

## 1　使い方

制作機の `E:/horserace_yosou/work/forward` を起点とする PowerShell の例。固定版は `1b622c514a485a8d4638749fe317c757fcf4da65`（[区切り②](2027-01-03-forward-freeze.md)）、K0・K8 取り込み版は `232a3d9f81105c5d39e223136432a1082722dcff`。ローカル DB と K8 の固定資産が必要。各出力先は新規フォルダーに限る。以下は今回の期間を別の場所で作る例で、終了コードが 0 のときだけ次に進む。

```powershell
$py = 'E:/horserace_yosou/paddock-venv/Scripts/python.exe'
& $py -B tree/scripts/v4/refresh_tables.py --through 2026-12-27 --out run3/tables
if ($LASTEXITCODE) { throw '表更新失敗' }
& $py -B tree/scripts/v4/forward_inputs.py --tables run3/tables --start 2026-11-28 --end 2026-12-27 --out run3/inputs
if ($LASTEXITCODE) { throw '入力作成失敗' }
& $py -B tree/scripts/v4/forward_replay.py --inputs run3/inputs --name Q5e-27 --fixed q5e27/fixed.json --fixed-sha256 21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380 --threads 4 --out run3/q5e27
if ($LASTEXITCODE) { throw '予想保存失敗' }
```

併記用の Q5e は `--name Q5e --fixed ../corner4/q5e/fixed.json --fixed-sha256 13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab` に替え、別の `--out` へ保存する。案も SHA-256 も省略できない。同じ系列でも期間を分割すると乱数の対応が変わる。比較するときは入力の競走集合、頭数別の並び、直線の乱数枠までそろえる。

## 2　表の更新と照合

`--through` は含める最終日。SQL で翌日未満（今回は `20261228` 未満）に制限する。K8 と同じく基礎表・レーティング・年齢群を作り、ペース、B1、B2、能力、遷移を更新する。公開系の締切は 2025-06-01 未満。固定資産 7 ファイルを前後で照合し、保存済みの係数と尺度、角の幅、標識の尺度を維持した。馬体重の補完値は保存値との一致を検査した。ペースの推定器本体は未保存のため K8 と同じく固定期間で復元し、コース標準、旧表の締切後 4,992 戦の予測とペースが完全一致してから追加 299 戦に適用した。

[check_tables](../../scripts/v4/check_tables.py) で DB と v4 の 7 表を照合し、各表の不足・余分 0、最終日 12/27 は 23 戦。全検査と保存ファイルのハッシュ計算の後に `complete.json` を置く。異常終了したディレクトリは再利用しない。

| K8 の比較元は `../table-refresh/new/outputs/` | 行数 | 列数 |
|---|---:|---:|
| `f0-context/runs` | 324,778 | 40 |
| `v4/races` | 23,324 | 21 |
| `v4/runs` | 323,721 | 64 |
| `v4/pace_expect` | 23,324 | 8 |
| `v4/figure` | 323,721 | 82 |
| `v4/figure_b2` | 323,721 | 70 |
| `v4/c/ability` | 323,721 | 11 |
| `v4/transitions` | 1,383,993 | 67 |

[全件照合](../../tests/check_forward_tables.py) はキー、行順、列名と順序、各データ列の型、配列 `lead` の内部も比較した。丸め差のある列はない。5 表はファイルも同一。`races`・`runs`・`transitions` は pickle のバイト列が異なる。前 2 表には列名 Index の文字列格納方式の違いがある。`schema.json` は `transitions_meta.seconds` の実測時間（構築 66.6 → 57.3 秒、計 69.7 → 60.4 秒）のみ異なる。係数、設定、検査結果の差はない。

## 3　入力の範囲と丸め差

`--start` と `--end` は両端を含む。確定後に作り直す用途であり、完成表は終了日まで必要。対象日 D の出馬表は DB から取得し、除外後の頭数、馬番、馬、開催条件を照合する。出馬表の SQL は出走可否を返し、着順・通過・時計・当日馬体重・オッズを返さない。過去走は D 未満。騎手・馬・血統などの履歴は日単位の直前までで集計し、D の他戦も入れない。保存表から対象馬に渡すのは発走前の値だけ。馬体重は前走以前の値または固定補完値を使う。

- 期間中の JRA 平地の対象は 11 開催日。出馬表の馬番 1〜18 の 4,431 行から取消 7・除外 5 を除き、中止 11 を含めた。失格も出走扱い。中止等で最初の区間 S0 が無い 5 頭は、履歴を前日で切って復元した。馬番の欠番は残す。8 頭未満は 4 戦。1,200m 未満も対象だが今回は 0 戦で、合成試験に 1,100m を含めた。直線（track 10・29）と不成立・競走全体の中止は対象外。
- [K10](2026-stakes-review-prereg.md) の新表分で [K4](2027-01-02-ability-scoring-prereg.md) の `q3score/features.pkl` にある `old=False` を照合。全クラス N が 270 戦・3,838 出走、L・OP・重賞 S が 28 戦・438 出走、重複 24 戦・380 出走。和集合の 274 戦で差のある列は 0、欠測差も 0。K6 の対象はこの比較用の部分集合に狭めない。

### 履歴を切って独立再計算

[検算](../../tests/check_forward_inputs.py) は D 以降を除いた走表、競走表、B2、年齢群の原表を使い、D の時計・通過・着順を空欄にしてレーティング、過去の馬体重、区間履歴、能力、ペース等を再計算する。基準は列別に絶対差 `1e-9` 以下（相対許容差 0）かつ欠測位置の一致。3 日それぞれで切り直した。

| D | 履歴最終日 | 戦 | 出走 | `fig_pre_ctx_dev` の差の件数 | 最大絶対差 |
|---|---|---:|---:|---:|---:|
| 11/28 | 11/23 | 23 | 330 | 35 | 5.55×10⁻¹⁷ |
| 12/13 | 12/12 | 35 | 482 | 51 | 5.55×10⁻¹⁷ |
| 12/27 | 12/26 | 23 | 333 | 35 | 1.11×10⁻¹⁶ |
| 計 | | 81 | 1,145 | 121 | 1.11×10⁻¹⁶ |

3 日の 99,615 セルで、他の 86 列の差、欠測差、許容幅超過はすべて 0。個票は `input3/verified/`。`--out` を省略した最終再実行でも同じ件数・最大差（108.319 秒）。別途、11 日全体を日別の履歴で一括再構成した検算（111.480 秒）でも差は同列だけ。313 戦・384,453 セル中 89 戦の 452 セル、うち K4 比較対象で 79 戦の 418 セル、最大 1.1102230246251565×10⁻¹⁶。欠測差・超過 0。全明細は `input3/blank-all.jsonl`（SHA-256 `8951ee4732c6c462c162b68b2290cdaedf4df2477656d8917a6d397aa520c499`）、対象分は `input3/blank-k3.jsonl`。

[能力表](../../scripts/v4/c_common.py) は速い流れの項を加算した後で同じ項を引く。空欄からの検算はその項を最初から加えない。`input3/roundoff.py` で実績フラグを参照せず両式を試すと、両式とも一致 81 戦、項なしだけ 140 戦、加減算だけ 92 戦、説明できない競走 0。元値の差 444 行が競走内平均との差を取ると 452 行に及ぶ。**2027 年分も K10・K4 と同じ順序で作った表の発走前の値を正とする。** 検算値による置換はしない。

## 4　保存した予想の照合

[検査](../../tests/check_forward_replay.py) は [K3](2027-01-02-corner4-try3.md) の `extra` と同じ 305 戦・4,324 出走を頭数・競走コード・馬番の順に渡す。直線 3 戦・50 出走の乱数枠を残し、予想は 302 戦・4,274 出走、13 種の頭数、系列 42〜46、各 512 組。新入力の検査では、旧表の 31 戦（直線を含む）を K4 から残し、新表対象の 274 戦を作り直した 87 列で置き換えた。

- 保存入力 `save3/reference2/` と新入力 `save3/integrated/` の両方で `../corner4/q5escore/extra_*` の共通表 448,290 要素が一致した。系列別の予想と引き直し用乱数はそれぞれ **130/130 ファイルがバイト一致**。勝率・最初の角と 4 角の各順位および前・中・後ろの確率は各系列で最大絶対差 0。木の境界で `1e-9` を超えた競走は 0 件。超過時は `verification.json` の `over_tolerance` と `probability_exceeded` に競走コード・系列・列別の差と対象を残す。
- 予想は固定版 [forward_q5e.predict](../../scripts/v4/forward_q5e.py) で作る。保存物は頭数別の共通配列と系列別の抽選・調整結果、引き直し用乱数。`predictions.json` に競走一覧、作成時刻、案、系列、入力・表・固定記録・コード・各ファイルの SHA-256 を記録する。表の識別子は検証済みの入力台帳から継ぐ。予想時に DB や結果表を開かない。
- Q5e-27 は `input3/all` から `save3/full27` に保存した。全 313 戦で調整は最大 14 回、最大残差 9.9994×10⁻¹¹、勝率和の誤差は最大 1.11×10⁻¹⁵、3 着内確率の和は全件 3。[保存物の再検査](../../tests/check_forward_saved.py) で 143 ファイルが一致した。学習期間内の動作確認であり、成績は計算していない。

## 5　毎月の点検と止まる条件

1. 対象月の最終確定日を指定して別の場所に表を更新する。前回までの表、固定記録、登録、コードは保存する。完成印・更新範囲・固定資産のハッシュと `check_tables` の過不足を確認する。日付ごとの対象一覧、全体と OP 以上の件数、取消・除外、馬番と出走数、87 列の欠測位置を照合する。
2. 対象期間の入力を作る。`tree` から `python -B tests/check_forward_inputs.py --tables <表> --inputs <入力> --days <開催日...> --out <新規の検査先>` で日付を切って検算する。`--reference` は下記の 2026 年の照合に限る。定義上未観測の履歴以外の欠測、一致しないキー、超過した値を個票で調べる。推定で埋めたり競走を黙って外したりしない。
3. 両案を明示し、同じ期間・順番で別々に保存する。台帳の SHA-256 を別に控え、下の `k6-saved` のパス、案、固定記録と台帳の SHA-256 を対象分に替えて全ファイルを再検査する。発走前保存分があれば当時の馬場発表との差と予想の一致を別記する。採点には登録どおり作り直した方を使う。
4. **全体を止める条件**は固定物・コード・表の不一致、未完成の台帳、対象の過不足、対象日以降の情報の混入、欠測位置の不一致、説明できない値の差、未収束、確率和の異常。採点時は中止・失格以外の角の欠測や v4 と対象の違いでも止める。再開指示により、今回の K3 再現で新入力の丸めだけが木の境界に効く場合は、超過を全件記録して継続する扱いとした。該当なし。
5. 月次は件数・欠測・ハッシュ・再現性まで。2027-08-31 終了前に A〜C は算出しない。OP 以上が 150 戦に届かなければ達した開催日まで延ばし、その後に 1 回だけ判定する。

## 6　証跡と再実行

`work/forward/` の保存場所。台帳自体には時刻が入るため、再作成した場合は台帳内の対象と個々のファイルを比較する。

| ファイル | SHA-256 |
|---|---|
| `refresh3/tables/complete.json` | `f9a9f16209ac9f9cf2dc12d1b96caa143498f1f7191bf22e3a154003cbd90b68` |
| `input3/all/inputs.json` | `69e6d0fd8c8301ee174bfc86cbe845c206b85b9d12a12acca1777c4830cba81a` |
| `input3/all/features.pkl` | `aebefc3c31aae165e3eceb34543195874fe9f019b40aa3d786b9a30e39cbb3da` |
| `save3/reference2/verification.json` | `8dae613073b2e384c1715a186b8cc468c6310edfcb6582639e864c4ac12d4705` |
| `save3/integrated/verification.json` | `02e4ff8e66f6ca6e6efbbf9d148aede3e34085d0e23c0f98cead9828f46e3cc7` |
| `save3/full27/predictions.json` | `dcdac5754b30e3261c1d3d7f0b75badd831bb718d47f5cfa2c837e165b00120b` |

[更新の合成試験](../../tests/test_refresh_tables.py) 8 件、[入力](../../tests/test_forward_inputs.py) 6 件、[保存](../../tests/test_forward_replay.py) 5 件。日付境界、出走条件、同日実績の遮断、欠番、S0 の復元、引数不足、改変、失敗後の完成印、上書き拒否を含む。既存の固定予想 6 件、表検査 5 件も再実行した。下の `k6-inputs` の DB 行数は 3 日の出馬表 331＋483＋334 行（取消・除外前）。ローカル DB の読み取りは SELECT のみ。

```paddock-checks
{"id":"k6-refresh","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_refresh_tables.py"]}
{"id":"k6-tools","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_forward*.py"]}
{"id":"k6-k8","env":"ci","argv":["python","-B","-m","unittest","discover","-s","tests","-p","test_workflow_tables.py"]}
{"id":"k6-args","env":"ci","argv":["python","-B","scripts/check_contracts.py"]}
{"id":"k6-verdict-tools","env":"ci","argv":["python","-B","scripts/check_verdict.py"]}
{"id":"k6-tables","env":"machine","argv":["python","-B","tests/check_forward_tables.py","--tables","E:/horserace_yosou/work/forward/refresh3/tables","--reference","E:/horserace_yosou/work/table-refresh","--complete-sha256","f9a9f16209ac9f9cf2dc12d1b96caa143498f1f7191bf22e3a154003cbd90b68"],"inputs":[{"path":"E:/horserace_yosou/work/forward/refresh3/tables/complete.json","sha256":"f9a9f16209ac9f9cf2dc12d1b96caa143498f1f7191bf22e3a154003cbd90b68"},{"path":"E:/horserace_yosou/work/table-refresh/new.sha256","sha256":"f8f7d212531c1ade6fdda0c5a21ddd2f11392f62321181f2de5a20dd0374bf92"}]}
{"id":"k6-inputs","env":"machine","argv":["python","-B","tests/check_forward_inputs.py","--tables","E:/horserace_yosou/work/forward/refresh3/tables","--inputs","E:/horserace_yosou/work/forward/input3/all","--days","20261128","20261213","20261227","--reference","E:/horserace_yosou/work/ability/q3score"],"inputs":[{"path":"E:/horserace_yosou/work/forward/refresh3/tables/complete.json","sha256":"f9a9f16209ac9f9cf2dc12d1b96caa143498f1f7191bf22e3a154003cbd90b68"},{"path":"E:/horserace_yosou/work/forward/input3/all/inputs.json","sha256":"69e6d0fd8c8301ee174bfc86cbe845c206b85b9d12a12acca1777c4830cba81a"},{"path":"E:/horserace_yosou/work/ability/q3score/sha256.txt","sha256":"194365af414689344ff8e6fcac175d891e90bcd488fcd479ddea05ab1f554fb7"},{"db":"mykeiba","last_date":"2026-12-27","rows":1148}]}
{"id":"k6-extra","env":"machine","argv":["python","-B","tests/check_forward_replay.py","--work","E:/horserace_yosou/work","--threads","4"],"inputs":[{"path":"E:/horserace_yosou/work/corner4/q5e/fixed.json","sha256":"13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab"},{"path":"E:/horserace_yosou/work/ability/q3score/sha256.txt","sha256":"194365af414689344ff8e6fcac175d891e90bcd488fcd479ddea05ab1f554fb7"},{"path":"E:/horserace_yosou/work/corner4/q5escore/sha256.txt","sha256":"c15985f8ec8f055647e75300aa92b32c735df94eaeafa72c2a5a273ebb684362"}]}
{"id":"k6-replaced","env":"machine","argv":["python","-B","tests/check_forward_replay.py","--work","E:/horserace_yosou/work","--threads","4","--rebuilt","E:/horserace_yosou/work/forward/input3/all"],"inputs":[{"path":"E:/horserace_yosou/work/corner4/q5e/fixed.json","sha256":"13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab"},{"path":"E:/horserace_yosou/work/ability/q3score/sha256.txt","sha256":"194365af414689344ff8e6fcac175d891e90bcd488fcd479ddea05ab1f554fb7"},{"path":"E:/horserace_yosou/work/corner4/q5escore/sha256.txt","sha256":"c15985f8ec8f055647e75300aa92b32c735df94eaeafa72c2a5a273ebb684362"},{"path":"E:/horserace_yosou/work/forward/input3/all/inputs.json","sha256":"69e6d0fd8c8301ee174bfc86cbe845c206b85b9d12a12acca1777c4830cba81a"}]}
{"id":"k6-saved","env":"machine","argv":["python","-B","tests/check_forward_saved.py","--tables","E:/horserace_yosou/work/forward/refresh3/tables","--inputs","E:/horserace_yosou/work/forward/input3/all","--saved","E:/horserace_yosou/work/forward/save3/full27","--manifest-sha256","dcdac5754b30e3261c1d3d7f0b75badd831bb718d47f5cfa2c837e165b00120b","--name","Q5e-27","--fixed","E:/horserace_yosou/work/forward/q5e27/fixed.json","--fixed-sha256","21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380","--threads","4"],"inputs":[{"path":"E:/horserace_yosou/work/forward/refresh3/tables/complete.json","sha256":"f9a9f16209ac9f9cf2dc12d1b96caa143498f1f7191bf22e3a154003cbd90b68"},{"path":"E:/horserace_yosou/work/forward/input3/all/inputs.json","sha256":"69e6d0fd8c8301ee174bfc86cbe845c206b85b9d12a12acca1777c4830cba81a"},{"path":"E:/horserace_yosou/work/forward/save3/full27/predictions.json","sha256":"dcdac5754b30e3261c1d3d7f0b75badd831bb718d47f5cfa2c837e165b00120b"},{"path":"E:/horserace_yosou/work/forward/q5e27/fixed.json","sha256":"21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380"}]}
```

**点検の範囲**　独立担当が②の固定物 47 ファイル、旧版、登録と予想コード、更新時の固定資産、完成記録、保存予想のハッシュと共通配列を照合した。実行担当が各道具を実行し、親が検査一覧を作業ツリーで再実行した。手での値の補完、外部取得、DB 書き込み、制作機の出力や当日用経路の変更はない。

**未確認・未実施**　Opus の提出版検収と CI、③の push、2027 年の実開催での再現、発走前保存分との比較、v4 との対象照合、採点。Git 操作は委任票に従い Opus が担当する。

## 7　検収（Claude Opus 5.6、2027-01-02）

**検収：合格。**

- 入力と予想の道具を、2026-12-05〜27 の 256 戦・3,604 出走で最初から動かした（入力 17 秒、予想 13 秒）。Q5e-27 の勝率は、別のプログラム（制作機 `work/forward-claude/cmp.py`、SHA-256 `b0aa1b20cb4eefa80ae1f24bba420bf895ccf4c1ac5d16d18b86966dd677997d`）の計算と最大 3.3×10⁻¹⁶ の差。最初の角・4 角で前にいる確率は、別の乱数 2,560 本の結果と乱数の範囲で一致した
- 止まり方：表に無い 2027-01-05 までを渡すと入力の道具が止まり、案の名前と固定記録を取り違えると予想の道具が止まる。どちらも出力は残らない
- 合成試験（表 8・入力と予想 17・表の検査 5・連鎖 74 件）が成功
- **確かめていない**　表の更新の道具は自分では動かしていない（Codex の全表照合の記録を読んだ）。2027 年の開催での動作は、最初の結果が DB に入ってから確かめる
- **まだ無い道具**　v4 を 2027 年の競走で走らせる道具と、A〜C を計算する採点の道具。2027 年 7 月までに作る

## 判定欄

件数は採点した競走のみ。今回の再現対象は含めない。

```paddock-verdict
{"task":"K6","kind":"探索","verdict":"採否なし","matched":true,"seeds":5,"scopes":{
"all":{"races":0,"rows":{"first_tau:past":null,"c4_tau:past":null,"fin_tau:ability":null,"win_ll:ability":null,"brier3:ability":null,"win_ll:direct":null,"fin_tau:v4":null,"win_ll:v4":null,"win_ll_given_first:direct":null}},
"op":{"races":0,"rows":{"first_tau:past":null,"c4_tau:past":null,"fin_tau:ability":null,"win_ll:ability":null,"brier3:ability":null,"win_ll:direct":null,"fin_tau:v4":null,"win_ll:v4":null,"win_ll_given_first:direct":null}}}}
```

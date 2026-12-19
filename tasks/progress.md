# 進捗と引き継ぎ

[現在の進捗](https://github.com/K-Haruto8610/paddock-studio/tree/task-progress)　／　[担当と申し送りの全文](https://github.com/K-Haruto8610/paddock-studio/blob/task-progress/tasks/progress.json)　／　[依存関係の図](workflow.md)

**制作機で更新すると台帳全文が公開される。** 担当者名、保存先、自由記述は GitHub の履歴に残る。認証情報や非公開情報は記入しない。成果物本体や `tasks/history/` は送らない。

取りまとめ役は `paddock-studio/` の親にある制作ルートで以下のコマンドを実行する。現行の原本はここにある `tasks/progress.json`。`main` の[初期台帳](progress.json)は動作確認用。

[全体の作業表](../AGENT_TASKS.md)と[検収の手順](../docs/change-harness.md)は引き続き適用する。

## 自分の1件を読む

~~~powershell
python -B tasks/progress.py next
python -B tasks/progress.py show D1
~~~

`next` は作業中・保留・前工程が済んだ候補を表示する。`show` は指定した1件の手順書、着手条件、前工程の成果物と版、申し送りを表示する。全件を見るときは `list`。番号は担当分に替える。

## 状態を更新する

`start`、`note`、`hold`、`done`、`reopen` は制作機に保存してから専用ブランチ `task-progress` を自動更新する。GitHub の画面から直接編集しない。

次はD1の書式例。引用符内を実際の値に替え、必要な操作だけを行う。担当名は同じ表記を使う。

~~~powershell
python -B tasks/progress.py start D1 --owner "担当名"
~~~

- 条件待ちの作業には `--confirm "条件を確認した根拠"` を添える。発表・成績・オーナー指定・検収の有無は担当が確認する。
- 途中経過を残すなら `note D1 --owner "担当名" --next "次に調べること"` を使う。作業中のまま記録できる。
- 完了時は成果物の保存先・版・確認結果・次の一手を渡す。後続がない場合は次の依頼を待つ旨を書く。

~~~powershell
python -B tasks/progress.py done D1 --owner "担当名" --artifact "work/JF-3角/相手.md" --version "成果物の版" --check "実際に確認した結果" --next "D2で前後順位を比較"
~~~

保留するときは `done` の代わりに次を使う。再開時は新しい担当者が `start` に `--confirm` を添える。保留前の成果物や確認結果も引き継げる。

~~~powershell
python -B tasks/progress.py hold D1 --owner "担当名" --reason "止まった理由" --resume "再開できる条件"
~~~

## 担当するときだけ読む補足

| 対象 | 追加する記録 |
|---|---|
| A2〜A5 | `--version` は正式な一対の比較ID（先頭12桁）。A2の `--check` に天候・馬場と照合結果を残す。A4は取りまとめ役が `note` で確認済み・未確認の馬番を更新する。 |
| V0 | `start` に `--race 開催ID` を付ける。特定中なら `done` で記録する。朝日杯FS（2026122009050611）はA2とオーナーの版・展開指定が必要。 |
| V0の完了 | `--version` に版と展開、`--artifact` に予想や修正元の場所を残す。新規と旧形式AS36〜38は `--route plan`、共通形式のカメラ修正だけ `--route camera` を付ける。 |
| V4 | 制作に参加していない担当が検査する。納品時の記録には開催ID・版・展開・保存先を含める。 |

## 完了後のやり直し・次の動画依頼

同時に扱う動画は台帳1つにつき1件。新しい依頼が来たら `python -B tasks/progress.py reopen V0 --reason "新しい依頼の内容"` で次の1件を準備する。前回の納品先は表示される旧台帳のV4にある。

`reopen` は旧台帳全体を `tasks/history/` に保存し、指定した完了済みの作業とそれに依存する工程を未着手に戻す。後工程が作業中なら停止する。成果物自体は変更しない。見せ場を変える場合はV1、出馬表の再照合はA1が起点。

## 反映されないとき

「制作機の台帳には保存済み」と表示されたら、同じ更新操作を繰り返さない。通信が戻った後の次の更新か、制作ルートでの `python -B tasks/progress.py sync` で未送信分をまとめて送れる。GitHub 側に別の更新があれば上書きを止める。双方の履歴を確認してから再開する。

制作機では Windows の `PaddockStudio-LedgerSync` がログオン中に5分ごとに `sync --if-needed` を行う。通信失敗後の再送と直接編集された台帳の点検に使う。失敗の記録は `tasks/.progress-sync/last-error.txt` に残り、次の同期成功時に消える。検査に失敗した台帳は送信しない。変更がなければ通信しない。

初回の設定は制作ルートの `tasks/` に [更新ツール](progress.py)と[同期処理](progress_sync.py)をそろえ、Git の認証を確認して `python -B tasks/progress.py sync --enable` を実行する。設定と未送信の履歴は `tasks/.progress-sync/` にある。クローン内の初期台帳や別のファイルでは有効化しない。

### 競合や制作機の移行から復旧する

1. 新しい制作機なら現行の台帳を移して初回設定を行う。既存の `task-progress` と履歴が異なると通常の送信は止まる。
2. [GitHub の履歴](https://github.com/K-Haruto8610/paddock-studio/commits/task-progress/)で最新の40桁の SHA とその版の台帳を確認する。制作機と突き合わせ、残す内容を制作機側にそろえる。判断できなければここで止める。
3. **制作機の内容を最新版としてよいと確認した後だけ**、`python -B tasks/progress.py sync --reconcile <確認したSHA>` を実行する。両方の履歴を残す。確認後に GitHub の版が変われば再び止まる。

`progress.json.lock` が残ったときは、定期実行を一時停止して手動・自動とも更新中のプロセスがないことを確認してから、残ったロックだけを外す。台帳を `check` で検査し、`sync` の後に定期実行を再開する。

## 記録を点検する

`python -B tasks/progress.py check` で台帳と手順書を確認する。JSONの `tasks` は番号別で、`status` が未着手・作業中・保留・完了、`handoff` が申し送り。前工程待ち・条件待ち・対象外は表示時に判定する。完了の記録と成果物の検収は別に行う。

[更新ツール](progress.py)の動作確認は `python -B tasks/test_progress.py`。テスト用の一時コピーだけを更新する。CI でも手順書と初期台帳の対応、図の依存関係、更新と差し戻しの動作を検査する。

```paddock-checks
{"id":"task-ledger","env":"ci","argv":["python","-B","tasks/progress.py","check"]}
{"id":"task-handoff","env":"ci","argv":["python","-B","tasks/test_progress.py"]}
{"id":"task-sync","env":"ci","argv":["python","-B","tasks/test_sync.py"]}
```

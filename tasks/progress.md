# 進捗と引き継ぎ

13件の担当と申し送りは、取りまとめ役が1つの台帳に記録する。[作業一覧](README.md)と[依存関係の図](workflow.md)には進捗を書き写さない。

- **クローン単体**　リポジトリ直下から以下のコマンドで[初期台帳](progress.json)を確認できる。
- **制作機**　`paddock-studio/` の親にある制作ルートで実行する。更新先は制作ルートの `tasks/progress.json` だけ。リポジトリの初期台帳とは自動同期しない。リポジトリ直下から現行の記録を読む場合は `python -B tasks/progress.py --file ../tasks/progress.json next` を使う。

[全体の作業表](../AGENT_TASKS.md)と[検収の手順](../docs/change-harness.md)は引き続き適用する。

## 自分の1件を読む

~~~powershell
python -B tasks/progress.py next
python -B tasks/progress.py show D1
~~~

`next` は作業中・保留・前工程が済んだ候補を表示する。`show` は指定した1件の手順書、着手条件、前工程の成果物と版、申し送りを表示する。全件を見るときは `list`。番号は担当分に替える。

## 状態を更新する

制作機では以下の操作もすべて制作ルートで行う。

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

## 記録を点検する

`python -B tasks/progress.py check` で台帳と手順書を確認する。JSONの `tasks` は番号別で、`status` が未着手・作業中・保留・完了、`handoff` が申し送り。前工程待ち・条件待ち・対象外は表示時に判定する。完了の記録と成果物の検収は別に行う。

[更新ツール](progress.py)の動作確認は `python -B tasks/test_progress.py`。テスト用の一時コピーだけを更新する。CI でも手順書と初期台帳の対応、図の依存関係、更新と差し戻しの動作を検査する。

```paddock-checks
{"id":"task-ledger","env":"ci","argv":["python","-B","tasks/progress.py","check"]}
{"id":"task-handoff","env":"ci","argv":["python","-B","tasks/test_progress.py"]}
```

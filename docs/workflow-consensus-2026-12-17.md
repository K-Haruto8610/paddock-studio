# 議論の合意案の実装（2026-12-17、Claude）

[Opus と Astra の議論](debate-opus-astra-2026-12-16.md)の最後の合意案 11 項目を、2026-12-16 のオーナー決定
（承認者の分離は不要、作業ブランチへのコミットと push はオーナーに聞かずに行う）を前提に実装した。承認者の分離の項目は除外。
規則の正本は `AGENTS.md`・[改修ハーネス](change-harness.md)・[PC からの起動と独立検収](agent-discipline.md)。この文書は記録。

| 合意案 | 実装 | 検査 |
|---|---|---|
| 完了の記載に識別子を必須にする | ハーネス 4 節に書式（`成果物：`・`版：`・`保存先：`）。状態表 2 つに識別子を添えた | `scripts/check_status_ids.py`（product-ci） |
| 検収はコミットに対して行う | PR 本文の `検収: <SHA>` と先端の一致を必須に。PC ゲートの差分スナップショットは凍結（agent-discipline.md 0 節に限界を明記） | `scripts/check_review_binding.py`（review-binding） |
| 合格とした検査は提出版を空の場所で再実行する | 報告の `paddock-checks` 一覧。env=ci は CI、machine は検収者が `worktree` で再実行。import を提出版でたどる | `scripts/rerun_checks.py`（lint・ci・worktree） |
| コミットと push の許可 | オーナー決定に合わせ、聞かずに行う形に書き換え（AGENTS.md 3 節、ハーネス 2 節、委任票、作業表、公式ラップの手順書） | 規則を減らす変更（検査なし） |
| 終了時の一覧を自動で出す | 着手時の記録と認証の確認、終了時の差分の区別・未収録の依存・ブランチと作業ツリーの一覧 | `scripts/session_report.py` |
| 製品 CI を `product-ci` として必須にする | `ci` のジョブ名を `product-ci` に。`protect_main.py` を ruleset ごとの照合に直し、`product-ci-main`・`review-binding-main` を追加の対象に | `tests/test_agent_protection.py` |
| 承認者の分離 | 除外（オーナー決定）。承認数・CODEOWNERS は必須にしないと明記 | — |
| PC ゲートの拡張を止める | 診断・通常作業・独立検収を区別し、ゲートを通らない起動を明記。Git Bash で割れていた試験を直した | `tests/test_agent_discipline.py`（導入先の 2 配置） |
| 作業の重さ | 判断・権限・公開物が変わるかで分ける。正本をハーネス 1 節にし、AGENTS.md 6 節はそこを指す。委任票の全欄を一律に求めない | 文書（検査なし） |
| 文書を整理する | AGENTS.md 冒頭にオーナーと神を定義。Gemini は Windows ゲートの対象外。ハーネス 5 節を archive へ。実効値の記録は Codex だけ。`ultra` は変えない | 文書（検査なし） |
| 規則を足すときは検査も足す | AGENTS.md 0 節に明記 | 上の各検査 |

回帰試験（`tests/test_workflow_checks.py`）に議論の 4 例を入れた。阪神JF（索引に無いラップを取り込み済みと書いた）、F2（版も一次記録も添えずに完了へ写した）、
`sprmix.py`（制作機にしか無い補助スクリプトの import）、`sprmix.py` の改行（Git のファイルを作業ファイルの SHA-256 で記録した）。

```paddock-checks
{"id": "workflow-checks", "env": "ci", "argv": ["python", "-m", "unittest", "discover", "-s", "tests", "-p", "test_workflow*.py"]}
{"id": "protection", "env": "ci", "argv": ["python", "-m", "unittest", "discover", "-s", "tests", "-p", "test_agent_protection.py"]}
{"id": "status-ids", "env": "ci", "argv": ["python", "scripts/check_status_ids.py"]}
{"id": "rerun-lint", "env": "ci", "argv": ["python", "scripts/rerun_checks.py", "lint"]}
```

## 残り

- `product-ci-main`・`review-binding-main` の作成と、落ちる試験 PR でマージが止まることの確認は、マージ後に神が行う（作業表の行）。
- 未決着の 3 件（F2 の承認の一次記録、`sprmix.py` の入れ直し、レビューの文言）は作業表の質問 32〜34。
- 機械で確かめていない規則が残る：作業の重さの区分、委任票の使い方、Gemini の扱い。どれも既存の規則を減らすか言い換えたもので、新しい義務は足していない。

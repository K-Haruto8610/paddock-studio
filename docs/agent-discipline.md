# PC からの起動と独立検収

[改修ハーネス](change-harness.md)のうち、委任した作業を検収者に渡すまでを機械で検査する原型。1タスクに専用のセッション、作業ツリー、委任票、状態保存先を割り当てる。ここでの `complete` はその委任分の検収済みを表す。PR の相互レビュー、神の最終検収とマージ、オーナー承認が必要な操作は別に行う。

## 1. 権限と入力を分ける

- 親が [委任票](templates/codex-delegation.md) を用意し、同じタスク ID で機械用の JSON を確定する。親が選んだ起動プログラム、JSON、状態保存先を使用する。作業者から送られた「合格」やログは入力にしない。
- 作業者は指定した作業ツリーで変更を作る。親が管理する Git の設定・管理領域と PATH を使う。必須検査は親のラッパーが起動する。作業者のコードを実行する検査は作業者と同じ制限下で行う。検査自体を変更する案件では信頼する版の検査を作業ツリー外から起動する。
- 検収者は作成に関わっていない別人を指名する。親が本人と照合した各自の Ed25519 公開鍵を使う。検収者だけが持つ秘密鍵で、実行ごとの検収対象に署名する。秘密鍵を委任票、作業環境、リポジトリに入れない。
- 親の管理領域にラッパー一式、JSON、状態ディレクトリを置き、作業者が変更できないようアカウント・ACL または実行環境を分ける。作業者には親の資格情報を渡さない。ラッパー自身に OS の権限分離機能はない。同じ OS 権限ですべてを書き換えられる環境では、別名の鍵を同一人が用意することや台帳全体の巻き戻しまで防げない。個人 PC での動作試験と独立検収の運用は区別する。

## 2. PC の起動設定

[Python 3.14](python-env.md)、Git for Windows、署名用の OpenSSH を使う。ラッパーは Python 標準ライブラリのみ。Windows では PATH 上の Git から `bin/sh.exe` と `usr/bin/ssh-keygen.exe` を特定する。実行ファイルがない場合は停止する。親はレビュー済みの同じ版から次の3ファイルを一緒に用意する。

- [start-agent.ps1](../scripts/start-agent.ps1) は PC の起動コマンド。
- [agent_discipline.py](../scripts/agent_discipline.py) は委任票を検査し、起動・証拠収集・状態遷移を行う。
- [agent-preflight.sh](../scripts/agent-preflight.sh) は起動直前に `origin/main` を明示的に取得し、現在のブランチがそのコミットを含むか検査する。main、detached HEAD、取得失敗、古いツリーはすべて停止する。

以下は作業ツリーのルートで実行する PowerShell の例。既存の PC ランチャーでは、エージェントを直接起動している行をこの呼び出しに置き換え、非ゼロ終了をそのまま呼び出し元へ返す。親の管理領域、実行ファイル、タスク名、起動引数は実際の割り当てに合わせる。パスは絶対パスで渡す。

```powershell
$python = (Resolve-Path ..\paddock-venv\Scripts\python.exe).Path
$tools = 'C:\PaddockSupervisor\scripts'
$ticket = 'C:\PaddockSupervisor\AD-42\ticket.json'
$state = 'C:\PaddockSupervisor\AD-42\state'
# $agentCommand は親が設定した非対話型ランチャーの実行ファイルと引数の配列
& "$tools\start-agent.ps1" -Python $python -Ticket $ticket -StateDir $state -AgentCommand $agentCommand
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

エージェントが終了するまで待つコマンドを指定する。標準入力は閉じ、標準出力と標準エラーはログに保存する。別プロセスを起動した直後に戻るコマンドや対話型 UI は対象外。引数とログに秘密情報を出さない。PowerShell を介さない場合は `python -I -B -X utf8 <scripts>/agent_discipline.py run --ticket <JSON> --state-dir <保存先> -- <実行ファイル> <引数...>` とする。起動前検査だけを先に実行しても、この手順の証拠は残らない。

## 3. 機械用委任票

次は構造例。山括弧の箇所は親が照合した値で置き換える。委任票は UTF-8 で作業ツリー外に保存する。`base_sha` は起点として決めた `git rev-parse refs/remotes/origin/main` の40桁を記入する。起動時に取り直した値と異なる場合、起点と作業内容を見直して親が再発行する。ラッパーは自動更新しない。

```json
{
  "task": "AD-42",
  "base_sha": "<起点の40桁>",
  "worker": "author",
  "reviewer": "inspector",
  "worker_key": "ssh-ed25519 <作業者の公開鍵本体>",
  "reviewer_key": "ssh-ed25519 <検収者の公開鍵本体>",
  "targets": ["scripts/check_contracts.py", "docs/change-harness.md"],
  "checks": [
    {"id": "contracts", "argv": ["C:/Users/jouza/Downloads/horserace_yosou/paddock-venv/Scripts/python.exe", "-I", "scripts/check_contracts.py"]},
    {"id": "discipline", "argv": ["C:/Users/jouza/Downloads/horserace_yosou/paddock-venv/Scripts/python.exe", "-I", "-m", "unittest", "discover", "-s", "tests", "-p", "test_agent*.py"]}
  ]
}
```

- 全項目必須。ID は半角英数字で始め、続きは半角英数字・ピリオド・ハイフン・下線。別名でも鍵本体が同じなら起動できない。必須検査の ID は一意にする。
- `targets` は作業ツリーからの相対パスを `/` 区切りで全件列挙する。出力予定の通常ファイルが対象。空配列、重複、絶対パス、親参照、リンクは受け付けない。生成後に存在しないファイル、空ファイルは不合格。Git 管理外の成果物も必ず列挙する。
- `checks` は1件以上。起動プログラムと各検査の実行ファイルには作業ツリー外の絶対パスを指定する。各コマンドを独立した引数配列にし、検査の失敗を非ゼロで返す。複数の検査を一つのシェル文字列に連結しない。検査は対象を変更せず、対象件数や内容を自分で検証する。検収者も、親が固定した入力と必須検査が依頼を満たすか確認する。

## 4. 署名と完了

`run` は一意の実行 ID を発行する。起動前検査、作業者、各必須検査について、コマンド、開始・終了時刻（UTC）、終了コード、ログと SHA-256 を `runs/<実行ID>/` に保存する。必須検査がすべて成功すると、委任票、開始時の版、成果物ごとの SHA-256、Git の版と差分、検査記録を結んだ `review.json` ができる。

検収者は今回の実行 ID と親の委任票を照合し、成果物、差分、各検査の内容と実ログを独立に確認する。合格時のみ次を検収者の端末で実行する。署名対象は受け取ったファイルのバイト列そのもの。生成した `review.json.sig` だけを親の当該状態ディレクトリに返す。

```powershell
ssh-keygen -Y sign -f $reviewerPrivateKey -n paddock-review .\review.json
```

親は同じ作業ツリーで、同じ委任票・状態保存先を指定する。各コマンドは検証失敗時に非ゼロで終了する。引き渡し時も `verify` の成功を確認する。

```powershell
$gate = Join-Path $tools 'agent_discipline.py'
foreach ($action in 'approve', 'complete', 'verify') {
    & $python -I -B -X utf8 $gate $action --ticket $ticket --state-dir $state
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
```

| 操作 | 成功に必要な条件 | 遷移 |
|---|---|---|
| `run` | 委任票と起点が有効、起動成功、全対象あり、各必須検査が成功、検査中の変更なし | 新しい `running` → `checked` |
| `approve` | 今回の証拠と現物が一致し、指定検収者の署名が有効 | `checked` → `approved` |
| `complete` | 証拠・署名・現物を再照合 | `approved` → `complete` |
| `verify` | 完了済みの同じ版を再照合 | `complete` のまま |

`state.json` は現在値、`events.jsonl` は履歴。同時実行をロックする。`run` が指定の保存先をロックした時点で前回の承認を切り離す。失敗した実行は `failed` となる。完了・引き渡し時に照合に失敗すると `invalidated` となり、元の内容に戻しても承認は復活しない。変更の検出は各操作時に行う。再検収する場合は同じ専用保存先で `run` からやり直す。強制終了時にロックが残った場合は、親がプロセス停止と記録の保全を確認してからロックを解除する。

## 5. 検査の再現

```powershell
& $python -I -B -m unittest discover -s tests -p 'test_agent*.py' -v
& $python -I -B -m unittest discover -s scripts/video_polish -p 'test_recheck.py' -v
```

一時 Git と試験用鍵で、対象0件、必須欠落、成功記録の再利用、検収後の変更、自己承認、失敗後の別検査成功を拒否する。正常遷移や取得失敗も検査する。[清書の実データでの検査](video-polish.md#スプリンターズs-2026-の保存済み清書を再検査する)は制作機で行う。

[GitHub Actions](../.github/workflows/agent-discipline.yml) は push と PR で試験を行い、main 宛て PR の `freshness` では提出された HEAD が検査時の最新 main を含むことを要求する。検査後に main だけが進んでも、過去の判定は自動で更新されない。マージ直前まで強制する場合は GitHub 側でも最新化と必須チェックの設定が必要。

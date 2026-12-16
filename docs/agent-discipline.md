# PC からの起動と独立検収

[改修ハーネス](change-harness.md)に沿って、委任から検収者への引き渡しまでを PC で検査する。1タスクに専用のセッション、作業ツリー、委任票、状態保存先を割り当てる。ここでの `complete` はその委任分の検収済みを表す。PR の相互レビュー、神の最終検収とマージ、オーナー承認が必要な操作は別に行う。

## 0. 位置付け（2026-12-17、拡張を止めた）

**この仕組みは拡張を止めている。** VM、通信制限、作業者のログイン配布は行わない。既存の試験が環境で割れるものだけを直す。
ゲートを本番で使うと決めたときに、親が追加入力を読み取り専用で渡してハッシュを委任票に固定する案（未追跡の原稿があると `assign` が止まる件）を検討する。

| 区分 | 何をするか | この仕組みとの関係 |
|---|---|---|
| 診断 | `--probe` の委任で、起動・必須検査・`checked` までが動くかを見る | 署名があっても承認できない |
| 通常作業 | ブランチで作業し、コミットして push し、PR にする | **ゲートは必須ではない。** 検収は PR のコミットに対して行い、`review-binding` が検収した SHA と先端の一致を検査する（[ハーネス](change-harness.md#1-担当と引き渡し) 1 節） |
| 独立検収 | 作成に関わっていない担当が提出版を検査する | 提出版を空の作業場所で再実行する（`scripts/rerun_checks.py worktree`）。ゲートの署名は任意の記録 |

ゲートを通らない起動はある。2026-12-16 に確かめた範囲では、絶対パスで起動した Claude Code（`~/.local/bin/claude.exe`）と Codex アプリ（WindowsApps）の 2 経路は PATH の shim を通らない。
`worker-accounts` が無いので、本番の `run` は 0 件。ほかの起動経路は数えていない。

ゲートの `review.json` は未コミットの作業差分（HEAD と差分のダイジェスト）に結び付く。検収の後にその差分をコミットすると HEAD と差分が変わり、`verify` は通らない。
提出版と検収版の結び付けは、通常作業の経路（PR の `検収:` 行と `review-binding`）で行う。ゲートの記録をコミットに結ぶ作り直しは、ゲートを本番で使うと決めたときに行う。

## 1. 権限と入力を分ける

- 親が [委任票](templates/codex-delegation.md) を用意し、同じタスク ID で機械用の JSON を確定する。親が選んだ起動プログラム、JSON、状態保存先を使用する。作業者から送られた「合格」やログは入力にしない。
- 親が Git の設定・管理領域と PATH を管理し、作業者は指定されたコピーで変更を作る。必須検査は親のラッパーが起動する。作業者のコードを実行する検査は作業者と同じ制限下で行う。検査自体を変更する案件では信頼する版の検査を作業ツリー外から起動する。
- 検収者は作成に関わっていない別人を指名する。親が本人と照合した各自の Ed25519 公開鍵を使う。検収者だけが持つ秘密鍵で、実行ごとの検収対象に署名する。秘密鍵を委任票、作業環境、リポジトリに入れない。
- 親の管理領域にラッパー一式、JSON、状態ディレクトリを置き、作業者が変更できないようアカウント・ACL または実行環境を分ける。作業者には親の資格情報を渡さない。この PC では 2 節の Windows 起動経路で分ける。同じ OS 権限ですべてを書き換えられる環境では、別名の鍵を同一人が用意することや台帳全体の巻き戻しまで防げない。個人 PC での動作試験と独立検収の運用は区別する。

## 2. PC の起動設定

### Windows への導入と取り消し

この PC の入口は、ユーザー PATH 上の `codex.exe`、`claude.exe` と親用の `paddock-agent.exe`。[インストーラ](../scripts/install-pc-gate.ps1)が [C# の入口](../scripts/PaddockEntry.cs)をコンパイルし、親専用の `%LOCALAPPDATA%\PaddockSupervisor` に設定と実行プログラムを置く。npm の shim、Claude の本体、利用者のプロファイル、既存プロセスは変更しない。

信頼する版のこの手順を、親の昇格した Windows PowerShell 5.1 で実行する。[Python 3.14](python-env.md)、Git for Windows、標準位置の .NET Framework 4 コンパイラ、Secondary Logon とローカルログオン権が必要。4本の実行ファイルは親が確認した作業ツリー外のものを指定する。初回のみ空の管理領域を作る。既存の領域に一括で ACL を設定し直さない。

```powershell
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'PaddockSupervisor'
if (-not (Test-Path -LiteralPath $base)) {
    $null = New-Item -ItemType Directory -Path $base
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe $base /inheritance:r /grant:r ("*${sid}:(OI)(CI)F") '*S-1-5-18:(OI)(CI)F'
    if ($LASTEXITCODE -ne 0) { throw 'ACL' }
}
$python = (Resolve-Path ..\paddock-venv\Scripts\python.exe).Path
$vendor = "$env:APPDATA\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor"
& .\scripts\install-pc-gate.ps1 -Python $python -Git 'C:\Program Files\Git\cmd\git.exe' `
    -Claude "$HOME\.local\bin\claude.exe" -Codex "$vendor\x86_64-pc-windows-msvc\bin\codex.exe"
```

新しい端末で `where.exe codex`、`where.exe claude`、`Get-Command paddock-agent` の先頭が管理領域の `bin` であることを確認する。古い環境を引き継ぐ端末では再ログインする。戻す場合は `& .\scripts\install-pc-gate.ps1 -Uninstall` で追加したユーザー PATH の項目だけを外す。設定・証拠・鍵の保管先は残る。

[振り分け](../scripts/pc_gate.py)は本体と同じ Git 管理領域を持つ作業ツリーで有効。別案件と単独のヘルプ・版表示は元の CLI に転送する。この案件の委任は非対話型に限る。直接の対話起動、再開、任意の追加オプションは受け付けない。別 clone、製品の絶対パス、GUI、既存の SSH セッションや別の PATH を強制的に差し替える機能はない。親の管理者端末に作業者を入れない。

### 委任と実行

1. 親は最新の `origin/main` を含む、変更のない専用ブランチのルートで作業する。委任票と指示本文をツリー外の管理領域に用意する。登録時に作業ツリー、HEAD、ブランチ、CLI、委任票と本文の SHA-256 を固定する。タスク ID の上書きはできない。
2. 作業者本人に限定したモデル用ログインを親が別に用意する。保管先は管理領域の `worker-accounts\<worker>\codex\auth.json` または `worker-accounts\<worker>\claude\.credentials.json`。親のプロファイル、GitHub・配信権限付きのアカウント、検収用の秘密鍵は使わない。利用するサービスがこの方式を許可しない場合は、専用の端末または VM で本人のログインを維持する。未配置なら実作業を開始しない。
3. 例は Codex 用。Claude Code の場合は `--client claude` にして `claude -p` を実行する。ID は機械用委任票と合わせる。指示本文や秘密は引数に書かない。

```powershell
$base = Join-Path $env:LOCALAPPDATA 'PaddockSupervisor'
$id = 'AD-42'
paddock-agent assign --client codex --ticket "$base\inbox\$id.json" --prompt-file "$base\inbox\$id.txt"
if ($LASTEXITCODE -ne 0) { throw 'assign' }
$env:PADDOCK_TASK = $id
try {
    codex exec
    if ($LASTEXITCODE -ne 0) { throw 'worker or check failed' }
} finally { Remove-Item Env:PADDOCK_TASK }
```

[起動前検査](../scripts/agent-preflight.sh)は main・detached HEAD・fetch 失敗・最新 main を含まないブランチを拒否する。[検収処理](../scripts/agent_discipline.py)は起点の一致も検査する。Codex は `gpt-6.3-astra` と `ultra` を指定する。実効値の確認元も委任票に残す。無認証の動作検査では、専用の診断票で `--prompt-file` の代わりに `--probe` を指定する。CLI のヘルプと必須検査を実行し、`checked` までを確認できる。診断結果は署名があっても承認できない。

### 作業者に渡す権限

[作業コピーの準備](../scripts/pc_isolation.py)と [Windows の起動処理](../scripts/windows_worker.py)は、作業者と各必須検査にそれぞれ異なる一時ローカルユーザーを作る。パスワードはメモリ内だけに置く。通常終了・例外時にはアカウントを削除する。対象 SID、管理者グループに属さないこと、低整合性を起動前と再開前に検査する。専用の非対話デスクトップと Job Object を使い、子孫の終了後に成果物を回収する。ログは親がパイプから書き込む。

- 追跡ファイルと指定した対象だけを作業コピーに入れる。`.git`、親の認証環境、未追跡の依存物、証拠、検収者の署名鍵は渡さない。作業者用のログインは作業者の一時ホームだけに複製する。検査は別のコピーで行う。
- 親は指定された通常ファイルの追加・変更だけを専用作業ツリーに戻す。削除、余分なファイル、リンク、`public`、`.github`、エージェント設定などは対象にできない。検査失敗時には差分が残ることがある。証拠と照合して親が保全する。コミット、マージ、公開の自動実行はない。
- 通信先を制限する仕組みはない。ネットワークを含む隔離が必要なら、専用 VM でモデルの接続先だけを許可し、GitHub と配信先の認証は別端末に置く。親自身の操作や管理者による台帳全体の巻き戻しには、別管理の検収者と追記専用の証拠保管先が必要。
- [汎用 PowerShell 入口](../scripts/start-agent.ps1)や Python の直接起動だけではこの OS 分離は働かない。本番の状態遷移も `paddock-agent` を使う。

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
    {"id": "contracts", "argv": ["C:/Python314/python.exe", "-I", "-B", "scripts/check_contracts.py"]},
    {"id": "discipline", "argv": ["C:/Python314/python.exe", "-I", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_agent*.py"]}
  ]
}
```

- 全項目必須。ID は半角英数字で始め、続きは半角英数字・ピリオド・ハイフン・下線。別名でも鍵本体が同じなら起動できない。必須検査の ID は一意にする。
- `targets` は作業ツリーからの相対パスを `/` 区切りで全件列挙する。出力予定の通常ファイルが対象。空配列、重複、絶対パス、親参照、リンクは受け付けない。生成後に存在しないファイル、空ファイルは不合格。Git 管理外の成果物も必ず列挙する。
- `checks` は1件以上。起動プログラムと各検査の実行ファイルには作業ツリー外の絶対パスを指定する。各コマンドを独立した引数配列にし、検査の失敗を非ゼロで返す。検査には一時ユーザーから実行できる信頼済みの絶対パスを使う。Python では `-I -B` でキャッシュ書き込みを防ぐ。作業コピーには Git 管理領域や `node_modules` がないため、これらが必要な検査は別環境で行う。複数の検査を一つのシェル文字列に連結しない。検査は対象を変更せず、対象件数や内容を自分で検証する。検収者も、親が固定した入力と必須検査が依頼を満たすか確認する。

## 4. 署名と完了

`run` は一意の実行 ID を発行する。起動前検査、作業者、各必須検査について、コマンド、開始・終了時刻（UTC）、終了コード、ログと SHA-256 を `runs/<実行ID>/` に保存する。必須検査がすべて成功すると、委任票、開始時の版、成果物ごとの SHA-256、Git の版と差分、検査記録を結んだ `review.json` ができる。

検収者は今回の実行 ID と親の委任票を照合し、成果物、差分、各検査の内容と実ログを独立に確認する。合格時のみ次を検収者の端末で実行する。署名対象は受け取ったファイルのバイト列そのもの。生成した `review.json.sig` だけを親の当該状態ディレクトリに返す。

```powershell
ssh-keygen -Y sign -f $reviewerPrivateKey -n paddock-review .\review.json
```

親は同じ作業ツリーで、今回の `%LOCALAPPDATA%\PaddockSupervisor\tasks\<ID>\state\` に署名を受け取る。委任票と同じ ID を指定する。実行ファイル・起動コード・本文・委任票のハッシュも再照合する。各コマンドは検証失敗時に非ゼロで終了する。引き渡し時も `verify` の成功を確認する。

```powershell
foreach ($action in 'approve', 'complete', 'verify') {
    paddock-agent $action $id
    if ($LASTEXITCODE -ne 0) { throw $action }
}
```

| 操作 | 成功に必要な条件 | 遷移 |
|---|---|---|
| `run` | 委任票と起点が有効、起動成功、全対象あり、各必須検査が成功、検査中の変更なし | 新しい `running` → `checked` |
| `approve` | 今回の証拠と現物が一致し、指定検収者の署名が有効 | `checked` → `approved` |
| `complete` | 証拠・署名・現物を再照合 | `approved` → `complete` |
| `verify` | 完了済みの同じ版を再照合 | `complete` のまま |

作業ツリー単位の `locks` と保存先単位の `.lock` がある。`state.json` は現在値、`events.jsonl` は履歴。同時実行をロックする。`run` が指定の保存先をロックした時点で前回の承認を切り離す。失敗した実行は `failed` となる。完了・引き渡し時に照合に失敗すると `invalidated` となり、元の内容に戻しても承認は復活しない。変更の検出は各操作時に行う。再検収する場合は同じ専用保存先で `run` からやり直す。強制終了時にロックが残った場合は、親がプロセス停止と記録の保全を確認してからロックを解除する。異常終了時には残った一時ユーザーと `box-` から始まる作業コピーも今回の実行分か照合して処理する。

## 5. 検査の再現

```powershell
& $python -I -B -X utf8 scripts/check_pc_isolation.py
& $python -I -B -m unittest discover -s tests -p 'test_agent*.py' -v
& $python -I -B -m unittest discover -s scripts/video_polish -p 'test_recheck.py' -v
```

単体試験は PowerShell からも Git Bash からも実行できる。Git Bash では `git` が `mingw64\bin\git.exe` に解決されるので、`sh.exe`・`bash.exe`・`ssh-keygen.exe` は同じ関数（`agent_discipline.git_root`）で Git の導入先から探す。`cmd` と `mingw64\bin` の両方の配置を試験している。

1 本目は導入済み PC で実行する。[実機検査](../scripts/check_pc_isolation.py)は保護先を変更せず、既存ファイルやディレクトリへの書き込み・削除・権限変更・所有者変更の要求がすべて拒否されることを調べる。作業コピーの新規・既存ファイルへの書き込みと子孫プロセスの終了も検査する。

単体試験は一時 Git と試験用鍵で、対象0件、必須欠落、成功記録の再利用、検収後の変更、自己承認、失敗後の別検査成功を拒否する。正常遷移や取得失敗も検査する。[清書の実データでの検査](video-polish.md#スプリンターズs-2026-の保存済み清書を再検査する)は制作機で行う。

## 6. GitHub の main 保護

[GitHub Actions](../.github/workflows/agent-discipline.yml) は push と PR で試験を行い、main 宛て PR の `freshness` では提出された HEAD が検査時の最新 main を含むことを要求する。検査後に main だけが進んでも、過去の判定は自動で更新されない。マージ直前まで強制する場合は GitHub 側でも最新化と必須チェックの設定が必要。
製品の検査は [ci](../.github/workflows/ci.yml) の `product-ci`、検収した版の照合は [review-binding](../.github/workflows/review-binding.yml) の `review-binding` が出す。

管理者はリポジトリの管理権限があるアカウントで GitHub CLI にログインした端末から実行する。権限がない場合、オーナーに GitHub のリポジトリ管理者または Rulesets の管理ができる担当を割り当ててもらう。このスクリプトは `permissions.admin` を確認する。認証の値をコマンド引数・ログ・チャットに書かない。

```powershell
gh auth login --hostname github.com --web
if ($LASTEXITCODE -ne 0) { throw 'gh login' }
& $python -I -B -X utf8 scripts/protect_main.py
if ($LASTEXITCODE -ne 0) { throw 'inspection' }
& $python -I -B -X utf8 scripts/protect_main.py --apply
if ($LASTEXITCODE -ne 0) { throw 'protection' }
```

[設定スクリプト](../scripts/protect_main.py)は GitHub CLI 標準配置を使用する。`refs/heads/main` だけを対象にした有効な branch ruleset を 3 つ扱う。バイパスはどれも空で、必須の検査はどれも GitHub Actions 発行・最新化を要求（strict）。

| ruleset | ワークフロー | 必須の検査 | ほかの規則 |
|---|---|---|---|
| `agent-discipline-main`（導入済み。内容は変えない） | `agent-discipline.yml` | `tests`・`freshness` | 削除・強制 push の禁止、PR 経由 |
| `product-ci-main` | `ci.yml` | `product-ci` | なし |
| `review-binding-main` | `review-binding.yml` | `review-binding` | なし |

点検では、ruleset ごとに必須検査が main の先端に 1 件ずつあり、発行元が GitHub Actions で、そのワークフローの main への push の同じ実行に属することを照合する。PR でだけ動く検査（`freshness`・`review-binding`）は push では skipped になる。
同名の既存 ruleset は設定と main の実効ルールを先にすべて照合する。必須承認が 0 件のときは、[GitHub の仕様](https://docs.github.com/en/rest/repos/rules?apiVersion=2026-03-10)上、`require_extra_approval_for_unattributed_changes` が `true` でも追加承認は不要なので、`false`・省略と同じ扱いにする。
保護内容が異なる場合や同等と確認できない場合は作成前に停止する。`--apply` は不足分だけを新規作成し、対象 ID と main の実効ルールを読み返す。既存ルールは削除・上書きしない。
`product-ci` と `review-binding` が main の push で一度動いてから（この変更のマージ後）実行する。適用後、製品の検査だけが落ちる試験 PR と、`検収:` 行が古い試験 PR を作り、どちらもマージが止まることを確かめて完了とする。
管理者による取り消しは Settings → Rules → Rulesets で作成した ID と対象を確認し、そのルールだけを無効にする。

GitHub の承認数と CODEOWNERS は必須にしない（承認者のアカウントを分けることは求めない。2026-12-16 オーナー決定）。GitHub は同一アプリが発行した同名の検査を区別できず、PC の署名済み検収もこのルールでは照合しない。マージ担当は該当 PR の実行元、最新コミット、`検収:` 行と相互レビューの証拠を確認する。

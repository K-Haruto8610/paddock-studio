# ローカル実行手順（Issue #3〜#6）

GitHub Issue #3〜#6（管理者 Opus への指示）を、オーナーの PC（Windows、ローカルの mykeibadb）で実行できるところまで具体化した手順書。
Issue 本文が上位の指示で、この手順書はその実行の細目。両者が食い違ったら Issue を優先し、食い違いを Issue に報告する。

| Issue | 手順書 | 要点 | DB | ネット | 映像 |
|---|---|---|---|---|---|
| #3 | [issue-03-official-laps.md](issue-03-official-laps.md) | JRA 公式「各馬ラップタイム」PDF → 照合済み JSON、公開済み予想との比較 | 読む | JRA | — |
| #4 | [issue-04-pace-response.md](issue-04-pace-response.md) | GⅠ ラップの蓄積とレース間の表（判定は保留） | 読む | JRA | — |
| #5 | [issue-05-broadcast-schematic.md](issue-05-broadcast-schematic.md) | 放送映像の模式図 → 各馬ラップ（まず JC・CC で精度検証） | 読む | — | 必要 |
| #6 | [issue-06-external-data.md](issue-06-external-data.md) | 調教・クッション値・気象・コース標高の取得と一覧化 | 読む | JRA・気象庁 | — |

着手順の推奨：#3 → #4（#3 の経路を使う）→ #6 の 2〜4（独立、並行可）→ #6 の 1（mykeiba 側の確認が要る）→ #5（映像の用意が要る）。

---

## 0. 共通の準備（初回だけ）

### 0.1 前提

- OS：Windows 10/11（`.env.example` の `KEIBA_SOURCE=C:/...` と `.mcp.json` の `cmd` に合わせる）。コマンドは PowerShell で書く
- Python：3.14（`requirements.txt` の検証環境）。`py -3.14` で起動できること
- Node：22.13 以上（`npm run test:ci` に必要。この手順の作業自体は Python だけ）
- mykeibadb（MySQL）がローカルで動いていて、`KEIBA_SOURCE` の mykeiba 設定で接続できること
- GitHub CLI `gh`（Issue への報告に使う。ブラウザーで書いてもよい）

### 0.2 ブランチ

v4 のコード（`scripts/v4/`）は `main` に入っておらず `exp/v4-c-simulator` にある。`main` には公開用の 2 コミット
（チャンピオンズC の v4 公開）が先行している。各作業は `exp/v4-c-simulator` から切り、`main` の公開データを取り込んでから始める。

```powershell
git fetch origin
git switch -c exp/laps-official origin/exp/v4-c-simulator     # Issue #3・#4
git merge --no-edit origin/main                                 # public/data の公開済み予想（比較の相手）をそろえる
# Issue #5 は exp/laps-broadcast、Issue #6 は exp/external-data を同じ要領で切る
```

`origin/main` の取り込みで、この手順書と `requirements-runbooks.txt`・`.gitignore` の `/.venv/` も入る（この手順書の PR が
`main` に入っている前提。入る前なら `origin/claude/project-thread-xxcngh` も同様に merge する）。
ブランチ名は上の 3 本を推奨（`exp/` の慣例に合わせる）。`main` へは直接 push しない。報告と同時に PR を作るかはオーナー判断。

### 0.3 Python 環境

リポジトリ直下に仮想環境を作る（`/.venv/` は `.gitignore` に追加済み）。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -r requirements.txt
python -m pip install -r requirements-runbooks.txt   # 下の 0.4
```

### 0.4 追加の依存（`requirements-runbooks.txt`、このコミットで追加済み）

既存の `requirements.txt` は v2.0 の生成経路の版固定なので触らない。今回の作業用は別ファイル `requirements-runbooks.txt`
（pdfplumber・pypdfium2・opencv-python・pyarrow。2026-12-08 時点の最新で固定、opencv は `vision/requirements.txt` と同じ版）。
Python 3.14 用の wheel が無くて入らないものがあれば、入る版に下げてファイルを直し、報告に書く。

### 0.5 環境変数（PowerShell の例。毎回、または `$PROFILE` に書く）

```powershell
$env:KEIBA_SOURCE = "C:/path/to/keiba-yosou/mykeiba"   # 既存どおり。認証情報はリポジトリに置かない
$env:BROADCAST_VIDEO_DIR = "D:/paddock-video/broadcast" # #5 の放送映像の置き場（リポジトリの外）
```

スクリプトは既存の慣例どおり `python -I scripts/...` で起動する（`-I` は `PYTHON*` 環境変数とカレントのモジュールを
読まない。`KEIBA_SOURCE` は普通の環境変数なので効く）。

### 0.6 動作確認（作業前に 1 回）

```powershell
python -I scripts/v4/check_columns.py     # DB に読める（SELECT/SHOW のみ）。outputs/v4/columns.json を出す
npm run test:ci                            # 既存の静的検査が通る状態から始める
```

---

## 1. 置き場所の取り決め（全 Issue 共通）

| 置き場所 | 中身 | git |
|---|---|---|
| `data/laps/official/<RACE_CODE>.json` | #3 公式 PDF から起こした各馬ラップ | 管理する |
| `data/laps/official/index.json` | 取り込み済みレースの一覧（#4 の「一覧を保つ」） | 管理する |
| `data/laps/broadcast/<RACE_CODE>.json` | #5 映像からの測定値（公式と混ぜない） | 管理する |
| `data/external/<項目>/` | #6 のレース単位の小さな表（クッション値・気象・標高） | 管理する |
| `docs/laps/` | #3 の比較、#4 のレース間の表と記述、#5 の精度報告 | 管理する |
| `docs/external-data/README.md` | #6 の一覧（何を・いつ・どこから・何件） | 管理する |
| `outputs/laps/`、`outputs/external/`、`outputs/jra_cache/` | 元 PDF・ページのキャッシュ、映像のフレーム、大きい中間物 | 管理しない（`/outputs/` は ignore 済み） |
| `scripts/laps/`、`scripts/broadcast/`、`scripts/external/` | 今回の取り込み・測定スクリプト | 管理する |

レース ID は DB の `RACE_CODE`（16 桁 = 年月日 8 + 場 2 + 回 2 + 日 2 + R 2。例：ジャパンC `2026112905050812`、
チャンピオンズC `2026120607040211`）。GⅠ の `RACE_CODE` は `data/g1_races.json` と DB の `race_shosai` で引く。

## 2. 規律（全 Issue 共通。Issue 本文の規律の再掲と、その検査方法）

1. **触らない**：`public/data/`、`models/`、`scripts/build_forecasts.py`・`scripts/pace_model.py`・`scripts/export_replays.py`・
   `scripts/v4/` の既存ファイル、`app/`。読むのはよい（比較のために `public/data/pace_forecasts.json` を読む）
2. **ラップ・映像測定・取得データを特徴量にしない**：今回の作業ではどのモデルにも入れない
3. **漏れの検査**：コミット前に毎回、次の 2 つが空であることを確認し、報告に「漏れ検査：空」と書く
   ```powershell
   git grep -n -E "data/laps|data/external|outputs/external" -- scripts/build_forecasts.py scripts/pace_model.py scripts/export_replays.py scripts/v4 app
   git diff --name-only origin/exp/v4-c-simulator...HEAD -- public/data models app scripts/v4 scripts/build_forecasts.py scripts/pace_model.py
   ```
   2 つ目は `main` を取り込んだ分（`public/data` の 2 ファイル）だけが出るはず。それ以外が出たら戻す
4. **DB は読み取り専用**：`SELECT` と `SHOW` だけ。調教データの取り込み（#6-1）は mykeiba 本体の機能でオーナーが行い、
   このリポジトリのスクリプトからは書き込まない
5. **ネットへの配慮**：JRA・気象庁へのアクセスは `scripts/jra_client.py` と同じ作法（一般的な UA、2.5 秒以上の間隔、
   `outputs/jra_cache/` にキャッシュして再取得しない）。気象庁にも同じクライアントを使う（ラベルで分ける）
6. **黙って直さない**：照合のずれ・欠損・読み取り失敗は値を補正せず、そのまま記録して報告に書く

## 3. 報告のしかた

- 各 Issue にコメントで報告する（#6 は項目ごとに別コメント）。冒頭に「ブランチ・コミット・実行日時（JST）・実行したコマンド」
- 数字は表で。ファイルはリポジトリ内のパスで示す
- `gh` で書く場合：`gh issue comment 3 --body-file docs/laps/issue-03-report.md`
- オーナー判断が要る点は最後に「判断事項」として箇条書きにし、判断が出るまで先に進まない

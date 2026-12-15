# ローカル実行手順（残作業、2026-12-09 時点）

> **記録。作業の指示としては読まない。** 2026-12-09 時点の手順書。ブランチ・環境・優先順は古い。現行の決まりは `AGENTS.md` の「0. どの文書に従うか」から引く。

オーナーの PC（Windows・ローカルの mykeibadb）で進める残作業の手順書。**作業の正本はオーナー手元の `AGENT_TASKS.md`**
で、この手順書はその実行の細目と判断待ちの点をリポジトリに残すためのもの。食い違ったら Issue 本文 → `AGENT_TASKS.md` →
この手順書の順に優先し、食い違いを Issue に報告する。

## 状況（`exp/agent-tasks-1209` f237d40 の報告書から）

| Issue | 状態 | 成果物 |
|---|---|---|
| #3 公式各馬ラップ | **完了**（JC・CC、照合のずれ 0） | `scripts/laps/official.py`、`data/laps-official/`、`docs/laps-official/T1-report-2026-12-09.md` |
| #4 ペース応答 | **蓄積中**（2 レース、判定保留） | `scripts/laps/pace_response.py`、`docs/laps-official/pace-response-table.md` |
| #9 調教シグナル（#6 項目1 の後継） | **完了：信号なし** | `docs/training-signal-t2.md` |
| #6 項目2 クッション値 | **完了**（2020-09-11〜） | `data/external/jra-cushion/` |
| #6 項目3 気象 | **完了**（時別値、2020-01〜2026-12-06） | `data/external/jma-weather/` |
| #6 項目5 テキスト | **完了**（論点のみ） | `docs/external-data-t5.md` |
| #6 項目4 標高 | 断面図は全 10 場取得、**数値化が判断待ち** | `references/jra/<場>/` |
| #5 模式図ラップ | 未着手 | — |
| #10 隊列長の凝集項 | 未着手 | — |
| #11 What-If | 未着手（段階2 は #10 の後） | — |

**注意**：Issue #6 の 12/10 付けコメントは「残り：項目2・4・5」としているが、上のとおり項目2・5 は報告済みで、残りは項目4 の数値化だけ。
`AGENT_TASKS.md` の状態表をこれに合わせること。

## 残作業の手順書

| 手順書 | 対象 | オーナー決定（2026-12-09）・未決 |
|---|---|---|
| [issue-04-laps-accumulate.md](../../runbooks/issue-04-laps-accumulate.md) | #4 の蓄積（12/13 阪神JF から GⅠ ごと） | 崩れの規則は 2 つを並べ続ける |
| [issue-05-broadcast-schematic.md](issue-05-broadcast-schematic.md) | #5 模式図 → 各馬ラップ（まず JC・CC で精度検証） | 精度の基準・過去走の範囲・止める条件は決定。**映像の用意の時期は未決** |
| [issue-06-elevation.md](issue-06-elevation.md) | #6 項目4 標高の数値化 | `app/courseData.ts` を書かない別スクリプトで進める（決定） |
| [issue-10-cohesion.md](issue-10-cohesion.md) | #10 隊列長：診断 → 凝集項 | 診断の分岐・較正窓・被覆率の境界（決定） |
| [issue-11-what-if.md](issue-11-what-if.md) | #11 What-If 条件付き分布 | 公開データは別ブランチのみ・フィルタは OR（決定） |

推奨の順：#4（12/14 夜に阪神JF）と #6 項目4 は短い。#10 段階1（診断）→ #11 段階1（ブラウザ側、#10 と並行可）→ #10 段階2 → #11 段階2。
#5 は映像がそろい次第。

2026-12-09 に洗い出した不明点は、オーナーが「判断を採用」として決定した（各手順書の「決定事項」）。決定事項は確定として扱い、
変えるときは Issue で起案する。未決は #5 の映像の用意の時期だけ。

---

## 0. 共通の準備

### 0.1 前提

- Windows 10/11、PowerShell。Python 3.14（`py -3.14`）、Node 22.13 以上
- mykeibadb がローカルで動き、`KEIBA_SOURCE` の mykeiba 設定で接続できること（`.env.example`）
- v4 の中間物（`outputs/v4/`・`outputs/v4/c/`・`outputs/v3/`）がオーナーの PC にあること（git 外。#10・#11 が読む）

### 0.2 ブランチ

これまでの成果は `exp/agent-tasks-1209`（`exp/v4-c-simulator` の上、`main` の公開 2 コミットは未取り込み）。残作業はここから切る。

```powershell
git fetch origin
git switch -c exp/<作業名> origin/exp/agent-tasks-1209
git merge --no-edit origin/main     # public/data の公開値（比較の相手）と、この手順書をそろえる
```

作業名の例：`exp/laps-broadcast`（#5）、`exp/elevation`（#6-4）、`exp/v4-cohesion`（#10）、`exp/v4-what-if`（#11）。
#4 の蓄積は短いので `exp/agent-tasks-1209` に直接積んでもよい。`main` へは直接 push しない。

### 0.3 Python 環境

```powershell
py -3.14 -m venv .venv          # /.venv/ は .gitignore 済み
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-runbooks.txt
$env:KEIBA_SOURCE = "C:/path/to/keiba-yosou/mykeiba"
```

スクリプトは既存の慣例どおり `python -I scripts/...` で起動する。

### 0.4 動作確認

```powershell
python -I scripts/v4/check_columns.py      # DB に読める（SELECT/SHOW のみ）
npm run test:ci                             # 注：main（ad59fe3）で check_passing.mjs が既に失敗している（PR #8 のコメント）
```

## 1. 規律（全作業共通）

1. **触らない**（Issue で明示されない限り）：`public/data/`、`models/`、v2.0 の生成経路、`app/`。#10 は `scripts/v4/` の診断・較正を、
   #11 は `scripts/v4/`・`app/` を変える Issue なので、変えてよい範囲はそれぞれの手順書に書く
2. **ラップ・映像測定・外部データを特徴量にしない**。漏れの検査（毎コミット前、空であること）：
   ```powershell
   git grep -n -E "laps-official|laps-broadcast|data/external" -- scripts/build_forecasts.py scripts/pace_model.py scripts/export_replays.py scripts/v4 app
   ```
3. **DB は読み取り専用**（SELECT・SHOW だけ）
4. **ネット**：`scripts/jra_client.py` と同じ作法（2.5 秒以上の間隔、キャッシュ）
5. **黙って直さない**：ずれ・欠損・読み取り失敗は記録して報告

## 2. 報告

- 各 Issue にコメント。冒頭に「ブランチ・コミット・実行日時（JST）・コマンド」
- `AGENT_TASKS.md` の状態表も同時に更新する
- 新たに判断が要る点は最後に「判断事項」として箇条書きにし、判断が出るまでその先に進まない

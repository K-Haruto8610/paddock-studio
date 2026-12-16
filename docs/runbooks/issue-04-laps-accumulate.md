# Issue #4 手順：各馬ラップの蓄積（GⅠ ごと）

前提：`AGENTS.md`、Python の環境は [python-env.md](../python-env.md)（`KEIBA_SOURCE` の設定が要る）。経路は #3 で完成済み（`scripts/laps/official.py`、`scripts/laps/pace_response.py`）。
判定（信号あり/なし）はしない。表と記述を積むだけ。

## 予定

公表は前例でレース翌日の 23 時ごろ（JST）。対象は 2026 年の残りの GⅠ（`data/g1_races.json` の順）：
12/13 阪神JF（阪神 芝1600m、8 区間）→ 12/20 朝日杯FS → 有馬記念（中山 芝2500m、端数区間あり）→ ホープフルS。日付と RACE_CODE は
DB と `data/g1_races.json` で確かめる。

## 1 レースごとの手順

```powershell
git switch -c data/laps-<日付> origin/main
python -I scripts/laps/official.py ingest <RACE_CODE>        # PDF 取得 → 字形で読む → 照合 → data/laps-official/<RACE_CODE>.json、index.json
python -I scripts/laps/pace_response.py                       # docs/laps-official/pace-response-*.md / csv を全レースで作り直す
```

- DB にそのレースの結果が入ってから行う（照合に DB の着順・走破・上がり3F・LAP_TIME を使う）。入っていなければ `fetch` だけ先にして、
  `read` は DB の更新後に
- **字形表は JC・CC の 2 レース分だけ**。`read` の出力で `verification.issues` や曖昧な字形の件数が 0 でなければ、値を直さずに
  そのまま残し、報告に件数と該当セルを書く。誤読が字形不足によるものなら、照合済みのセルを足して `train` を作り直すかは判断事項
- **有馬記念（2500m）**：最初の区間が 100m の端数になる想定だが、実物の PDF で未確認（T1 報告）。`segments_200m_sec[0]` が端数区間か、
  区間数が `ceil(2500/200) = 13` か、`pace_response.py` の 600〜1200m・0〜400m の補間が正しく効くかを最初に確かめる

取り込んだ JSON と索引は作業ブランチにコミットして push する（オーナーへの確認は要らない。`AGENTS.md` 3 節）。作業表に「取り込み済み」と書くときは `成果物：` に JSON のパスを添える（索引に無ければ CI が止める）。

## 報告

- 照合の結果（頭数・区間数・区間合計・上がり3F・DB との一致、問題の件数）
- `pace-response-table.md` の、そのレースと同じ条件のまとまりの行
- 出だし最速の馬の終盤、崩れた馬
- 末尾に「判定：保留（同条件 n レース）」

## 決定事項（オーナー、2026-12-09）

- **崩れの規則は 2 つを並べ続ける**（終盤 600m が中央値 +1.5 秒以上／最終 200m が中央値 +1.0 秒以上）。定義は 2026-12-09 に固定済みで、
  レースが増えても変えない。主副は決めない
- 同条件が 3 レース以上になったら、判定に進むかをオーナーに諮る（諮るだけ）

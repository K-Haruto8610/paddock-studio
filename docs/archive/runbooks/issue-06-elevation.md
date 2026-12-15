# Issue #6 項目4 手順：コース標高の数値化（未数値化 15 本）

> **記録。作業の指示としては読まない。** #6 項目4 の手順書（完了）。現行の決まりは `AGENTS.md` の「0. どの文書に従うか」から引く。

前提：[README.md](README.md) の 0〜2。断面図の画像は全 10 場そろっている（`references/jra/<場>/`、T5 報告）。ブランチは `exp/elevation`。
一度きりの作業。

## 決定事項（オーナー、2026-12-09）

- **`app/courseData.ts` には書かない。** 既存の `scripts/digitize_jra_courses.py` は実行しない（`app/courseData.ts` と
  `public/courses/*.png` を書き換えるため）
- 読み取りは既存の関数を**別スクリプトから呼び**、出力は `data/external/elevation/` にだけ書く
- `scripts/v4/elevation.py` に新しいデータを読ませるか（v4 の経路を変えるか）は別途の判断。この作業ではしない

## 対象（15 本）

| 場 | 本数 | 図 |
|---|---|---|
| 札幌・函館・福島・小倉 | 各 芝・ダート（8） | `pic_course_shiba.gif`・`pic_course_durt.gif` |
| 新潟 | 内・外・ダート（3）＋直線（1） | `pic_course_shiba_in.gif`・`_out.gif`・`pic_course_durt.gif`・`pic_course_shiba_straight.gif` |
| 中山・京都・阪神 | ダート（3） | `pic_course_durt.gif` |

## 手順（`scripts/external/digitize_elevation.py`）

```powershell
python -I scripts/external/digitize_elevation.py --list        # 対象と設定の一覧
python -I scripts/external/digitize_elevation.py               # 全部読む → data/external/elevation/
```

1. **設定表**（スクリプト内の `PROFILES`、既存と同じ形）：1 本ごとに `file`、`lap`（1 周の距離 m）、`top`・`bottom`（図枠の上下の目盛りの値 m）、
   `goal`（図でゴールが左右どちらか）、必要なら `frameY`
   - `lap` は JRA コース案内の「1 周距離」（芝はコースごと、ダートも別）。出典の URL を設定の横にコメントで書く
   - `top`・`bottom` は図の目盛りを目で読む。`goal` は図の「ゴール」の位置
   - 新潟の直線（1000m）は周回でないので `lap` = 1000 とし、`kind = 'straight'` で別扱い
2. **読み取り**：`import digitize_jra_courses as dj` し、`dj.PUBLIC` と `dj.DEBUG` を `outputs/external/elevation/` の下に差し替えてから
   `dj.digitize_profile(venue, kind, cfg)` を呼ぶ（`digitize_profile` は切り抜き画像を `PUBLIC` に書くため、差し替えないと
   `public/courses/` が増える）。`dj.main()` は呼ばない
3. **出力**
   - `data/external/elevation/<場>_<kind>.json`：`{"venue_code", "venue", "kind", "lap_m", "source_file", "source_url", "retrieved_at",
     "points": [[残り距離 m, 相対高さ m], ...]}`。`points` は `app/courseData.ts` の `profiles` と同じ向き・単位（ゴール = 0）
   - `data/external/elevation/availability.csv`：場 × 芝ダ × 内外ごとに `in_app`（courseData.ts にある）／`external`（このフォルダにある）／
     `missing`／`straight`
   - `data/external/README.md` に節を足す（出典・取得日・本数・観測の時点：コース形状なのでいつでも使える）

## 検査

```powershell
python -I scripts/external/digitize_elevation.py --check
```

- **高低差**：読み取った最高点 − 最低点が、JRA コース案内の「高低差」の数値と一致するか（差 ≤ 0.3m を目安に、外れは列挙）
- **1 周の閉じ**：周回コースで、残り 0m と残り `lap` の高さが一致するか
- **既存との整合**：中京ダート（既存の `app/courseData.ts` にある）を同じスクリプトで読み直し、既存の折れ線と一致するか（手順の再現の確認）
- **目視**：`outputs/external/elevation/<場>-<kind>-profile.png`（読み取った線を図に重ねたもの）を全 15 本見る
- 漏れ検査（README 1-2）と、`git diff --stat` に `app/`・`public/` が出ないこと

## 報告（Issue #6 に項目4 として 1 コメント）

数値化した本数、検査の結果（高低差の表、外れ）、`availability.csv` の要約、判断事項（`scripts/v4/elevation.py` に読ませるか）。
`AGENT_TASKS.md` の「質問・障害 2」を解決済みにする。

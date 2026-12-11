# data/laps-broadcast — 放送映像の模式図から測った各馬の 200m 通過（AGENT_TASKS T4 / Issue #5）

**映像からの測定値で、公式ラップ（`data/laps-official/`）とは出典が別。混ぜないこと。**

**ラップはレース結果である。** そのレース自身の特徴量・`public/data`・予想の生成経路に入れないこと。
このフォルダはどの生成経路からも読まれていない（2026-12-10 確認）。

- `races.json`：台帳（`scripts/broadcast/race_index.py` が DB から作る。手順3 で映像のある過去走も入る）。レース名・コース・距離・頭数・先頭のハロン（DB の LAP_TIME）・
  馬番ごとの馬名・枠・着順・角の順位・映像の URL。先頭のハロンは標識の名前付け、着順と角の順位は確認の表だけに使う
- `past-runs.json`：手順3 の台帳（`scripts/broadcast/past_runs.py index` が DB と JRA 公式 YouTube の一覧から作る）。対象の馬
  （`jf2026` = 12/13 阪神JF の 18 頭、`gi2026` = 2026 年 GⅠ の出走馬）ごとの 2025 年以降の JRA の走り（日付順）と、レースごとの映像の有無・状態
  （`todo` = 重賞で映像あり、`no_video` = 公式 YouTube に無い、`listed_video` = リステッドで映像あり、`measured_step2`）。
  **予想に使うときは対象レースより前の日付の走りだけ**
- `youtube-race-videos.tsv`：JRA 公式 YouTube のレース映像の一覧（2025 年以降、題が「<年>年 <レース>（<格>） | <勝ち馬> | JRA公式」のもの、2026-12-11 取得）
- `<RACE_CODE>.json`：1 レースの測定値。2026 年の GⅠ 20 レース（手順1 の JC・CC と手順2 の 18 レース）と、手順3 の過去走（`step3.py`、映像は測った後に消す。SHA-256 は JSON に残る）
  - `source: "broadcast_schematic"`、`source_video`（ファイル名・SHA-256・解像度・fps・長さ）、`source_video_url`、
    `layout_version`・`layout_variant`（`standard` = 左回りの東京・中京、`mirrored` = 右回りの中山・阪神・京都で画面が左右反転）
  - `method: "marker_line_crossing"`、`t0`（映像時刻での発走、時計の切り替わりから）、`posts_from_start_m`、
    `horses[]`（`number`・`passing_sec`（発走からの通過時刻、表示の遅れ約 1.3 秒を含む）・`segments_200m_sec`・`flags`）、`gaps`、`read_rate`
  - `segments_200m_sec[0]`（発走 → 最初の標識）は表示の遅れを含むので null。最後（ゴール）の区間も null（模式図がゴール前に消える）
  - 欠け（`gaps[].reason`）：`thin_early_post`（発走から 400m までの標識で半数未満しか測れない → 全馬 null）、
    `rear_pinned`（窓の後端に張り付いた馬）、`no_crossing`、`no_marker_track`。最後尾側が系統的に欠ける
- 走破タイム・上がり 3F・公式ハロンは入れていない

```powershell
python -I scripts/broadcast/race_index.py                                     # 台帳（DB）
py -3.10 -I scripts/broadcast/schematic.py clock <RACE_CODE>                  # 以下は cv2 のある 3.10 で
py -3.10 -I scripts/broadcast/schematic.py templates <JC/CC>                  # 手ラベルの字形（JC・CC だけ）
py -3.10 -I scripts/broadcast/schematic.py templates-ref <RACE_CODE>          # それ以外：JC・CC の字形を枠色で流用
py -3.10 -I scripts/broadcast/schematic.py track <RACE_CODE>
py -3.10 -I scripts/broadcast/schematic.py laps <RACE_CODE>
py -3.10 -I scripts/broadcast/schematic.py summary <RACE_CODE> ...            # 確認表 docs/laps-broadcast/step2-tables.md
py -3.10 -I scripts/broadcast/schematic.py evaluate <JC> <CC> --out ...       # 公式ラップとの照合（JC・CC）
python -I scripts/broadcast/past_runs.py index <yt-dlp の一覧.txt>              # 手順3 の台帳（DB）→ race_index.py をもう一度
python -I scripts/broadcast/past_runs.py report                                  # JF 優先分の映像の無いレースの一覧
py -3.10 -I scripts/broadcast/step3.py run --priority jf2026|gi2026 [--jobs N]   # 取得 → 測定 → 映像を消す（$env:YTDLP に yt-dlp）
```

映像は `$env:BROADCAST_VIDEO_DIR`（既定はリポジトリの隣の `broadcast-videos/`）に `<RACE_CODE>.mp4`。映像・フレームはコミットしない。

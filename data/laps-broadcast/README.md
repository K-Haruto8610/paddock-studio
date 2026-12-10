# data/laps-broadcast — 放送映像の模式図から測った各馬の 200m 通過（AGENT_TASKS T4 / Issue #5）

**映像からの測定値で、公式ラップ（`data/laps-official/`）とは出典が別。混ぜないこと。**

**ラップはレース結果である。** そのレース自身の特徴量・`public/data`・予想の生成経路に入れないこと。
このフォルダはどの生成経路からも読まれていない（2026-12-10 確認）。

- 現状は手順1（JC・CC の検証）の 2 ファイルだけ。検証の結果は `docs/laps-broadcast/validation.md`（基準に届かず止めている）
- `<RACE_CODE>.json`：`source: "broadcast_schematic"`、`source_video`（ファイル名・SHA-256・解像度・fps・長さ）、`layout_version`、
  `method: "marker_line_crossing"`、`t0`（映像時刻での発走、時計の切り替わりから）、`posts_from_start_m`、
  `horses[]`（`number`・`passing_sec`（発走からの通過時刻、表示の遅れ約 1.3 秒を含む）・`segments_200m_sec`・`flags`）、`gaps`、`read_rate`
- `segments_200m_sec[0]`（発走 → 最初の標識）は表示の遅れをそのまま含むので使えない。最後（ゴール）の区間は常に null（模式図がゴール前に消える）
- 走破タイム・上がり 3F・公式ハロンは入れていない

```
py -3.10 -I scripts/broadcast/schematic.py clock|templates|track|lines|assign|laps <RACE_CODE>
py -3.10 -I scripts/broadcast/schematic.py evaluate <RACE_CODE> ...
```

映像は `$env:BROADCAST_VIDEO_DIR`（既定はリポジトリの隣の `broadcast-videos/`）に `<RACE_CODE>.mp4`。映像・フレームはコミットしない。

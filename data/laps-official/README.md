# data/laps-official — JRA 各馬ラップ（公式 PDF からの取り込み）

JRA『各馬ラップタイムデータ』（GⅠ、2026-11-29 ジャパンC以降、翌日公表）の PDF を `scripts/laps/official.py` で読んだ構造化 JSON。

**ラップはレース結果である。** そのレース自身の特徴量・`public/data`・予想の生成経路に入れないこと。
このフォルダはどの生成経路からも読まれていない（2026-12-09 確認）。後のレースの学習や figure の入力に使うかは別途の判断事項。

- `<RACE_CODE>.json`：1 レース 1 ファイル。`index.json`：取り込んだレースの一覧（T3 の蓄積の台帳）
- 形式：`race`・`date`・`course`・`going`・`source_pdf`（URL）・`source_pdf_sha256`・`official_leader_splits_200m`（公式ハロン）・
  `horses[]`（`finish`・`number`・`horse`・`horse_id`・`foreign`・`segments_200m_sec`・`total_time`・`first_3f_sec`・`pass_1000m`・
  `last_4f_sec`・`last_3f_sec`・`last_2f_sec`・`top_speed_first_half_kmh`・`top_speed_second_half_kmh`）・`verification`
- 公式記録は走破タイム・上がり3F・ハロンタイム。その他の区間・最高速度はトラッキングに基づく参考値（PDF の注記）
- 馬名・`horse_id`・`foreign`（TOZAI_SHOZOKU_CODE = 4）は DB の馬番から付けた。数値は PDF 画像から読んだ
- `verification.issues` が空でないファイルは、ずれをそのまま残してある（黙って直さない）

## 取り込み

```
python -I scripts/laps/official.py ingest <RACE_CODE>     # PDF 取得（outputs/laps-official/pdf/、git 外）→ 読み取り → 照合 → 書き出し
python -I scripts/laps/official.py compare-reference      # references/laps-official/ の照合済み JSON との突き合わせ
python -I scripts/laps/official.py crossval               # 片方のレースの字形だけでもう片方を読む（字形表の汎化）
```

RACE_CODE は DB の race_shosai にあること（出馬表が入っていれば結果前でもよいが、DB の結果との照合は結果が入ってから）。

# 改修ハーネス 5 節「未解決 Issue への適用例」（2026-12-16 時点の記録）

**記録。指示としては読まない。** 2026-12-17 に `docs/change-harness.md` から移した（日付の付いた事実を正本に残さないため。
たとえば下の「PR #29 は未マージ」は、その後 `50b17ae` で統合された）。今の進捗は `main` の `AGENT_TASKS.md`。

## 未解決 Issue への適用例（原文）

2026-12-16（JST）に照合した 5 件。ここでは判断の例を示す。以後の進捗は `main` の作業表で管理する。

| Issue | 次に通す検査と停止の境界 |
|---|---|
| [#4 公式ラップ](https://github.com/K-Haruto8610/paddock-studio/issues/4) | GⅠ ごとに蓄積・照合。条件別の件数と固定済みの崩れ規則 2 つを併記。同条件が 3 レース以上になったら信号の判定に進むかをオーナーに諮る |
| [#5 模式図ラップ](https://github.com/K-Haruto8610/paddock-studio/issues/5#issuecomment-7731188259) | 重賞のみ継続。リステッド残り 15 レースは停止。`step3.py` の起動前に既存プロセスと取得条件を確認する |
| [#7 予測上の制約](https://github.com/K-Haruto8610/paddock-studio/issues/7) | 仮説を立てる際の課題記録。新しい観測で何を識別できるかを先に書き、[棄却済みの項目と再開条件](design-guideline.md#7-棄却済みと再挑戦の条件)を照合する |
| [#15 展開別予想](https://github.com/K-Haruto8610/paddock-studio/issues/15#issuecomment-7731193995) | 全新規予想への適用は決定済み。一般化する [PR #29](https://github.com/K-Haruto8610/paddock-studio/pull/29) は未マージ。[PR #31](https://github.com/K-Haruto8610/paddock-studio/pull/31) の統合先は #29 のブランチ。枠順確定後、使用版で生成・取込・再生・公開時の欠落検出まで確認する |
| [#28 スプリンターズ S](https://github.com/K-Haruto8610/paddock-studio/issues/28) | [質問 19〜21 の回答](https://github.com/K-Haruto8610/paddock-studio/issues/28#issuecomment-7731997424)により、この例は DB から出馬表を復元し、過去走は 9/26 まで。`outputs/release/` に作るだけで `--apply` は使わない。[質問 22 の決定](https://github.com/K-Haruto8610/paddock-studio/issues/28#issuecomment-7733775294)に従い F2 合格後に通常＋A・B・C を再生成し、神の検収・合図まで清書を止める |

**#28 で版を照合する例**　[PR #29 の検査記録](https://github.com/K-Haruto8610/paddock-studio/blob/6636cf1c34e749906903ab838e6e8ff83a0ac5a3/docs/sprinters-2026-regime-video.md)の造形仕様は `7b28773`、[PR #32](https://github.com/K-Haruto8610/paddock-studio/pull/32) 反映後の `main` は `6c5830f`（ともに `STYLE_GUIDE.md` の blob ID の先頭）。[PR #33](https://github.com/K-Haruto8610/paddock-studio/pull/33) の開始票では一致しない。旧記録だけでは開始不可。使用版で F2 を再検収し、見本判定と承認を記録する。

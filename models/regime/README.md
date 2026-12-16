# 展開別予想のモデル（regime-model.json）

`scripts/v4/regime.py outputs/v4` の出力（2026-12-12、阪神JF試験版で使ったもの）。3角先頭の馬の選び方（`leader`）、前半の時計区分の順序ロジット（`pace`）、温度（`temperature`）。
2025 年より前のレースで学習、2025-01〜08 で温度を較正。結果のラベルは学習の行にだけ使う。

`scripts/publish_race.py` が `c_card.py publish --regimes models/regime/regime-model.json` で読む。作り直すと予想が変わるので、変えるときはオーナーに諮る。
同じファイルで阪神JFの3形（`app/jfRegimes.json`）が確率・標本数・代表の1本まで一致して再現できることを確かめた（2026-12-15）。

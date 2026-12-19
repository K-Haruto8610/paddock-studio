# 保存記録と素材

## 朝日杯FS

**2026年の朝日杯FS**　A1〜A5 は制作機の保存資料と、[一対保存・採点の実装を含む版](https://github.com/K-Haruto8610/paddock-studio/tree/64e0c87245f315ee211c39e311ba4326249ce963)を前提にしている。手順だけを取り込んだ `main` では一対を生成・採点できない。事前の記録と当日の出馬表を区別する。

⑥ロンドンガーズの乗り替わり比較（`work/AS50/index.html`） ／ 変更前のAI単独と田原25%（`work/AS47/index.html`） ／ 全18頭の過去走（`work/AS47/laps/index.html`） ／ [再生成と採点手順](https://github.com/K-Haruto8610/paddock-studio/blob/64e0c87245f315ee211c39e311ba4326249ce963/docs/tahara25.md)

12月19日、[JRA出馬表](https://www.jra.go.jp/JRADB/accessD.html?CNAME=pw01dde0109202605061120261220/A0)と開催お知らせで⑥斎藤新 → 川田将雅（01088、56kg）を確認。初回 `501f09ee77ef` は斎藤騎手。JV-Data反映前の川田騎手版 `daa310f0d219` は独立した試算（`work/AS50/README.md`）で、正式採点には使わない。

未公開の開催はAS43のローカル制作手順（`work/AS43.md`）を参照。以前の4案の隊列比較（`D:/PaddockFilms/AS43-20261220/index.html`）はAI単独の発表前データ。補正版は別抽選なので、同じ先頭・時計区分でも以前の映像を代用しない。3D本編は未撮影。

## 展開予想

[3頭の動きを拡大して見る](movement.svg)　／　[開発方針に戻る](../NEXT_SESSION.md#展開予想の開発方針)

**①の外に③がいるかどうか**に注目する。②が前に入るところまでは共通。①が内で待つ一走と、外を回る一走を別々に追う。待つ時間と余分に走る距離を分け、どちらが有利かは先に決めない。

![架空の3頭の進路。③が外に並ぶと①は②の後ろで待ち、③が後ろに残ると①は外を回るという二つの仮説](movement.svg)

### 実際のレースを検証するとき

図の馬番は説明用。阪神JFの検証では保存記録（`work/AS52/README.md`）の馬番を使う。

1. [D1 並走相手](D1.md)　誰と並んだか。公式の同じ括弧と、予想の代表走での通過差0.1秒未満は別の基準として記録する。
2. [D2 前後順位](D2.md)　④と⑮の3角の予想順位は、それぞれ実際より何番手前か、後ろかを照合する。
3. [D3 動きの仮説](D3.md)　発走前の情報から、どの相手の動きで進路が変わり得たかを考える。何が観測されれば仮説を否定できるかも書く。レース結果は検証に限って使う。

内外順を次区間に渡す試作と課題（`work/AS53/README.md`）では、実際の相手を与えたときの内外だけが改善し、着順と時計の精度向上は確認できなかった。当面は発馬から最初の角までに誰と並ぶか、どの馬が前に入り、どの馬が外に残るかに注目する。AS53の試算は公式予想・撮影の対象外。

## 再使用する素材

制作機の保存場所は `work/AS42.md` を参照。17コースの原型は `paddock-assets/blender/library` を直接参照するため、この場所を維持する。

**2026年12月17日、清書の検証を完了。** 右回り・左回りともオーナー承認済み。[PR #40](https://github.com/K-Haruto8610/paddock-studio/pull/40)で `main` に統合した。検査・整理の記録（`work/AS39.md`）

[PR #41](https://github.com/K-Haruto8610/paddock-studio/pull/41)で[共通の清書・修正手順](../docs/runbooks/race-film.md)と[共通コマンド](../scripts/video_polish/make_film.py)を `main` に統合した。統合記録とAS28〜40の保存先（`work/AS41.md`）

[制作手順](../docs/runbooks/video-regeneration.md)に沿い、モデル制作、演出、撮影を別セッションで行う。承認済みの素材と保存済みの事前予想を使う。[清書の標準仕様](../docs/video-polish.md) ／ [Blender・UEでの撮影](../docs/video-polish-ue59.md)

場内約5秒、発走前の待機3秒、開扉から2倍速、先頭通過の2秒後まで。右下の隊列図は右回りで左向き、左回りで右向き。両方とも内が上。

| 承認映像 | 位置付け | 制作記録 |
|---|---|---|
| 中京・チャンピオンズカップ（`D:/AS38/index.html`） | 全編の標準構成・左回り | `work/AS38.md` |
| 阪神JF・展開A（`D:/AS37/index.html`） | 右回りの導入・隊列図。待機と追走を追加する前の版 | `work/AS37.md` |
| 阪神JF・元映像（`D:/AS36/index.html`） | AS37のレース部分の元データ | `work/AS36.md` |

- [素材と版の指定](../blender/library/README.md) ／ [植栽・天候・馬](../blender/weather_data/index.html) ／ [競馬場の設備](../blender/library/racecourse.html)
- [出馬表連動・積雪・レースごとの配色](../blender/race_review/README.md) ／ [5場17経路](../blender/course_sets/index.html) ／ [UE版の比較](../blender/ue_review/index.html)
- コース一式（`work/AS34-courses/README.md`） ／ UEプロジェクト（`D:/AS35/UE59/Paddock/Paddock.uproject`） ／ 移管記録（`work/AS35.md`）。Dドライブの `PaddockStorage` にはCドライブからリンクされた実データがある。

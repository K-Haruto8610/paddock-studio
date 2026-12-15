# 馬主別の勝負服ゼッケン

[初期32名義](style-check/racing-silks.webp) と [追加分のうち32名義](style-check/extra-silks.webp) は同じ馬と馬番に各柄を着せた比較用の画像です。アプリの /plush-preview でも「勝負服」から選べます。

## データと更新

- scripts/build_forecasts.py は予想計算後に scripts/owner_silks.py で出走時の馬主コードと服色を付加します。python scripts/owner_silks.py は公開済みの forecasts.json を直接書き換えるので、オーナーの指示があるときだけ使います（`AGENTS.md` の 3 節）。接続設定は予想作成と共通です。
- umagoto_race_joho のレースコード、馬番、馬名が一致した行の BANUSHI_CODE と FUKUSHOKU_HYOJI を使います。先頭ゼロを保持します。未採番の場合も服色があれば描画します。名義は登録一覧で一意に特定できる氏名か既知の旧名義との一致で補います。冠名や姓だけでの判定はしません。
- app/silks.ts で出走時の服色から胴と袖の地色、柄、配色を読み取ります。新規馬主も対象です。服色がないときに馬主コードと従来の馬名別設定を順に参照します。未知の柄は青いゼッケンになります。
- python scripts/owner_silks.py は公開予想からプレビュー用の app/silkRegistrations.json も更新します。各コードの収録分の最新柄を使い、手動設定の32名義はプレビューで優先します。2026年12月の確認時点で計144名義、20レース延べ345頭に対応しています。
- 海外の複色指定は均等な色分けに、[ゴリアットの共同名義](https://db.netkeiba.com/owner/o_0EVRNzTEFke/) の白いエンブレムは盾形に簡略化しています。
- node scripts/check_silks.mjs で収録馬の登録柄、所有者変更時の照合、旧服、国内外の別登録を確認します。
- 胴柄を中央に、袖柄を前後の縁に配し、馬番に縁取りを加えています。配色と模様を参考にゼッケンの曲面用に描き直したもので、縞の幅や色は視認性に合わせて調整しています。

## 服色の照合先

[JRAの服色解説](https://www.jra.go.jp/kouza/yougo/w383.html) と出走時のDB記録を基に、以下の資料も参照しました。

- [サンデー](https://v1.spaia-keiba.com/db/owner/detail?owner_id=992788&tab_index=1)・[社台](https://turfnote.com/owners/jra-415800)・[G1](https://umaho.jp/shobufuku/owners/808800)・[キャロット](https://umaho.jp/shobufuku/owners/486800)・[シルク](https://turfnote.com/owners/jra-506800)
- [東京](https://turfnote.com/owners/jra-180800)・[ラフィアン](https://turfnote.com/owners/jra-546800)・[ロード](https://turfnote.com/owners/jra-170800)・[ノルマンディー](https://www.normandyoc.com/news/info_00000602.html)
- [インゼルの元禄](https://umaho.jp/shobufuku/patterns/元禄)・[ユニオン](https://turfnote.com/owners/jra-547800)・[グリーンの三本輪](https://umaho.jp/shobufuku/patterns/三本輪)・[ライオン](https://turfnote.com/owners/jra-542800)
- [吉田家の個人名義](https://blog.racing-book.net/archives/2013/11/post_3637.html)・[縦縞の一覧](https://umaho.jp/shobufuku/patterns/縦縞)・[金子真人](https://umaho.jp/shobufuku/owners/587006)・[金子真人HD](https://turfnote.com/owners/jra-708800)
- [松本好隆氏の服色変更](https://own.netkeiba.com/news/news_detail.html?id=313493)・[ゴドルフィンの国内登録](https://www.darley.co.jp/ja/node/28462)・[ダノックス](https://turfnote.com/owners/jra-619800)・[ノースヒルズ](https://umaho.jp/shobufuku/owners/788800)

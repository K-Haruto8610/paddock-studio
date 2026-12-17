# 清書用の天候と季節素材

[試写の比較ページ](index.html)をローカルのブラウザで開くと、左右で別々の天候を選べる。[モデル一覧と使い方](../library/README.md)には採用したモデルの単体試写と寸法の扱いを記載した。

## 2026-12-17

オーナーが試写を確認し、Blender 5.3 / Cycles 用のモデル35点と天候6種を採用した。

| 対象 | 判定 | 対象版と記録 |
|---|---|---|
| 紅葉したモミジ | 合格 | [A](../library/maple/v1/preview.jpg)・[B](../library/maple_b/v1/preview.jpg)・[C](../library/maple_c/v1/preview.jpg) の各 v1。[採用台帳](../library/approvals.json) |
| 天候による作り分け | 合格 | 下の6条件を含む weather@v1。[描画設定と画像の照合記録](approval.json) |
| 満開の桜、黄葉のイチョウ | 採用 | [桜 v6](../library/README.md#桜の試写と判定)・[イチョウ v2](../library/README.md#桜とイチョウの新版) 各3型。[採用台帳](../library/approvals.json) |
| 馬2点、松、広葉樹、生け垣、花壇、芝、直線ラチ | 採用 | [単体試写01〜08](index.html#models)の各 v1。[対象版と承認記録](../library/README.md#単体試写とモデル) |
| 競馬場の全景、走路、スタンド、設備、植栽など18組 | 採用 | [比較試写09〜26](../library/racecourse.html)の各 v1。[対象版と承認記録](../library/README.md#競馬場モデルの採用) |
| 桜、イチョウの初版 | 保留 | [桜](inspection/spring.jpg)・[イチョウ](../library/ginkgo/v1/preview.jpg)各3型の v1。[保留台帳](../library/holds.json) |

桜とイチョウの初版は比較用に残し、撮影には使わない。春の配置試写は桜 v1 を使った当時の記録。撮影には上記の採用版を指定する。

天候の判定と、馬・松・芝などの単体試写の判定は別々に行った。配置・映像全体、他の季節や別の描画経路は判定の対象外。上の承認を UE 用に変換したモデルへ移さない。

09〜26は [Shoot](../asset_library.py) で読み込むと、小雨・雨でも子コレクション内の部品と扉の回転軸を保持する。[晴・雨の配置検査](../check_racecourse_links.py)で全18組の部品数を照合できる。09〜26に小雪・雪の積雪処理を適用することはできない。冬の裸枝は落葉を示す素材で、電光掲示板の「雪」は文字表示のため、いずれも積雪処理の対応とは別に扱う。

## 同じ光源方向、同じカメラでの試写

| 晴 | 曇 |
|---|---|
| [![晴](inspection/clear.jpg)](inspection/clear.jpg) | [![曇](inspection/cloudy.jpg)](inspection/cloudy.jpg) |
| 小雨 | 雨 |
| [![小雨](inspection/drizzle.jpg)](inspection/drizzle.jpg) | [![雨](inspection/rain.jpg)](inspection/rain.jpg) |
| 小雪 | 雪 |
| [![小雪](inspection/lightsnow.jpg)](inspection/lightsnow.jpg) | [![雪](inspection/snow.jpg)](inspection/snow.jpg) |

[Web 側の定義](../../app/raceWeather.ts)から[照明・湿り・積雪の設定](looks.json)と、雨・雪の初期位置と速度の乱数を取り出す。天候を変えても馬体の布は濡らさず、雪で走路の芝を白くしない。小雪と雪の積雪表現は松と生け垣の初版が対象。現状、桜・イチョウ・モミジに降雪を組み合わせることはできない。遠景の霧には別出力の Mist パスと当該天候の `murkColour` を合成時に使う。ここに示した試写は近景のみ。

## 撮影での呼び出し

空のシーンで使用する。地面から太陽への方向は開催条件から求めて Blender 座標に変換する。下はモミジの小雨での呼び出し例。撮影側で用意した `scene` と `camera`、保存済みの `race_seconds` を使う。毎コマのカメラの位置・姿勢が決まった後に `update` を呼ぶ。

```python
from course_weather import Weather
from asset_library import Shoot

scene.render.engine = "CYCLES"
weather = Weather(scene, "drizzle", sun_direction=ground_to_sun)
shoot = Shoot(["maple@v1"], weather=weather)
shoot.place("maple@v1", scene.collection, location=(0, 5, 0), yaw=0, scale=0.45)
weather.update(camera, race_seconds)
```

[天候処理](../course_weather.py)は各モデルの形状と毛を共有し、濡れた材質をシーン内の複製にだけ適用する。天候別に空のシーンから開始する。雨滴の線はレンズの近くで長さを抑える。降水の位置は元の等速時計で再現する。馬場の発表、芝の使用日数、走行プランは変更しない。

## 再検査

リポジトリ直下から実行する。出力フォルダは未使用のものを指定する。次は素材検収の手順で、保留版の採用や承認の更新は行わない。

```powershell
node scripts/video_polish/weather.mjs --check
python scripts/video_polish/asset_catalog.py check
python scripts/video_polish/asset_catalog.py ready maple@v1 maple_b@v1 maple_c@v1
$blender = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_weather.py -- --device OPTIX --out outputs/weather-review --width 1440
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_weather.py -- --device OPTIX --out outputs/maple-review --width 1440 --planting autumn --looks clear
```

[書き出し処理](../../scripts/video_polish/weather.mjs)の `--write` は制作時の再書き出し用。処理・設定・粒子データ・対象の6枚が変われば登録済みの照合値と一致しなくなる。変更後の版は改めて画像で検収する。

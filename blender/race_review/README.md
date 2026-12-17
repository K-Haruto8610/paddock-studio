# 出馬表から競馬場の設備を準備する

[5開催の試写・電光表示と積雪・全18組の比較](index.html)をローカルのブラウザーで開く。左右で開催を選び、画像を押すと全体を拡大できる。撮影時の時刻と太陽の向きは[清書手順](../../docs/video-polish.md)に従う。

## 制作時に一度実行

リポジトリ直下から Blender 5.3 / Cycles を起動する。例は中京のチャンピオンズカップ。刺繍の生成には Windows の `arialbd.ttf` と `yumindb.ttf` を使う。GPU を使わない場合は `--device CPU` に変更する。

```powershell
$blender = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
$race = "2026120607040211"
$out = "outputs/races"
& $blender -b --factory-startup --python-exit-code 1 -P blender/prepare_race.py -- --race-id $race --out $out --device OPTIX --width 1536 --samples 20
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_prepared_race.py -- --race-id $race --out $out
```

[入力の照合](../../scripts/video_polish/race_setup.py)には `data/entries/<16桁のレースID>.json`、[GⅠマスター](../../data/g1_races.json)、[レース情報](../../public/data/race_conditions.json)の保存値を使う。確定したIDと出馬表、同じ開催回・日次のレース情報が必要。予想データや他レースによる補完、DBからの取得、公開データの変更は行わない。

| 対象 | 自動反映する値 |
|---|---|
| 11 発馬機 | 出走馬を馬番順に配置。枠番で前後の札の色を決める。取消馬は除き、残った馬番を維持する。扉の開閉も保存前に検査する。 |
| 12 発走看板 | 両面の START 表示に距離を反映。残り距離の2・4ポールは固定。 |
| 13 ゴール板、22 横断幕 | 正式なレース名と開催場。幕の場名に「競馬場」を付ける。 |
| 16 電光掲示板 | 上段は芝・ダートと距離、下段は天候と馬場状態。未発表の欄は「未定」。 |
| 天候 | 発表値から[空・降水・濡れ・積雪](../weather_data/README.md)を同時に選択。天候未発表の試写では空の設定を行わない。 |

両方に天候・馬場の発表値がある場合、一致しなければ当該レースの処理を止め、両方の値を表示する。例として、試写時点のエリザベス女王杯は出馬表が「雨」、レース情報がコード4「小雨」。天候と馬場が両方とも未発表の阪神ジュベナイルフィリーズは試写のみ。

[制作処理](../prepare_race.py)は、5組を保存し、空のシーンにリンクし直して撮影する。全組を照合した後に `<出力先>/<レースID>/<照合値>/` へまとめて置く。配下の各 `<モデル名>/v1/` に `model.blend`、`preview.jpg`、`asset.json` がある。`race.json` に入力と出典、原型、生成版ごとの照合値を記録する。複数開催は `--race-id` を繰り返し指定できる。

出馬表や発表値が変わったら同じコマンドを再実行する。[照合値](../race_pack.py)は表示に使う開催情報、出走馬番と枠番、取消、制作手順の版、承認済みの原型から決まる。取得日時だけの更新では既存の版を再利用する。破損した版は上書きせず停止する。制作方法を変更するときは `recipe` も更新する。

## 撮影時の読み込み

[原型の承認](../library/README.md)とレース別の生成版を区別する。生成時の `approvals.json` は空。試写で使用版にオーナーの承認を得たら、同じフォルダーの `approvals.json` に[既存の台帳形式](../library/approvals.json)でキーごとに `digest`（`race.json` の `assets` にある値）、`date`（承認日）、`record`（判断の記録）を記入する。承認後は上の検査コマンドに `--production` を付けて確認する。入力変更で別の版を生成すると以前の承認は引き継がれない。

撮影担当は空のシーンで [Shoot](../asset_library.py) を一度だけ作る。次は検収用の例。使用する全モデルを `keys` に指定し、実際の配置、カメラ、時計、地面から太陽への向きは演出票で決める。本番は `preview=True` を外す。本番では使用する生成版の承認、天候と馬場の発表値が必要。未準備の場合や旧版との取り違えを検出した場合、表示見本には切り替えずに停止する。

```python
from asset_library import Shoot

scene.render.engine = "CYCLES"
keys = ["start_gate@v1", "distance_signs@v1", "finish_post@v1",
        "infield_board@v1", "banners@v1", "winter@v1"]
shoot = Shoot(keys, race_id="2026120607040211", prepared="outputs/races",
              sun_direction=ground_to_sun, preview=True)
shoot.place("infield_board@v1", scene.collection, location=(0, 5, 0), yaw=0, scale=1)
# 各コマのカメラを確定した後
if shoot.weather:
    shoot.weather.update(camera, race_seconds)
```

## 再検査

[積雪比較](../study_snow.py)の出力先には新しいフォルダーを使う。[連動検査](../check_race_snow.py)は一時フォルダーで1頭を取消にし、小雪と雪に切り替えて生成・再利用・読込と、古い入力や未承認版の本番利用の拒否を確認する。実際の発表値を変更しない。

```powershell
python -B -m unittest discover -s scripts/video_polish -p test_race_setup.py
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_race_snow.py
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_racecourse_links.py
& $blender -b --factory-startup --python-exit-code 1 -P blender/study_snow.py -- --out outputs/snow-review --device OPTIX --width 1020 --samples 16 --weather lightsnow snow
```

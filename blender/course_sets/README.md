# 清書用コース模型　5場17経路

[全景と発走地点の34枚](index.html) ／ [全17経路の一覧画像](overview.png) ／ [共通素材](../library/README.md) ／ [開催設備](../race_review/README.md)

2026-12-17、オーナーが Blender 5.3 / Cycles の全17セットを承認した。[承認記録](approvals.json)は提出版 `24f6752e3107fbbe2f63abe3be485eba094c03f6` で提示した全景・発走地点の組に対応する。変換先の UE 5.9 も[左右比較](../ue_review/index.html)を経て承認済み。

[平地GⅠマスター](../../data/g1_races.json)の通常開催24件に対応する。画面上の経路は走路幅の中央を通る案内線。各馬の進路とは別に、発走位置と決勝線、内外回りを確認するために表示する。「全景のみ」で重ね描きが消える。拡大後のスライダーは10m刻み。2周目も含めた発走からの走行距離で動く。

| 競馬場 | 番号と標準開催のコース |
|---|---|
| 東京 | 01 芝1600、02 芝2000、03 芝2400、04 ダート1600（芝発走） |
| 中山 | 05 芝外1200、06 芝内2000、07 芝2500（外から内） |
| 中京 | 08 芝1200、09 ダート1800 |
| 京都 | 10 芝外1600、11 芝内2000、12 芝外2200、13 芝外3000、14 芝外3200 |
| 阪神 | 15 芝外1600、16 芝内2000、17 芝内2200 |

## セットを再使用する

制作機の `work/AS34-courses/<コースID>/` に17組を保存。各フォルダーにはカメラや照明を含まない `model.blend`、座標の `route.json`、照合用の `set.json`、全景と発走地点の `preview.jpg`・`start.jpg`、撮影情報の `view.json` がある。スタンドや植栽の原型は作業ツリーの `blender/library` に相対リンクしているので、単独の blend ファイルだけを移動しない。リポジトリには制作コード・画像・[各ファイルの照合値](courses.js)を収録。

以下は Blender 5.3 の空のシーンに承認版をリンクする例。先に作業ツリーの `blender` ディレクトリをモジュール検索先に加える。設備の除外が不要なら `exclude` を省略する。撮影中の生成処理は不要。

```python
from pathlib import Path
import sys
import bpy

repo = Path("C:/Users/jouza/Downloads/horserace_yosou/paddock-assets")
sys.path.insert(0, str(repo / "blender"))
from course_link import link_course

root = repo.parent / "work" / "AS34-courses"
course = link_course(root, "mile-championship",
                     exclude=("Start.Gate.Study", "Course.Markers", "Course.Equipment"))
bpy.context.view_layer.update()
gate = course.source.all_objects["Start.Gate"].matrix_basis.copy()
position, forward, outward = course.sample(120.5, lane=1.5)
contact, forward, outward, normal = course.on_surface(120.5, lane=1.5)
```

- キーはコースID（例 `kyoto-outer-1600`）または通常開催のGⅠマスターID。代替開催では実施場と距離、内外回りを先に確認する。開催年ごとの16桁のレースIDは[設備の準備](../race_review/README.md)に使う。
- [読込処理](../course_link.py)は既定で承認記録とセット、モデル、座標、試写2枚の SHA-256 を照合する。制作中の新しい版を試写するときだけ `preview=True` を使う。どちらの読込でも保存時の座標・モデルとリンク先の共通素材を検査する。新しいシーンで最初にコースを読む。サンプルの除外後も `course.source` には基準位置が残る。発馬機は中央が原点、ローカルの −Y が進行方向。実際の頭数と馬番・枠番に合わせて幅と各馬の発走位置を照合する。
- `Start.Gate.Study` は無番号の16区画見本、`Course.Markers` は発走看板と距離標、`Course.Equipment` はゴール板・横断幕・電光掲示板。LEDの天候と馬場は「未定」。開催別の表示・配色は自動では入らない。季節の入れ替えには外周の `Orchard • replace by season` も除外できる。
- Web座標を Blender の (X, Y, Z) = (x, −z, y) に変換。距離はm、0は発走、正のレーン値は内ラチから外向き。`sample` は2m刻みの基準線を補間する。`on_surface` は走路面の三角形に接地させ、平面位置を維持する。合流では同じ平面位置に複数の走路があるため、接地には上面を使う。毛足と決勝線の装飾は接地面から外す。

## 制作・照合手順

作業ツリー直下、Nodeの依存を導入済みの環境で実行する。出力先の `outputs/course-build` は未使用のパスを選ぶ。試写と撮影の作業ディレクトリは分ける。

```powershell
node scripts/video_polish/course_paths.mjs outputs/course-paths
node --test scripts/video_polish/test_course_paths.mjs
blender -b --factory-startup --python-exit-code 1 -P blender/build_courses.py -- --paths outputs/course-paths --out outputs/course-build --width 1640 --samples 14 --device OPTIX
blender -b --factory-startup --python-exit-code 1 -P blender/check_course_sets.py -- --root outputs/course-build
python -B scripts/video_polish/course_gallery.py outputs/course-build --gallery outputs/course-review
Copy-Item blender/course_sets/index.html outputs/course-review/
python -B -m unittest discover -s scripts/video_polish -p test_course_gallery.py
```

- 生成は Windows の共通素材と刺繍フォントを使用。CPUなら `--device CPU`。制作と再撮影を分ける場合は `--mode build`、`--mode render` を指定できる。制作・検査の引数末尾にコースIDを列挙すると該当分だけを扱う。リンク先を保ったまま新しい作業場所で再生成すると、blend のファイル照合値は変わりうる。
- [出力プログラム](../../scripts/video_polish/course_paths.mjs)は既存の[走路](../../app/raceRoutes.ts)と[高低図](../../app/trackGeometry.ts)を使う。標準は既存動画の高さ倍率に合わせ京都4倍、他場8倍。実高を参照する場合は最初のコマンドに `--elevation 1` を付け別の出力先で生成し、馬とカメラも同じ座標で用意する。
- [撮影プログラム](../build_courses.py)は保存後に別シーンへリンクし直して全景と発走地点を撮る。[検査](../check_course_sets.py)は依存・設備・標識・進行方向に加え、各走路の2mごとに内から0.748m、中央、外から0.748mで上面の高さを確認する。最後の単体テストはリポジトリ収録版を検査する。
- [地形](../course_ground.py)は本線、分岐、対象経路の引込線の下に沿わせたフェルト台。[ラチ](../course_rails.py)は走路の重複部分で切り、[施設](../course_venues.py)は[既存のスタンド配置](../../app/raceStands.ts)に合わせる。京都は外回りと重ならないよう後退させた。[京都の池](https://jra-fun.jp/event/kyoto/202404/240509_jra_3kyoto_a4_nyuko_ol.pdf#page=3)や[東京の大欅](https://www.tokyokeibajo.com/s/ookeyaki.html)、装飾、植栽は模型用の概略配置。全施設の現地実測や未使用の全走路の復元は対象外。
- この試写は通常時の Blender 5.3 / Cycles。開催日ごとの季節・天候・馬場の傷み、出走馬と設備の当日設定、[UE変換後の質感と位置](../../docs/video-polish-ue59.md)は撮影前に別途確認する。

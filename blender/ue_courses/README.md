# 5場17コースを Unreal Engine 5.9 で使う

Paddock.uproject を開くと、東京・芝1600mが読み込まれる。コンテンツブラウザの **Content → Courses** から別のレベルを選ぶ。アウトライナーで **AS35_Overview**（全景）または **AS35_Start**（発走地点）を右クリックし、パイロットを選ぶ。試写の縦横比は 1.64。撮影用にはレベルを複製し、両カメラを残して新しいカメラを置く。共通メッシュやマテリアルを編集すると他のレベルにも影響する。

| 比較ページの番号 | 場 | レベル名 |
| --- | --- | --- |
| 01〜04 | 東京 | tokyo_turf_1600、tokyo_turf_2000、tokyo_turf_2400、tokyo_dirt_1600 |
| 05〜07 | 中山 | nakayama_outer_1200、nakayama_turf_2000、nakayama_turf_2500 |
| 08〜09 | 中京 | chukyo_turf_1200、chukyo_dirt_1800 |
| 10〜14 | 京都 | kyoto_outer_1600、kyoto_turf_2000、kyoto_outer_2200、kyoto_outer_3000、kyoto_outer_3200 |
| 15〜17 | 阪神 | hanshin_outer_1600、hanshin_turf_2000、hanshin_turf_2200 |

## 収録範囲と差し替え

2026年12月17日。通常開催の平地GⅠ24件に対応する承認済みのBlender模型を、編集できる17レベルに変換した。同日、UE版の全17レベルも承認された。ZIP内のプロジェクトだけで背景を開ける。元のBlenderセットとAlembicファイルは再変換する際に使う。

- 共有メッシュは Content/CourseMeshes に135個。配置は計10,397件。Blender のメートル座標から UE のセンチメートルへ (100x, −100y, 100z) で対応させた。高さの演出倍率も元の模型に合わせた。
- アウトライナーの Paddock 以下で、走路 Courses、地面 Field、ラチ Course.Rails、植栽 Orchard、施設 Facilities.*、発馬機 Start.Gate.Study、決勝線 Finish、距離標 Course.Markers、設備 Course.Equipment を探せる。決勝線はゴール板とは独立している。
- 発馬機、表示物、植栽は比較用。出馬表・当日のレース名や配色・雪の変更はBlender側の生成処理で行う。UEレベルには当日データを読み取る処理は含めていない。差し替え時には見本の重複と、発馬機・樹木の接地影も確認する。馬や映像の演出は別工程。
- M_Felt で126色の染色表と繊維の色むらを使う。毛束は形状に変換し、発走地点付近の樹木は細かく、遠くの毛と観客は軽くした。UEの芝の縞、樹木の影、遠景の毛の見え方にはCyclesと差がある。木と発馬機などの足元には配置から計算した接地影を使う。動かすときは接地影を再生成し、該当の MI_Field の Contact を更新する。

## 再変換・検査

リポジトリのルートから PowerShell 7 で実行する。Blender 5.3、UE 5.9、Pillow・NumPyを使えるPython環境と、承認版のリンク先も揃ったAS34の17組が必要。作業先には空のフォルダーを指定する。編集中のレベルには再変換しない。

```powershell
$sets = (Resolve-Path ../work/AS34-courses).Path
$root = 'D:/Paddock-Rebuild'
$blender = 'C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'
$python = '../paddock-venv/Scripts/python.exe'
& $blender -b --factory-startup --python-exit-code 1 -P blender/export_ue_courses.py -- --root $sets --out "$root/export"
& $blender -b --factory-startup --python-exit-code 1 -P blender/export_ue_courses.py -- --root $sets --out "$root/export" --verify
& $blender -b --factory-startup --python-exit-code 1 -P blender/ue_courses/capture.py -- $sets
& $python -B blender/ue_courses/contact.py "$root/export"
pwsh -NoProfile -File blender/ue_courses/run.ps1 -Root $root -Sets $sets -Mode build -Output first
& $python -B blender/ue_courses/package.py $root
pwsh -NoProfile -File blender/ue_courses/run.ps1 -Root $root -Sets $sets -Mode review -Job readback -ProjectPath "$root/UE59/Paddock" -Output renders
& $python -B blender/ue_courses/package.py $root --zip
Copy-Item "$root/UE59/Paddock/levels.json" blender/ue_review/levels.json
& $python -B scripts/video_polish/ue_gallery.py "$root/renders"
& $python -B -m unittest discover -s scripts/video_polish -p 'test_ue_gallery.py'
```

各コマンドの正常終了を確認する。UEの実行ファイルは -Editor で変更できる。取り込みは2コース、再読込は4コースごとにエディタを終了する。実行中の一時ファイル・キャッシュの保存先は作業先に設定する。再読込時はメッシュ、材質、配置、カメラを照合し、最初の描画を捨ててから全景3280×2000、発走地点2624×1600を撮る。比較ページは blender/ue_review/index.html。配布用ZIPには比較画像、キャッシュ、インポート元は含めない。

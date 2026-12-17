# チャンピオンズカップ・モデル予想の撮影

2026年12月17日、オーナー承認済み。保存済みの中京ダート1,800m（2026120607040211、16頭）で、左回りの隊列図、発走前3秒と先頭通過後2秒を含む全編を制作し、清書の検証を完了した。以下のコマ番号とカメラはこのレース固有の値。別の開催では[清書手順](../../docs/video-polish.md)を参照する。

## 検査条件

- 60fps、1,920×1,080、無音。場内の2カットを計5秒、続いて発馬機での待機3秒。発走は全編の480コマ目（0始まり）。ここから右下に560×248の図を表示。左回りなので進行方向は右、内が上。
- 先頭は元の事前予想で6,353コマ目。2倍速のため2で割り、端数は最初の到達を先取りしないよう切り上げる。全編の3,657コマ目に到達し、そこから120コマ（2秒）走り続ける。全編3,777コマ、62.95秒。2本とも全コマの時刻、映像と図の位置を復号検査する。
- 5秒の場内は60姿勢、待機は36姿勢、発走後は原則として元の10コマごとに更新。開いた扉から馬体が抜ける最初の姿勢は元14を採り、0→14→20を7コマ・3コマ保持でつなぐ。元の6,340から6,353へ進み、以降は同じ間隔で6,583まで。決勝線の後も同じ保存プランとコースから位置を計算し、走行部分と図に同じ元時刻を使う。重複のない元の位置を保持し、接地調整は高さだけに限る。
- 16頭の馬番、枠、勝負服、毛色、馬具、出馬表、走行データの照合と、先頭の画面外0、全員の番号の中心間28px以上を確認する。最初から最後まで目視・再生検査する。

## 撮影と再生成

[共通の清書手順](../../docs/video-polish.md)と[右回りの承認例](../film37/README.md)を参照。発走前と通過後の時間は編集済み動画の時計で測る。上り坂に沿ってゲートを約7度傾け、発走後の隊列が離れたら発馬機とその影を撤去し内ラチを戻す。模型の北は未設定のため、太陽の水平向きは Web の raceSunOffset に合わせる。冬の裸枝・落葉低木・常緑樹とコースの装飾花壇を使用。時刻と天候は開催記録に合わせた曇、ダート重。蹄の接地位置を投影し、砂色の起毛が踏まれた跡を合成する。

各馬の水平位置・位相は保存したモデル予想から取得。待機中は同じ座標で小さな呼吸と首振りを付ける。ゲートに触れないよう待機時に馬体の長さを6％、開扉の瞬間は幅を5％縮める。走行時は密集した箇所のみ幅を調整。交差検査の対象は基準馬体で、毛先と馬具、ゼッケンは対象外。フレームごとの当たり判定は姿勢の切り替えの中間を補間しない。影と遮蔽は撮影用の深度と馬体の座標から近似する。

以下は制作機で paddock-assets から実行する例。PowerShell 7、Node、Python 3.14、登録データの読み取り、Blender 5.3・OptiX、Unreal Engine 5.9、FFmpeg を使用。以前の撮影と別の場所を指定する。各工程の終了を確認して次へ進む。

~~~powershell
$r='D:/CC-2026-rebuild'
if (Test-Path -LiteralPath $r) { throw 'Use a new directory' }
$src='D:/AS35/UE59/Paddock'
$sets='../work/AS34-courses'
$recipe='../work/AS30-races/2026120607040211/61c6e26669c47330b37e704740b8953fc7f4d39fc40ad3f9fed0331f5aad26c0/race.json'
$b='C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'
$bg=@('-b','--factory-startup','--python-exit-code','1','-P')
$py='../paddock-venv/Scripts/python.exe'
$ff=(Get-ChildItem ../paddock-studio/outputs/video-polish/2026121309050411/A/work/lib/imageio_ffmpeg/binaries/ffmpeg*.exe).FullName
$film='scripts/video_polish/film38'
New-Item -ItemType Directory -Path "$r/Paddock/Config","$r/temp" | Out-Null
$env:TEMP="$r/temp"
$env:TMP=$env:TEMP
Copy-Item -LiteralPath "$src/Content" -Destination "$r/Paddock/Content" -Recurse
Copy-Item -LiteralPath "$src/Paddock.uproject" -Destination "$r/Paddock"
Copy-Item -LiteralPath blender/ue_courses/DefaultEngine.ini -Destination "$r/Paddock/Config"
node "$film/source.mjs" $r $recipe
& $py -B blender/film38/horse_materials.py $r
& $b @bg "$film/director.py" -- $r $sets
& $b @bg blender/film38/equipment.py -- D:/AS35/export "$r/props" "$r/work"
& $py -B blender/film36/props.py $r D:/AS35/export
& $b @bg blender/film36/winter.py -- "$r/winter"
& $py -B blender/film38/opening.py $r plan
& $py -B "$film/direction_check.py" $r $sets
& $py -B scripts/video_polish/check_framing.py --width 1920 --height 1080 --frames 3297 "$r/composition.json"
& $py -B "$film/sequence.py" $r
pwsh -NoProfile -File blender/film36/shoot.ps1 -Root $r -Job ccRace -Mode install -ChampionsCup
& $py -B blender/film38/check_gate.py $r
pwsh -NoProfile -File blender/film36/shoot.ps1 -Root $r -Job ccOpening -Mode render -ChampionsCup -Intro
& $py -B blender/film38/opening.py $r finish
& $b @bg blender/film38/horse_gate.py -- $r
& $b @bg blender/film36/horse.py -- $r "$r/frames.json" "$r/horse-final" --samples 6
& $b @bg blender/film36/check_horses.py -- $r "$r/frames.json" --out "$r/horse-final-contacts.json" --reports "$r/horse-final" --evaluated 0 35 36 37 118 259 410 550 567 671 694
& $py -B "$film/compose.py" $r --workers 2
& $py -B "$film/encode.py" $r --ffmpeg $ff
& $py -B "$film/encode.py" $r --verify-only
& $py -B -m unittest discover -s scripts/video_polish -p 'test_*.py'
~~~

再生ページは同じフォルダの index.html、poster.jpg、Champions-Cup-2026.mp4、Champions-Cup-2026-clean.mp4 の4点で開く。試写でカメラを変えた場合は同じ番号の馬と背景と奥行き、合成を再生成し、演出票と全編検査を更新する。蹄跡を作るため、接地の変わる姿勢の再撮影は直後の11姿勢も再合成する。

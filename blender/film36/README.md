# 阪神ジュベナイルフィリーズ 2026　事前予想・展開A

2026年12月17日。全17コースの[UE承認記録](../ue_review/approvals.json)のうち阪神・外1600mを複製し、出馬表の18頭と開催別の設備で撮影した。馬はBlender 5.3 Cycles、背景はUnreal Engine 5.9。元の予想座標を再抽選せず使用し、既存映像の画像は使っていない。速度2倍、1920×1080、H.264、60fps、無音。発走から先頭が決勝線を通過するまでの47.083秒、2,825コマを収録する。

## 素材と演出

- D:/PaddockTests/JF1600 の保存済み complete-plan、web、fixedcam、route と馬ごとの勝負服・ゼッケンを使用。元のアプリはYが上、メートル単位。Blenderは (x, −z, y)、UEは (100x, 100z, 100y)。本番のカメラと全馬の座標は frames.json を共有する。馬の進行と幅方向を変えず、高さだけを走路の実際の表面に合わせる。
- 2026年12月13日15時40分、阪神、Aコース4日目。12月12日のローカル環境記録に天候・馬場の発表値はない。予想時にオーナーが提供した曇・芝良を採用。太陽高度10.94度、方位231.7度。模型の北と弱い追い風の風速は前回設定の仮定を引き継いだ。装飾花壇は既存の配置を使用。冬の裸枝、落葉した低木、残る常緑樹を配置し、ケヤキのわずかな残葉は裸枝で近似。積雪なし。
- 試写用ゲートを18頭用に替え、発走時の前扉は開放状態。ゴール板、横断幕、電光掲示板を阪神JF用に差し替える。発馬機に重なる内ラチは専用コピーで端を処理。カメラの直前に木やスタンドが来る4カットではカメラ側の該当部材だけを見えなくする。UEの原本は保持する。
- 21カットの演出票は direction.json。1秒あたり12姿勢のコマ撮り。元60fpsの0、10、…、5640、5648を採用し、順に5コマずつ、最後の2姿勢は4コマと1コマ保持。胴の上下動、首、着地時の潰れ、脚の振りは各馬の位相と同期。近接時は馬体の横幅を最大約18.6%縮める。基準馬体表面と蹄の検査に毛先、馬具、ゼッケンは含めていない。馬の影とラチの前後関係は位置・姿勢データとUEの奥行きから近似する。
- ワイプは右下に固定。先頭は各時点の最大走行距離から判定し、右回りの内を右に置く。納品時は隊列図入りを先に案内する。編集用に図を重ねない版を保持する。

## 再生成

制作機の paddock-assets 直下でPowerShell 7を使用。プロジェクトの承認版と素材は作業先に複製し、各コマンドの正常終了を確認する。AS30の開催別素材、AS34のコース、AS35の書き出しとUEプロジェクト、JF1600の保存データは制作機にある。比較用に残した旧版や承認版のUEプロジェクトを作業先にしない。

```powershell
$root='D:/JF-2026-A-rebuild'
if (Test-Path -LiteralPath $root) { throw 'Use an empty output path' }
$old='D:/PaddockTests/JF1600'
$src='D:/AS35/UE59/Paddock'
$b='C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'
$py='../paddock-venv/Scripts/python.exe'
$ff=(Get-ChildItem ../paddock-studio/outputs/video-polish/2026121309050411/A/work/lib/imageio_ffmpeg/binaries/ffmpeg*.exe).FullName
$film='scripts/video_polish/film36'
$bl='blender/film36'
$bg=@('-b','--factory-startup','--python-exit-code','1','-P')
New-Item -ItemType Directory -Path "$root/Paddock/Config","$root/temp" | Out-Null
$env:TEMP="$root/temp"
$env:TMP=$env:TEMP
Copy-Item -LiteralPath "$src/Content" -Destination "$root/Paddock/Content" -Recurse
Copy-Item -LiteralPath "$src/Paddock.uproject" -Destination "$root/Paddock"
Copy-Item -LiteralPath blender/ue_courses/DefaultEngine.ini -Destination "$root/Paddock/Config"
& $b @bg "$film/director.py" -- "$old/work" ../work/AS34-courses $root
& $b @bg "$bl/export_props.py" -- D:/AS35/export "$root/props" "$old/work"
& $py -B "$bl/props.py" $root D:/AS35/export
& $b @bg "$bl/winter.py" -- "$root/winter"
& $py -B "$film/direction_check.py" $old ../work/AS34-courses $root
& $py -B scripts/video_polish/check_framing.py --width 1920 --height 1080 --frames 2825 "$root/composition.json"
pwsh -NoProfile -File "$bl/shoot.ps1" -Root $root -Mode install -Job race
& $b @bg "$bl/horse.py" -- $old "$root/frames.json" "$root/horse-final" --samples 6
& $b @bg "$bl/check_horses.py" -- $old "$root/frames.json" --out "$root/horse-contacts.json" --reports "$root/horse-final" --evaluated 0 28 94 170 329 391 428 487 542 565
& $py -B "$film/compose.py" $root --workers 2 --work "$old/work"
& $py -B "$film/compose.py" $root --workers 2
& $py -B "$film/encode.py" $root --ffmpeg $ff
Copy-Item -LiteralPath "$film/index.html" -Destination $root
& $ff -loglevel error -i "$root/clean/0420.png" -frames:v 1 -q:v 2 "$root/poster.jpg"
```

再撮影は -Mode render と -Frames "148 149" のように指定する。カメラを変えたときは同番号の馬、背景、深度、影、合成を更新し、検査・エンコードもやり直す。動作確認は encode.py に --verify-only を付けると、2本を先頭から末尾までデコードし、各コマと右下領域を合成元と比較できる。

# 発走前の導入と横向きの隊列図

2026年12月17日、オーナー承認済み。阪神ジュベナイルフィリーズ・展開A（AS36）のレース部分を使った右回りの見本。以下はこの版の再生成条件。今後の清書では[標準構成](../../docs/video-polish.md)に沿い、[AS38](../film38/README.md)と同じく発走前3秒と先頭通過後2秒を含める。

## 撮影と検査の条件

- 冒頭はメインスタンドと開催別電光掲示板の2カット、計5秒。毎秒12姿勢を各5コマ保持して60fpsの300コマにする。発走の前には隊列図を重ねない。
- 発走は300コマ目（0起算）。承認版の先頭から末尾まで2,825コマを同じ時刻対応で使う。最終コマは出力3124、元5648。2本の全編を復号して計3,125コマずつ検査する。
- 右下の560×248の中で、右回りは左へ、左回りは右へ進む。両方とも内を上、外を下とする。コース略図と馬番の字形は維持する。回りはレースの経路から求める。
- 馬群の距離と内外の関係を表すのは元の座標。番号は重なりを避けてずらし、密集時の可読性を保つ。18頭全馬の番号を収め、番号の中心間は従来の28px以上を確保する。左右の回りで同じ隊列を使う検査では馬番の座標だけを左右対称にする。

## 再生成

[清書の正本](../../docs/video-polish-ue59.md) ／ [向きの比較](../../docs/video-polish-horizontal.png) ／ [阪神JFのレース部分](../film36/README.md)

制作機の paddock-assets から PowerShell 7 を使用。Python 3.14、Pillow、OpenCV、NumPy、FFmpeg と UE 5.9 が必要。下では新しい作業フォルダを使う。開催別の設備が設置済みのレベルを複製し、AS36 の元データは読み取りだけに使う。撮影の自動生成部分と再生ページは阪神JF・展開Aの実例。他の開催ではその場のスタンドと電光掲示板に合わせてカメラ位置を決め、開催と出馬表の情報を照合する。

~~~powershell
$out='D:/JF-2026-opening-rebuild'
$race='D:/AS36'
$root="$out/shoot"
$py='../paddock-venv/Scripts/python.exe'
$ff=(Get-ChildItem ../paddock-studio/outputs/video-polish/2026121309050411/A/work/lib/imageio_ffmpeg/binaries/ffmpeg*.exe).FullName
$film='scripts/video_polish/film37'
if (Test-Path -LiteralPath $out) { throw 'Use an empty output path' }
New-Item -ItemType Directory -Path "$root/Paddock" | Out-Null
foreach ($item in 'Config','Content','Paddock.uproject') {
    Copy-Item -LiteralPath "$race/Paddock/$item" -Destination "$root/Paddock" -Recurse
}
& $py -B blender/film37/opening.py plan $root
pwsh -NoProfile -File blender/film36/shoot.ps1 -Root $root -Mode render -Job opening
& $py -B blender/film37/opening.py finish $root --out "$out/intro"
& $py -B "$film/overlay.py" $out --race $race --work D:/PaddockTests/JF1600/work --pitch 0.25 --sets ../work/AS34-courses --example "$out/compare.png"
& $py -B "$film/encode.py" $out --race $race --ffmpeg $ff
& $py -B "$film/encode.py" $out --race $race --verify-only
& $py -B -m unittest discover -s scripts/video_polish -p 'test_*37.py'
~~~

各コマンドの正常終了を確認する。`index.html` と `poster.jpg`、隊列図入りと編集用の2本を同じフォルダに置く。`overlay.json` は経路と図、`playback.json` は2本の再生時刻・映像・ハッシュの照合記録。発走直後の重なりは元の位置に小さな点を置き、番号を引き出して表す。上段には各コース固有の略図を使う。AS36 の上向き表示は旧版の再現時だけ `LegacyInset` を使う。

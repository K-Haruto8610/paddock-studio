# レース名と展開から清書・修正する

依頼は「マイルCSのモデル予想を清書して」「スプリンターズSの展開Aで、決勝線をもう少し寄って」の形で受ける。開催を一意に特定できれば年は省略できる。動作するのは、保存済みの事前予想と出馬表、開催情報、承認コース、描画環境がある開催。距離・会場・頭数・馬番・決勝線到達コマ・左右回りを依頼者に計算させない。

## 共通の入口

制作機の作業ツリー直下から実行する。新しいレースで過去のレース専用スクリプトを複製しない。利用するPythonは制作機の3.14環境。コースは隣の `work/AS34-courses`、UE原本は `D:/AS35`、新規出力は `D:/PaddockFilms` 内の別フォルダー。パスを変更する場合は `--sets`、`--archive`、`--out` で指定する。

~~~powershell
$py = '../paddock-venv/Scripts/python.exe'
$film = 'scripts/video_polish/make_film.py'
& $py -B $film 'マイルCS' 'モデル予想' --until plan
~~~

- 演出担当は `--until plan` で予想と出馬表を照合し、`job.json`、`direction.json`、`frames.json`、`overlay.json` を引き渡す。保存場所はコンソールに表示する。演出と撮影の進め方は[制作手順](video-regeneration.md)に従う。
- 開催や展開が曖昧な場合に限り `--list` で候補を確認する。レースIDまたは年付き名称、モデル予想、保存された展開A・B・Cに対応する。保存版を指定するときは `--pace` を使い、同じフォルダーの出走馬一覧と照合する。利用できない展開や天候の矛盾は明示する。別の予想や結果データで補わない。
- 撮影担当は演出の出力先を `--revise` に渡す。`--until preview` で場内、ゲート、各カット、先頭交代と決勝線を試写し `preview.jpg` を確認する。試写での馬やゴール板の見切れ、発馬機、芝やダートの接地、光、季節を点検する。UEで空中の降水や積雪の表現が必要な場合は別途仕上げる。
- 撮影条件が確定したら `--revise` に確定版のフォルダーを渡し、`--until` を省略して全編を出力する。新規のレース名・展開だけの指定も全編出力になる。両MP4、再生ページ、全コマ復号の記録を確認し、[標準納品](../video-polish.md#承認版と標準納品)に沿って通し再生する。既存の承認映像と公開予想はそのまま保持する。

## カメラだけを変える

~~~powershell
& $py -B $film --revise $original --zoom 決勝線 1.1 --until preview
& $py -B $film --revise $preview
& $py -B $film --verify $finished
~~~

`$original`、`$preview`、`$finished` はそれぞれ直前に保存された撮影フォルダー。元版の入力・走行座標のハッシュを照合し、別のフォルダーで作業する。モデルの読込や勝負服の照合には引き続き承認素材と登録DBが必要。旧AS36〜38の出力は専用形式のため、新方式で編集するときは対応する同じレース・展開を特定し、初回に保存予想と照合する。

`--zoom` は標準の画角に対する希望倍率。1より大きくすると寄り、小さくすると引く。場面名（決勝線、先頭交代、並走など）またはその回の `direction.json` のカット番号を使う。同じ指定は新しい値を優先し、番号指定を場面名より優先する。画面外や隊列図への干渉があれば倍率を抑え、実際の倍率を `applied_zoom` に残す。安全な構図がなければ撮影を止める。

[共通コマンド](../../scripts/video_polish/make_film.py) ／ [展開の解決](../../scripts/video_polish/racefilm/source.mjs) ／ [演出とカメラ](../../scripts/video_polish/racefilm/director.py) ／ [コマの時刻](../../scripts/video_polish/racefilm/clock.py) ／ [UE撮影](../../blender/racefilm/stage.py)

単体検査は `node --test scripts/video_polish/racefilm/test_source.mjs` と `python -I -B -m unittest discover -s scripts/video_polish -p 'test_*.py'` で行う。同じ指示を適用するために全開催を描画する必要はない。

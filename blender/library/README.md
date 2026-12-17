# 清書用の素材ライブラリ

Blender 5.3 / Cycles。モデル制作で一度作った形状・毛・縫い目・材質を、複数レースで共有する。[見た目の検収](../../docs/STYLE_GUIDE.md#清書用モデルの検収)を終えた版を[演出票](../../docs/runbooks/video-regeneration.md#演出票)に記載し、次の撮影セッションでリンクする。現在の採否は下の `check` で確認できる。

**競馬場の模型 09〜26 は全18組の v1 を採用**　[見本と試写を左右で比較](racecourse.html) ／ [18組の一覧画像](racecourse.png) ／ [採用記録と部品の使い方](#競馬場モデルの採用)

**2026-12-17　採用済みのモデル35点と天候6種**　[桜・イチョウ・モミジの各3型](../weather_data/index.html#trees) ／ [馬・植栽・走路の8点](../weather_data/index.html#models) ／ [競馬場の18組](racecourse.html) ／ [天候の比較](../weather_data/index.html#weather)

**平地GⅠ全24レースの配色を承認済み**　[ゴール板・横断幕の計48点](../race_review/g1/index.html)は上記13・22の配色違い。[開催別5組と標準開催場の19組](../race_review/README.md#ゴール板と横断幕の配色)を区別する。5場のスタンドは09・23に収録。コースは10・14・17・26を見本に、開催ごとの平面図と高低図に合わせて組み立てる。

**清書用の5場17経路を試写**　[全景と発走地点の34枚](../course_sets/index.html) ／ [全17経路の一覧](../course_sets/overview.png) ／ [読み込みと設備の交換手順](../course_sets/README.md)。通常開催のGⅠマスターIDから保存したセットを選べる。単体の採用記録とセットの見た目の判定は別に扱う。

![保存した馬、芝、直線ラチ、生け垣、松、広葉樹を別のシーンで組み合わせた試写](inspection.jpg)

上は毛足・接地・継ぎ目を確認するための[配置見本](../inspect_library.py)。被写界深度を切り、AgX と検査用の照明を使用。馬は原型の 0.76 倍、ほかは等倍。開催日の寸法、季節、背景配置、太陽、勝負服は未適用。

## 競馬場モデルの採用

2026-12-17、オーナーの「全部承認する」を受け、[09〜26の比較ページ](racecourse.html)で提示した Blender 5.3 / Cycles の18組をすべて採用。対象は提出版 `a5d887e35466b3ac112d685f6e485850b80c9766` の各 v1。[番号とモデル名の対応](../racecourse_views.py)に従い、各モデルの照合値を[採用台帳](approvals.json)に記録した。別のレース名、馬番、天候などに変更して生成したものはこの版と区別する。

**冬の裸枝**　[従来の承認見本](../../docs/style-check/trees/pass/proposal-3a.jpg)と[Web版の冬の試写](../../docs/style-check/felt/final-dirt.jpg)がある。[Web版](../../app/raceTrees.ts)では葉と花がともになくなると樹冠を消し、同じ個体の幹と枝を残す。[24](winter/v1/preview.jpg) は清書用の保存モデル `winter@v1`。裸枝の `Winter.Fan`、`Winter.Spire`、`Winter.Maple` と、落葉後の `Winter.TwigHedge`、常緑の `Winter.Box` を別々に配置できる。降雪の有無と落葉は別に判断する。

[![左は承認見本、右は保存した3Dモデルの試写](racecourse.png)](racecourse.html)

比較ページはリポジトリを手元に置いてブラウザーで開く。各組の左は[承認見本](../../docs/style-check/racecourse/README.md)、右は保存した `model.blend` を空のシーンにリンクした Cycles 試写。画像を選ぶと2倍で同じ位置を追える。「重ねる」で境界を動かし、左右キーで前後に移動できる。各項目から元画像とモデルを開ける。

モデルはメートル単位、Z が上。各フォルダーの `v1/asset.json` に寸法、部品数、材質、モデルと試写の SHA-256 を収録。ライブラリにリンクする名前は `PS.<フォルダー名>@v1`。見本用の複数型を分ける場合は、Blender の「リンク」で子コレクションを選び、コレクションインスタンスとして配置する。樹種ごとの根元、場別スタンドの床などを基準に置ける。撮影では採用台帳に照合した版を使う。

| 番号 | 取り出せるものと使用例 |
|---|---|
| [09](racecourse.html#09)・[15](racecourse.html#15)・[16](racecourse.html#16)・[23](racecourse.html#23) | [スタンドと観客](../library_src/grandstands.py)。09と10の遠景客は見本09に合わせた袖付きの小人形、15は立ち見も着席も木製の駒。16は小スタンドと電光掲示板を分けた。23の子は `Venues.Tokyo`、`Venues.Nakayama`、`Venues.Chukyo`、`Venues.Kyoto`。 |
| [10](racecourse.html#10)・[14](racecourse.html#14)・[17](racecourse.html#17)・[26](racecourse.html#26) | [全景と走路](../library_src/raceway.py)。10は09を縮小して配置した卓上模型。14は乾いた砂と湿った砂。17は勾配つきのカーブ、26は合流部。いずれも形と質感の見本で、実際の開催場の平面図や高低図との照合は別途行う。 |
| [11](racecourse.html#11)・[12](racecourse.html#12)・[13](racecourse.html#13)・[22](racecourse.html#22) | [発馬機・標識・幕](../library_src/trackside.py)。展示用の芝台は `DisplayBase`。11は4頭分、前後16枚の扉。対応する `Pin.*` のローカル Z 回転を 0 からカスタムプロパティ `outward_degrees` の角度（度）へ動かす。[全開時の試写](start_gate/v1/open.jpg)。 |
| [18](racecourse.html#18)〜[21](racecourse.html#21)・[24](racecourse.html#24)・[25](racecourse.html#25) | [植栽](../library_src/nursery.py)。樹木や生け垣は型ごとに独立。25の大木本体は `Landmark.GreatTree`。芝・ラチと遠景は別の子コレクション。 |

**レースごとの自動連動**　[出馬表からの試写と18組の積雪比較](../race_review/index.html) ／ [制作・読込手順](../race_review/README.md)。モデル制作時にレースIDを指定すると、出馬表と開催情報を照合し、11・12・13・16・22を別の出力先に一括生成する。撮影時は同じIDで保存済みの5組と天候を読み込む。承認済みの原型は保持する。[手動で表示を変えた旧試写](../race_variants/index.html)と下記の関数は造形点検用。モデルを開く際に外部フォントは不要。刺繍の再生成には Windows の `arialbd.ttf` と `yumindb.ttf` を使用する。

- 11は馬番と枠番を別々に渡す。並び順と頭数は入力列の順序と長さで決まる。色は枠番、数字は馬番で照合する。
- 12は発走看板の両面をレース距離に合わせる。残り距離のポール「2」「4」はそのまま使う。
- 13と22のレース名は同一にする。場名は13が「阪神」、22が「阪神競馬場」の形式。長い名称は13で縦書きの文字間隔を変え、22で改行する。[配色設定](../race_review/colours.html)で蹄鉄、場名札と紋章、左右の幕をレース別に変更できる。[生成と撮影](../race_review/README.md#ゴール板と横断幕の配色)で同じ設定を指定する。
- 16は芝・ダートと距離、晴・曇・小雨・雨・小雪・雪、良・稍重・重・不良を表示できる。未発表の欄は試写で「未定」と表示する。レースIDを指定した撮影では同じ天候を空と降水、[地表・樹冠・設備の積雪](../weather_data/README.md)にも反映する。

```python
# 制作時の呼び出し例。各関数は独立したコレクションを返す。
trackside.make_start_gate(cards=((1, 1), (2, 2), (3, 3), (4, 4)))  # 馬番、枠番
trackside.make_distance_signs(distances=("2", "4"), start="START 1600m")
trackside.make_finish_post(race="桜花賞", venue="阪神")
trackside.make_banners(venue="阪神競馬場", race="桜花賞")
grandstands.infield_for_race("芝", 1600, "晴", "良")
```

**検査と再試写**　リポジトリのルートで実行。 [番号対応](../racecourse_views.py) と [試写用スタジオ](../study_racecourse.py) を使用。18点とも 1536 × 1024、32サンプル、OptiX、被写界深度なし。14・17・25 は見本に合わせて走路の端まで画面に入れない接写。カメラ、照明、撮影台は保存モデルに含めない。

```powershell
$blender = 'C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'
python -B scripts/video_polish/asset_catalog.py check
python -B -m unittest discover -s scripts/video_polish -p test_assets.py
$keys = 'hanshin_stand@v1 racecourse@v1 start_gate@v1 distance_signs@v1 finish_post@v1 dirt@v1 spectators@v1 infield_board@v1 banked_turn@v1 zelkova@v1 evergreens@v1 shrubs@v1 seasonal@v1 banners@v1 venue_stands@v1 winter@v1 landmark@v1 starting_chute@v1'.Split(' ')
& $blender -b --factory-startup --python-exit-code 1 -P blender/build_asset.py -- verify @keys
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_trackside.py -- blender/library
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_race_labels.py
& $blender -b --factory-startup --python-exit-code 1 -P blender/check_racecourse_links.py
# 既存のライブラリに上書きせず、新しいフォルダーに制作・試写
$out = Join-Path $env:TEMP ("racecourse-" + [guid]::NewGuid())
& $blender -b --factory-startup --python-exit-code 1 -P blender/study_racecourse.py -- --device OPTIX --out $out --width 1536 --samples 32 09 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26
```

## 桜とイチョウの新版

[![保存版の桜とイチョウの A 型を並べた試写](../tree_studies/boa-v6/pair.jpg)](../tree_studies/boa-v6/pair.jpg)

**2026-12-17　桜 v6 とイチョウ v2 を各3型とも採用。** オーナーの「イチョウは完了」を下のフェルトのイチョウ3型に記録した。桜は[試写と判定](#桜の試写と判定)を参照。撮影時は[採用台帳](approvals.json)で版と内容を照合する。[樹種別の見本と検収方法](../../docs/STYLE_GUIDE.md#樹種別の形状) ／ [桜の拡大試写](../tree_studies/boa-v6/cherry.jpg)。下の各画像で単体試写を拡大できる。ID は保存した Blender コレクションへのリンク。

| A | B | C |
|---|---|---|
| [![桜 A](cherry/v6/preview.jpg)](cherry/v6/preview.jpg) | [![桜 B](cherry_b/v6/preview.jpg)](cherry_b/v6/preview.jpg) | [![桜 C](cherry_c/v6/preview.jpg)](cherry_c/v6/preview.jpg) |
| [cherry@v6](cherry/v6/model.blend)　1輪＋2枚 | [cherry_b@v6](cherry_b/v6/model.blend)　1輪＋2枚 | [cherry_c@v6](cherry_c/v6/model.blend)　1輪＋2枚 |
| [![イチョウ A](ginkgo/v2/preview.jpg)](ginkgo/v2/preview.jpg) | [![イチョウ B](ginkgo_b/v2/preview.jpg)](ginkgo_b/v2/preview.jpg) | [![イチョウ C](ginkgo_c/v2/preview.jpg)](ginkgo_c/v2/preview.jpg) |
| [ginkgo@v2](ginkgo/v2/model.blend) | [ginkgo_b@v2](ginkgo_b/v2/model.blend) | [ginkgo_c@v2](ginkgo_c/v2/model.blend) |

[桜](../library_src/cherry_v6.py)は、v5 の毛の密度を保ち、毛先を毛束の巻きに沿わせた。先に行くほど光が通る。[フェルトの五弁の花1輪と花びら2枚](../library_src/cherry_blossom_v4.py)は、付け根をボアに沿わせたまま中央をくぼませ、先端の切れ込みに沿って縁を立ち上げた。花芯は濃淡の異なる糸をより合わせ、放射状の刺繍の先に玉留めを置いた。[幹](../library_src/cherry_stock_v4.py)は明るい茶色のフェルトで、根元の針目の間隔を変えた。型ごとのシードで制作時に位置と角度を変え、同じ型の複製では配置を再現する。単独の花びらだけを使った桜 v2 は制作途中の試作。撮影用の版には含めない。

[イチョウ](../library_src/ginkgo_v2.py)は[根元が広がる短い幹](../library_src/tree_stock.py)に、厚みのある扇形の葉を前後と側面に計39枚重ね、葉脈を刺繍で表現した。

樹冠の[正面と側面の投影図](../tree_studies/boa-v6/crowns.html)と[実測値](../tree_studies/boa-v6/crowns.json)は毛羽と糸を省き、花びらと葉を含む。図の生成時に保存モデルから花びらの枚数と枝が樹冠に入るまでの長さも確認する。下の手順は試写専用。演出・撮影では採用済みの版だけを指定する。

### 桜の試写と判定

**2026-12-17　オーナーが桜 v6 の3型を「承認します」と回答。** 対象は毛先と花びらの反りを調整した [A](cherry/v6/preview.jpg)・[B](cherry_b/v6/preview.jpg)・[C](cherry_c/v6/preview.jpg) の Blender 5.3 / Cycles 版（提出版 `79f1c465a180071b3ed63de339f99986d7eb76b2`）。演出・撮影に渡す ID は `cherry@v6`、`cherry_b@v6`、`cherry_c@v6`。旧版には今回の承認を適用しない。

2026-12-17、オーナーが桜 v3 を不合格と判定。対象は [A](cherry/v3/preview.jpg)・[B](cherry_b/v3/preview.jpg)・[C](cherry_c/v3/preview.jpg) の3型。毛束を減らした後も太い糸が詰まって見え、色・陰影の重さ、花の厚み、幹の仕上げ、背景と床に差があった。比較用に残し、[撮影から除外](holds.json)した。

| 毛の密度を見直す前の v4 | 密度の基準となる v5 | 毛先と反りを調整した v6 |
|---|---|---|
| [![桜 v4](../tree_studies/boa/cherry.jpg)](../tree_studies/boa/cherry.jpg) | [![桜 v5](../tree_studies/boa-v5/cherry.jpg)](../tree_studies/boa-v5/cherry.jpg) | [![桜 v6](../tree_studies/boa-v6/cherry.jpg)](../tree_studies/boa-v6/cherry.jpg) |

v4 では毛がまだ詰まって見えるとの指摘を受け、v5 では六つの房に生える毛を約22%減らした。保存版の `Cherry.Panel0` から `Cherry.Panel5` まで、各房の `Curl`、`Down`、`Base`、`Nap` の曲線数を合計した値。花・幹の起毛と刺繍は含めない。[試作の比較条件](../../docs/archive/sakura-boa-20261217-prereg.md)。

2026-12-17、オーナーが v5 の毛の密度を了承。v6 は同じ布地、同じ位置に同じ本数を植えた。花びらは正面の輪郭を保ち、奥行きを変えた。[比較条件](../../docs/archive/sakura-tips-20261217-prereg.md)と[保存版の検査](../inspect_boa.py)を参照。

| 型 | v4 の本数 | v5 の本数 | v6 の本数 |
|---|---:|---:|---:|
| A | [372,903](cherry/v4/preview.jpg) | [291,255](cherry/v5/preview.jpg) | [291,255](cherry/v6/preview.jpg) |
| B | [383,867](cherry_b/v4/preview.jpg) | [299,031](cherry_b/v5/preview.jpg) | [299,031](cherry_b/v6/preview.jpg) |
| C | [383,460](cherry_c/v4/preview.jpg) | [299,035](cherry_c/v5/preview.jpg) | [299,035](cherry_c/v6/preview.jpg) |

比較には提供された接写「1000006071.jpg」を使い、[6項目](../../docs/STYLE_GUIDE.md#樹種別の形状)を確認する。単体試写は同じ照明とカメラで被写界深度を切り、上の拡大試写は窓光、床、被写界深度も含めて比較する。照明・壁・床・見本の名札はモデルに含めない。

## 初版の樹木と天候6種

[季節と天候の比較ページ](../weather_data/index.html)をローカルのブラウザで開く。晴・曇・小雨・雨・小雪・雪を同じカメラ、同じレース時刻で左右に並べて比較できる。操作と再現方法は[天候の設定](../weather_data/README.md)を参照。下は配置の試写。

| 満開の桜 v1（保留） | 紅葉したモミジ v1（合格） |
|---|---|
| [![春](../weather_data/inspection/spring.jpg)](../weather_data/inspection/spring.jpg) | [![秋](../weather_data/inspection/autumn.jpg)](../weather_data/inspection/autumn.jpg) |

各セルは単体試写。A は樹種名、B・C は樹種名に `_b`・`_c` を付ける。各フォルダに保存した形状は独立している。[正面・側面の輪郭図](../weather_data/inspection/crowns.html)と[測定値](../weather_data/inspection/crowns.json)で、重心や左右の裾の差を確認できる。

| 種類 | A | B | C |
|---|---|---|---|
| 満開の桜 | [cherry@v1](cherry/v1/preview.jpg) | [cherry_b@v1](cherry_b/v1/preview.jpg) | [cherry_c@v1](cherry_c/v1/preview.jpg) |
| 紅葉のモミジ | [maple@v1](maple/v1/preview.jpg) | [maple_b@v1](maple_b/v1/preview.jpg) | [maple_c@v1](maple_c/v1/preview.jpg) |
| 黄葉のイチョウ | [ginkgo@v1](ginkgo/v1/preview.jpg) | [ginkgo_b@v1](ginkgo_b/v1/preview.jpg) | [ginkgo_c@v1](ginkgo_c/v1/preview.jpg) |

桜とイチョウの初版は[当時の樹形の見本](../../docs/style-check/trees/pass/proposal-3c.jpg)に基づく比較資料。モミジは[葉の大小と棚の見本](../../docs/style-check/trees/pass/proposal-3h.jpg)と見比べる。モミジは [Web 用の形状値](../../app/treeShapes.json)に基づく大きな原型で、桜やイチョウとは等倍時の寸法が異なる。配置時は各版の実測高と保存プランの樹高から倍率を決める。

これらは特定の季節の固定モデル。使用前に[当日の開花・着葉状態](../../app/raceSeason.ts)を個体のずれ込みで照合する。葉桜、緑葉、落葉途中、裸枝などに適さない版は流用しない。ローカル版の自動植栽や開催日への自動割り当ては変更していない。

## 単体試写とモデル

**2026-12-17　オーナーが「01～08まで承認。」と回答。** [一覧の01〜08](../weather_data/index.html#models)に対応する下の8点をすべて v1 で[採用台帳](approvals.json)に記録した。対象は提出版 `85ef6530d9c27374ae1131591f3c7cde58336b7e` の Blender 5.3 / Cycles 用モデル。番号は画像の掲載順。

画像は各 `model.blend` のコレクションを空のシーンにリンクして撮影したもの。ファイルにはカメラや照明を含めない。単位は m、Z が上、地面は Z=0。反復間隔は毛先を含む外寸と異なるので、等倍での中心間隔 `pitch_m` を使う。

| 01 通常馬 | 02 メンコ付きの馬 |
|---|---|
| [![通常馬](horse/v1/preview.jpg)](horse/v1/preview.jpg) | [![メンコ付き](hooded/v1/preview.jpg)](hooded/v1/preview.jpg) |
| [horse@v1](horse/v1/model.blend)　前は +X。口と顔の縫い目、短い起毛、たてがみ・尾 | [hooded@v1](hooded/v1/model.blend)　目穴と頭頂の縫い糸、耳覆い、専用のたてがみ |
| **03 松** [![松](pine/v1/preview.jpg)](pine/v1/preview.jpg) | **04 広葉樹** [![広葉樹](broadleaf/v1/preview.jpg)](broadleaf/v1/preview.jpg) |
| [pine@v1](pine/v1/model.blend)　三段の濃緑の樹冠、高さ約 3.62 m | [broadleaf@v1](broadleaf/v1/model.blend)　三つに分かれた樹冠、高さ約 4.21 m |
| **05 生け垣** [![生け垣](hedge/v1/preview.jpg)](hedge/v1/preview.jpg) | **06 花壇** [![毛糸玉の花壇](flowers/v1/preview.jpg)](flowers/v1/preview.jpg) |
| [hedge@v1](hedge/v1/model.blend)　X 方向 3.40 m。端の毛束を重ねる | [flowers@v1](flowers/v1/model.blend)　X 方向 3.10 m。赤白の毛糸玉 80 個。低い側が −Y |
| **07 芝** [![芝](turf/v1/preview.jpg)](turf/v1/preview.jpg) | **08 直線ラチ** [![直線ラチ](rail/v1/preview.jpg)](rail/v1/preview.jpg) |
| [turf@v1](turf/v1/model.blend)　平坦部用。X・Y 両方向 4 m。裏地は地中に入れる | [rail@v1](rail/v1/model.blend)　直線用。X 方向 8 m。支柱の足が +Y 側。白い横木の中心は Z=1.10 m |

[植栽の毛並み・幹・生け垣の見本](../../docs/style-check/trees/pass/proposal-3.jpg)と[樹形の見本](../../docs/style-check/trees/pass/proposal-3c.jpg)を並べ、質感と形を別々に確認する。馬はプロジェクトに提供された実物写真と比較する。広葉樹は樹形の原型。現状の植栽だけで[全樹種・季節・個体差](../../docs/felt-course-tasks.md#f2-樹木と生け垣)をまかなうことはできない。花壇の配色、曲線部、勾配、場ごとの目印も使用条件を照合する。UE への変換と Web 用モデルは別途検収する。

## 素材を作るセッション

リポジトリ直下から実行する。下は松を改訂する例。`--out` 以下に新しい版を作る。[生成コード](../build_asset.py)はこの工程だけで使い、既存版を上書きしない。OptiX が使えない環境では `--device CPU` を指定できる。

```powershell
$blender = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
& $blender -b --factory-startup --python-exit-code 1 -P blender/build_asset.py -- build --device OPTIX --out outputs/pine-study pine@v2
```

1. 単体試写と使用距離の試写を見本と比較する。差を修正し、版を決めたら、生成された版のフォルダを丸ごとこのライブラリの該当 ID の下に追加する。例では松の `v1` の横に新しい版を置く。`asset.json` は寸法・部品数・材質・描画先と、モデルおよび単体試写の SHA-256 を含む。
2. 別のシーンで保存版の読み込み・反復配置を確かめる。下は各版の再検査。馬の検査では仮の衣装と一時的なテストデータを使い、承認台帳を書き換えない。
3. [台帳](approvals.json)に登録するのは実際にオーナーが採用した版だけ。キーを `pine@v1` などの版付き ID とし、値に `digest`（下の `check` が表示する64桁）、`date`（採用日、YYYY-MM-DD）、`record`（対象画像と採用判断をたどれる記録の所在）を持つオブジェクトを置く。変更後は再び照合する。旧版の承認は新版へ移さない。

```powershell
& $blender -b --factory-startup --python-exit-code 1 -P blender/build_asset.py -- verify horse@v1 hooded@v1 pine@v1 broadleaf@v1 hedge@v1 rail@v1 turf@v1 flowers@v1
& $blender -b --factory-startup --python-exit-code 1 -P blender/build_asset.py -- verify cherry@v1 cherry_b@v1 cherry_c@v1 maple@v1 maple_b@v1 maple_c@v1 ginkgo@v1 ginkgo_b@v1 ginkgo_c@v1
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_crowns.py -- --out outputs/crowns-review
& $blender -b --factory-startup --python-exit-code 1 -P blender/build_asset.py -- verify cherry@v6 cherry_b@v6 cherry_c@v6 ginkgo@v2 ginkgo_b@v2 ginkgo_c@v2
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_boa.py
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_crowns.py -- --textiles --out outputs/crowns-textiles
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_textiles.py -- --variant A --yaw 0 --device OPTIX --out outputs/crowns-textiles/pair.jpg
& $blender -b --factory-startup --python-exit-code 1 -P blender/inspect_textiles.py -- --variant A --portrait --yaw 0 --device OPTIX --out outputs/crowns-textiles/cherry.jpg
& $blender -b --factory-startup --python-exit-code 1 -P blender/library_src/plush_check.py
python scripts/video_polish/asset_catalog.py check
```

`candidate` は未判定、`approved` は採用記録と照合済み、`held` は[撮影対象外](holds.json)。保留と不合格の区別は各版の判断記録を参照する。[2026-12-17 の判断](../weather_data/README.md#2026-12-17)によりモミジ3型と天候6種を採用し、桜とイチョウの初版は各3型とも保留した。保留版は試写の比較にのみ残し、撮影に渡さない。`check` はファイルの整合性を確認する。毛足や造形の良否は画像で判断する。

## 演出から撮影への引き渡し

演出担当は[演出票](../../docs/runbooks/video-regeneration.md#演出票)のうち Cycles で使う全モデルを重複なく列挙し、[照合コマンド](../../scripts/video_polish/asset_catalog.py)の `ready` に渡す。UE で使う版は変換後の素材と承認記録を別途照合する。下は松と馬だけを使う例。いずれかが候補の間は停止する。

馬を改訂したときは、制作担当が姿勢・衣装の互換性を確認し、照合コマンドの `HORSE_VERSIONS` に対象の版を追加して上の馬の検査を実行する。未対応の馬は承認済みでも `ready` が止める。

```powershell
python scripts/video_polish/asset_catalog.py ready pine@v1 horse@v1
if ($LASTEXITCODE -ne 0) { throw '使用版と承認記録を確認してください' }
```

撮影担当は空のシーンで [Shoot](../asset_library.py) を一度だけ作り、全カットで参照を共有する。次はリポジトリ直下から起動する Blender スクリプトの例。`silks_path` は出馬表に対応する勝負服の PNG、`number_path` は背景が透明な馬番・馬名の PNG のパス。位置、角度、色は例示値で、実制作では保存したプラン・出馬表と対応させる。

```python
import sys
from pathlib import Path
import bpy

sys.path.insert(0, str(Path("blender").resolve()))
from asset_library import Shoot
from plush_actor import HorseActor

scene = bpy.context.scene
scene.render.engine = "CYCLES"
shoot = Shoot(["pine@v1", "horse@v1"])
work = Path(sys.argv[sys.argv.index("--") + 1])  # Blender 起動時に -- の後で素材の親フォルダを渡す
silks_path = work / "fabric" / "5-silks.png"
number_path = work / "horses" / "5-Mesh.png"
shoot.place("pine@v1", scene.collection, location=(3, 6, 0), yaw=0, scale=1)
horse = HorseActor(shoot, "horse@v1", scene.collection, name="entry-05",
                   coat="#b8773c", mane="#251e1b", blinker=False,
                   silks=silks_path, number=number_path)
horse.root.location = (0, 0, 0)
horse.pose(nod=0.03, legs=(-0.2, 0.2, 0.2, -0.2))
```

[HorseActor](../plush_actor.py) は馬ごとに姿勢と衣装を持ち、形状と毛を共有する。メンコ着用馬は演出票と読み込み一覧に `hooded@v1` を加え、同じキーで `blinker=True` と `hood="#b8343c"` など指定色を渡す。頭と脚は Web 側の絶対角度（ラジアン）。脚は左後・右後・左前・右前の順。回転は加算しない。

撮影では[清書手順](../../docs/video-polish.md)に沿って配置・照明・カメラ・レンダリングを調整する。指定版と見た目が異なる、必要な衣装や季節に対応できない、別の描画経路が必要な場合は該当カットと差を制作担当へ返す。

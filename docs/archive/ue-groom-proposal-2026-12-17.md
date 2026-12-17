# UE 標準 Groom の比較試験案

2026年12月17日整理。未実施の提案を[動画再生成の手順](../runbooks/video-regeneration.md)から退避。現行の撮影工程では馬体を Blender 5.3 Cycles で描画する。試験結果だけで本線を切り替えない。

**試験案・未実施。** 以下の対象、区間、回数、負荷上限は今回の提案。実測値でも確定要件でもない。結果を見る前に対象レース・展開・馬番・カット・開始終了フレーム・設定・しきい値を確定し、オーナーの指示で docs にコミットする。それまでは採否を出さない。結果を見て条件を変えた場合は次の試験として扱う。

### 対象と比較条件

- Windows 11、RTX 3070 8 GB、RAM 32 GB。導入済みの `D:\PaddockTests` 配下の `JF1600`、`JF_20261213`、`JF_Av3_UE59` から、対象の入力と対応を確認したプロジェクトを複製する。元のレベル・シーケンス・出力を上書きしない。Groom（HairStrands）と Alembic Groom Importer の有効状態を複製先で確認する。
- 寄りの横撮りと馬群が重なる追走を各1カット。各カットで計測開始時に画面内の馬体の投影面積が最大の馬を1頭選ぶ。同面積なら馬番順。1頭の全項目合格後だけ同じ順で上位3頭へ広げる。3頭を確認できないカットでは拡大を保留する。馬番を区間中固定し、残りは両条件で同じリボン近似。全馬の配置・姿勢・頭数を保ち、18頭一括のストランド化は試さない。
- A は全馬が現行 UE リボン、B は指定馬の体毛だけを Groom に置換してリボンを外す。C は同じ姿勢・画角の Cycles 本線を画質見本にする。A/B の解像度、カメラ、光、露出、背景、AA、LOD、サンプル、再生時刻を固定し、被写界深度は切る。正面光・逆光の同一姿勢も静止画で比較する。

### Blender から UE へ

1. **Neon・Blender**　複製した馬体の基準姿勢に短い Hair Curves を根元から毛先へ作る。目・蹄・たてがみ・尾・馬具・ゼッケンをマスクする。体毛だけを選択し、馬体と同じ原点・軸・単位で基準姿勢1コマを Alembic `.abc` の曲線として書き出す。長さ、幅、密度、描画曲線数、ガイドの扱い、書き出し設定を記録する。面やリボンに変換しない。
2. **Codex・受け渡し**　[UE の Alembic 仕様](https://dev.epicgames.com/documentation/unreal-engine/using-alembic-for-grooms-in-unreal-engine?lang=en-US)の `ICurves` として[取り込む](https://dev.epicgames.com/documentation/en-us/unreal-engine/importing-grooms-into-unreal-engine)。Groom Import Options で妥当性、グループ、Curve Count、Guide Count、軸と cm 換算を照合し Groom Asset を作る。幅は `groom_width` または曲線幅の読取値を確認する。Blender の直径を cm に直した値と照合し、半径との混同を防ぐ。メッシュ扱い、空、幅の欠落・既定値への置換、反転、寸法不一致なら停止し、書き出しを直して再取込する。
3. **Codex・追従**　[スキニングの設定](https://dev.epicgames.com/documentation/unreal-engine/hair-simulation-and-rendering-quick-start-guide-in-unreal-engine)で Support Compute Skin Cache を確認し、変更時は再起動。対応する馬体 Skeletal Mesh を対象に Groom Binding Asset を作り、馬体の Groom Component に Groom と Binding を割り当てる。Strands、物理シミュレーションなしで首・肩・脚の屈伸を確認する。対応メッシュや同じ変形を再現する手段がない場合は動作試験を止める。静止画だけで追従合格にしない。
4. **Neon・材質**　地布は[素材指定](../STYLE_GUIDE.md#素材ごとの指定)の粗さ0.9以上、Sheen、布目バンプ、縫い目を維持。毛は [Hair シェーディングモデルと Use with Hair Strands](https://dev.epicgames.com/documentation/en-us/unreal-engine/groom-materials-in-unreal-engine) を使い、馬ごとの毛色を共有する。短い毛先に逆光が乗り、地布や番号を覆わないようにする。色、粗さ、幅、根元・毛先の倍率を記録する。

### 測定と判定案

各カットの同じ**納品時間3秒間**（元の6秒間）を1920×1080で比較する。事前に出力 fps と区間を固定し、シェーダー準備後に各条件を1回ずつ計測外で描画する。A→B を3組、同じ Movie Render Queue 設定で順次実行する。別ジョブを並走させない。

| 項目 | 計測方法 | 試験合格案 |
|---|---|---|
| 画質・追従 | Hydrogen が A/B/C の静止画と全コマを等倍で比較。対象馬・部位・フレーム別に記録し、逆光の輪郭と地布をオーナーに提示 | B の毛穴状の点、硬い輪郭、ちらつき、毛根の滑り・浮き、貫通、番号や勝負服の隠れが各0コマ。短い毛羽の見え方にオーナー承認あり |
| 時間 | 各回の連番描画開始から最終コマ保存までの実秒数を出力枚数で割る。カット別に A と B の各3回の中央値を比較。[UE 統計](https://dev.epicgames.com/documentation/unreal-engine/stat-commands-in-unreal-engine)の `stat unit`、`stat gpu` で同区間の Frame・GPU 時間も別記 | B の秒/枚の中央値が A の1.25倍以下。試写 fps を書き出し時間の代用にしない |
| メモリと完走 | [nvidia-smi](https://docs.nvidia.com/deploy/nvidia-smi/) の `nvidia-smi --query-gpu=timestamp,name,memory.used,memory.total --format=csv -lms 200` で各実行の前から終了まで GPU 全体を記録。Windows のパフォーマンス モニターで使用可能 RAM も記録 | 各回の観測最小空き VRAM（total − used）が1,024 MiB以上、空き RAM が4,096 MiB以上。メモリ不足・クラッシュ・欠落コマ各0件 |

メモリの空きが上記の下限を割った時点、または描画エラーが出た時点で試験を中断する。各回の生ログ、設定、比較画像、検査表と判定を本線と別の出力先に保存。データ欠落や比較条件の差は判定保留。必須項目が1件でも未達ならその頭数は不採用とし、拡大を止める。全件を満たした頭数・カットだけを試験合格とする。全頭や別カットへ一般化せず、本線への採用は別途オーナーが決める。

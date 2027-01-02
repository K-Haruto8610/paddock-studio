# Paddock Studio

JRA平地GⅠの展開を予想し、3Dの馬で再生するWeb試作。予想は、馬柱を学習したLightGBM（v2.0）と、それを事前に使うシミュレーター（v4）。
回収率・的中率は目的にも評価指標にも含めない。

## 現在の実装
- [AI単独と田原25%の展開別比較](docs/tahara25.md)。2026年朝日杯FSから、対象レースの発走前に両版を保存し、成績確定後に3・4角の隊列を採点する。動画の選択・公開は独立。
- 指定フォルダのmykeibadbを読み取り専用で利用。DBの更新・変更は行わない。
- 各角の正規化通過順位4モデルと上がり3Fモデル。
- 完全な出走頭数と有効な馬名・レース名を持つデータを選別。
- 2025年8月までで学習、9〜12月で時系列検証。推論用は2025年末までで再学習。
- 2026年のGⅠ21レースを掲載。2026-12-06のチャンピオンズカップ以後の公開は v4、それより前の19レースは v2.0 のまま。対象レースの結果は特徴量や学習に入れない。
- 過去走は対象日より前だけ（v2.0：相手補正レーティング `rating_pre` も前日までの結果だけ。`scripts/rating_index.py`）。展開予想モデルの各角の順位・馬身差・内外と上がりは全過去走の指数加重平均（v1.9、α=0.2）、その他は最大5走。オッズ、人気、払戻をモデルに渡さない。
- 毛色・馬番・馬名・ブリンカー（メンコ。色は馬名から決まる馬ごとの色）を表示。馬具不明は未取得として扱う。
- 3D再生、シーク、速度変更、馬群追尾カメラ（ドラッグで手動、「馬群を追尾」で復帰）、馬柱の閲覧。
- コースの描画：芝（刈り目）・ダート（ハロー跡）・地面は手続き生成のテクスチャ、走路の縁は法面で地面につなぐ。内外ラチは支柱が外側から腕を出す形、200mごとのハロン棒、発馬機（仕切り・枠・車輪）（`app/scenery.ts`）。ゴール板はGⅠ当日風の装飾（レース名と日付の入った蹄鉄型アーチ、鏡付きの決勝標、競馬場名の標識、内ラチ沿いの花壇と横断幕）で、配色はレースIDから決まるレースごとの色。実在の装飾の再現ではない独自デザイン（`app/goalBoard.ts`）。
- シークバーの背景にJRA公式の高低断面図を表示し、レース全体のどこを走っているかを示す。バーの向きはスタンドから見た馬の進む向きに合わせ、左回りは左→右、右回りは右→左（スタートが右端、ゴールが左端）。
- 実績再生とモデル予想を切替。実績は別ファイルreplays.jsonから読み込み、予測特徴量には渡さない。
- 実績再生は各角通過順位・入線順位に一致するよう補間。未観測コーナーを省略し、直線も入線順位まで変化する。
- 滑らか再生の動画はH.264・60fpsで、解像度に応じて約3〜14Mbpsの可変ビットレートで生成する。保存済み動画は「作り直す」で新しい設定を適用できる。
- 滑らか再生：再生バーの「滑らか再生を生成」で、いま表示中のレース・再生データ・カメラ・再生速度・天候の3D映像を1コマずつ書き出し（書き出し画質・60fps・画面の大きさと画素密度に合わせたH.264）、PCのフォルダーに保存して動画で再生する（`app/prerender.ts`）。保存先は初回の生成時（または「フォルダーを選ぶ」）に選んだフォルダーで、ブラウザーが覚えておく（IndexedDB）。ファイル名は `日付_レース名_再生データ_カメラ_速度_天候_キー12桁.mp4`。次回以降の訪問でブラウザーがアクセス許可を求めたら「許可する」で読み込める。フォルダーを選ぶと、それまでブラウザー内（OPFS）に保存していた動画はそのフォルダーへ移す。フォルダーを選べないブラウザーでは従来どおりブラウザー内（OPFS）に保存する。「すべて削除」はこのアプリが作った名前の動画だけを消し、フォルダー内のほかのファイルは残す。実績再生でも使える。同じ条件に戻ると保存済みの動画をすぐ読み込む。条件を変えると別の動画になる（無ければ3Dをその場で描く）。再生中はシークバー・隊列が動画の時刻に合わせて動き、一時停止・シークは動画のコマで表示する。映像をクリックすると3D表示に切り替わり（回転・拡大・馬の選択）、再生ボタンで動画に戻る。動画には馬名ラベルの選択表示を含めない。保存した本数・容量の表示と「作り直す」「すべて削除」あり。データはサーバーに送らない。3D表示の見た目を変えたら `PRERENDER_VERSION` を上げて古い動画を使わないようにする。H.264のWebCodecsが必要（Chrome・Edge）。

## 文書の索引

従う順番は `AGENTS.md` の 0 節。

| 知りたいこと | 文書 |
|---|---|
| 作業の決まり、公開の手順 | [AGENTS.md](AGENTS.md) |
| 1件ずつ作業を引き継ぐ | [現在の進捗](https://github.com/K-Haruto8610/paddock-studio/tree/task-progress) ／ [次のセッション](NEXT_SESSION.md) ／ [13件の手順](tasks/README.md) ／ [依存関係の図](tasks/workflow.md) ／ [更新と引き継ぎ](tasks/progress.md) |
| 展開予想の再設計、作る順番、採否の条件 | [設計](docs/forecast/design.md) ／ [展開が着順に効く大きさの測定 2027-01-02](docs/forecast/2027-01-02-chain-probe.md) |
| K2 最初の角の並びの予測 2027-01-02 | [事前登録](docs/forecast/2027-01-02-first-corner-prereg.md) ／ [履歴補充の登録](docs/forecast/2027-01-02-first-corner-2-prereg.md) ／ [交差検証・固定案の採点（不採用）](docs/forecast/2027-01-02-first-corner.md) |
| K2 2 回目　ゴールの段にも同じ情報を渡す 2027-01-02 | [事前登録](docs/forecast/2027-01-02-first-corner-try2-prereg.md) ／ [固定案 P2 の採点と展開別の勝率（次へ進む）](docs/forecast/2027-01-02-first-corner-try2.md) |
| 単勝人気との差の診断 2027-01-02 | [どの情報が足りないか](docs/forecast/2027-01-02-market-gap.md) |
| K4 能力の情報 2027-01-02 | [事前登録](docs/forecast/2027-01-02-ability-prereg.md) ／ [1 回目（該当なし）](docs/forecast/2027-01-02-ability.md) ／ [2 回目の登録](docs/forecast/2027-01-02-ability-try2-prereg.md) ／ [採点の計算式](docs/forecast/2027-01-02-ability-scoring-prereg.md) ／ [2 回目：Q3 の固定と採点（次へ進む）](docs/forecast/2027-01-02-ability-try2.md) |
| K11 強い馬の勝率 2027-01-02 | [診断](docs/forecast/2027-01-02-sharpness-diagnosis.md) ／ [事前登録](docs/forecast/2027-01-02-sharpness-prereg.md) ／ [Q4 の固定と採点（次へ進む）](docs/forecast/2027-01-02-sharpness.md) |
| K3 4 角の並び 2027-01-02 | [診断](docs/forecast/2027-01-02-corner4-diagnosis.md) ／ [事前登録](docs/forecast/2027-01-02-corner4-prereg.md) ／ [1 回目（該当なし）](docs/forecast/2027-01-02-corner4.md) ／ [2 回目の登録](docs/forecast/2027-01-02-corner4-try2-prereg.md) ／ [2 回目（該当なし）](docs/forecast/2027-01-02-corner4-try2.md) ／ [最後の 1 回の登録](docs/forecast/2027-01-02-corner4-try3-prereg.md) ／ [採点の補足](docs/forecast/2027-01-02-corner4-scoring-prereg.md) ／ [Q5e の固定と採点（採用）](docs/forecast/2027-01-02-corner4-try3.md) |
| K6 2027 年の競走で確かめる | [事前登録](docs/forecast/2027-01-02-forward-prereg.md) ／ [Q5e-27 の固定](docs/forecast/2027-01-03-forward-freeze.md) ／ [予想を作る道具](docs/forecast/2027-01-03-forward-tools.md) |
| 馬同士の動きと展開予想 | [開発方針](NEXT_SESSION.md#展開予想の開発方針) ／ [3頭の進路と検証の例](tasks/reference.md#展開予想) |
| 改修の分担、事前登録、分野別の検収と停止条件 | [改修ハーネス](docs/change-harness.md) |
| エージェントの起動前検査、機械用委任票、実行証拠と署名 | [PC からの起動と独立検収](docs/agent-discipline.md) |
| 運用の点検（PC の掃除、ワークフローのレビュー） | [掃除 2026-12-16](docs/cleanup-2026-12-16.md)、[レビュー 2026-12-16](docs/review-agent-workflow-2026-12-16.md)、[Opus と Astra の議論と合意案 2026-12-16](docs/debate-opus-astra-2026-12-16.md)、[合意案の実装 2026-12-17](docs/workflow-consensus-2026-12-17.md) |
| 残っている作業、有効な決定 | [AGENT_TASKS.md](AGENT_TASKS.md) |
| 設計の理由と方針 | [design-guideline.md](docs/design-guideline.md) |
| v2.0 と公開 JSON の形式、出馬表 | [pace-model.md](docs/pace-model.md) |
| 正式予想の年上限と対象日 | [K0 の修正、2026 年 3 戦の照合、年境界の試験と固定版の切り替え案](docs/year-rollover.md) |
| 保存済みの過去走の表 | [K8　12/27 までの 299 戦追加、既存行の差と 5 戦の予想比較。当日用は未変更](docs/table-refresh.md) |
| v4 の設計と今の形 | [design](docs/race-simulator-v4-design.md)、[a](docs/race-simulator-v4-a.md)、[b](docs/race-simulator-v4-b.md)、[c](docs/race-simulator-v4-c.md) |
| v4 の診断（隊列長、季節、学習の上限） | [cohesion](docs/race-simulator-v4-cohesion.md)、[P10](docs/race-simulator-v4-p10.md)・[季節](docs/race-simulator-v4-p10-season.md)・[散らばり](docs/race-simulator-v4-p10-spread.md)、[P7](docs/race-simulator-v4-p7.md)、[採用方針](docs/approved-review.md)、[続き](docs/followups-2026-12-13.md) |
| 展開別予想、What-If | [regime-design.md](docs/regime-design.md)、[jf-regime-release.md](docs/jf-regime-release.md)、[スプリンターズS 2026（全体適用の初回）](docs/sprinters-2026-regime-video.md)、[whatif-results.md](docs/whatif-results.md) |
| 過去の実験と不採用の理由 | [model-history.md](docs/model-history.md)、[F1〜F3](docs/feature-results-f1-f3.md)、[調教](docs/training-signal-t2.md)、[標高・気象・休養](docs/queue-results.md) |
| 黙って既定値で進む箇所の点検 | [strict-inputs-2026-12-14.md](docs/strict-inputs-2026-12-14.md) |
| 各馬ラップ（公式／放送の模式図） | [T1 報告](docs/laps-official/T1-report-2026-12-09.md)、[ペース応答](docs/laps-official/pace-response-table.md)／[検証](docs/laps-broadcast/validation.md)・[手順2](docs/laps-broadcast/step2.md)・[手順3](docs/laps-broadcast/step3.md)・[横位置](docs/laps-broadcast/lateral-step2.md) |
| 外部データ | [external-data-t5.md](docs/external-data-t5.md) |
| 3D の見た目、残っている作業、検証 | [STYLE_GUIDE.md](docs/STYLE_GUIDE.md)、[felt-course-tasks.md](docs/felt-course-tasks.md)、[felt-check.md](docs/felt-check.md)、[定点](docs/visual-baseline/README.md) |
| 勝負服のゼッケン | [owner-silks.md](docs/owner-silks.md) |
| 動画の再生成と清書 | [モデル制作・演出・撮影の引き渡し](docs/runbooks/video-regeneration.md)、[清書用の素材ライブラリ](blender/library/README.md)、[承認版と標準納品](docs/video-polish.md#承認版と標準納品)、[Blender と UE](docs/video-polish-ue59.md)、[中京・左回りの全工程](blender/film38/README.md)、[阪神・右回りの導入と隊列図](blender/film37/README.md) |
| 終わった指示と引き継ぎ | [archive/](docs/archive/README.md) |

## 実行
```
npm run dev
npm run test:ci                          # DB なしでできる検査（CI と同じ）
npm test                                 # DB を使う検査も含む全部
npm run build
```
**予想の作成と公開は `AGENTS.md` の 3 節の手順（`fetch_entries.py` → `publish_race.py`）だけを使う。** 下は個別に使う道具。
```
python scripts/validate_g1_master.py     # GⅠマスター(data/g1_races.json)とDBの照合
python scripts/export_replays.py         # DBの実績 + data/results/<RACE_CODE>.json（DBの行が使えないレースの手入力結果）
python scripts/digitize_jra_courses.py   # JRA図面の読取（references/jra → app/courseData.ts, public/courses）
node scripts/check_visual_frames.mjs     # 同じ瞬間が同じ画素になるか（開発サーバーと、ポート9234のChromeが要る）
```
Pythonの環境は `docs/python-env.md`。KEIBA_SOURCE環境変数で既存mykeibaのパスを指定できる。認証情報は既存設定をメモリー内で参照し、生成物には含めない。
モデルはmodels/、Web向け予想データはpublic/data/。

## 重要な未実装事項
- DB は 2020 年以降がそろっている（2026-11-19 までに取り込み直した）。出走頭数が合わないレースは掲載対象外。
- 出馬表はJRA公式の公開ページ（枠順確定後）が出るまで取得できない。登録段階（馬番・騎手なし）は保存のみで予想は出さない。
  出走取消の実カード上の表記はまだ実物で確認できておらず、「取消」「除外」の文字列検出と変更情報・前回との差分で判定している。
- 内柵設定（A〜Dコース）ごとの差分。発走地点・引込線・外→内は `app/raceRoutes.ts` の表（平面図ラベル出典付き）でGⅠ全レース分を再現（東京3本・京都マイルCS・阪神宝塚記念の引込線、中山有馬記念の外→内）。GⅠ以外の距離は周長−距離の本線上発走で近似し、表にない13/14/19/20は距離のみから経路を作る。引込線の幅・路面は走路幅の仮定で、コース切替は40mで混ぜる。図面の引込線は本線のラチに角度をもって当たる（東京2,000mで約22°）ため、そのまま走らせると合流で外へ折れる。引込線の終盤は本線の向きに接する曲線に描き直し、直線の延長にある引込線（京都1,600m・阪神2,200m・東京ダート1,600m）は合流点を本線の先へ送る（`pocketJoin`）。このため走行ラインは図面の引込線から最大十数m内へ寄り、引込線の芝は走行ラインに沿っても敷く。
  全GⅠ開催場（東京・中山・京都・阪神・中京）を公式平面図・周長・高低断面図から立体化。東京は手動読取、他場は scripts/digitize_jra_courses.py による自動読取（references/jra/README.md）。図面読取誤差があるため測量座標ではない。
- 観測点間の実際の連続座標・追い抜き位置・時刻。コーナー通過時刻の記録がないため地点間は滑らかに補間。
  モデル予想の直線は4角位置と予想上がり3Fによる相対前進量を補間する。別途学習した着順予測ではない。
- 十分な過去走データの充足（初出走・海外馬は履歴なしで予想）。
- モデルの位置予測は回帰値で、表の「番手相当」は重複する。3Dでは予測値順で並べる。

## コース出典（確認 2026-11-08）
- https://www.jra.go.jp/facilities/race/tokyo/course/index.html
- https://www.jra.go.jp/facilities/race/nakayama/course/index.html
- https://www.jra.go.jp/facilities/race/chukyo/course/index.html
- https://www.jra.go.jp/facilities/race/kyoto/course/index.html
- https://www.jra.go.jp/facilities/race/hanshin/course/index.html

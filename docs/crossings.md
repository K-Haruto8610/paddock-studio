# 順2　通過記録の分離と全試行の照合

2026-12-31　関連 Issue #7・#15。**架空の6頭を走らせた512本すべてで、通過記録、着順、展開別の集計と乱数の終了状態が変更前と一致した。** 比較対象は研究版 #56。実際の競走の予想精度は評価していない。

## 変更した処理

[走行仕様](race-simulator-v4-c.md#1-現在の走行と出力)の通過記録を [crossings.py](../scripts/v4/crossings.py) に移した。[Sim.simulate](../scripts/v4/simulator.py) は競走ごとに記録用の関数を作り、全馬を同時に進めた直後に呼ぶ。通過時刻と横位置は走行側と同じ配列に書き込む。先頭が標識を越えて更新したペースは次の秒から方策が参照する。

例えば、1秒で8m進む馬がゴールの4m手前にいたら、残りの所要時間は0.5秒。ゴールで打ち切った後の移動距離を分母にすると1秒になってしまう。移設後も打ち切る前の進みを使い、ちょうど標識に届いた馬は次の秒に再記録しない。`Sim._finish` はこれまでと同じ引数で `crossings.finish` を呼び、各馬のゴール秒から同じ試行・同じ馬の残り600m通過秒を引く。

## 入力と版

- [事前登録](crossings-prereg.md) は `f4923194e3c746e404afa18b792db8aded88235f`。基準は `12be83ad02bbfaf3c3ba9fcaef22ed37e6d41bf3`、[全数照合](../tests/check_crossings.py)を固定した版は `e26b8db6004f6587d8989ca9e81e8771436d2b3e`。この2版で変更前を再現してから、走行の2ファイルを `fc662a4a818dfabec6508ff595714552e8f614d2` で分離した。[境界試験](../tests/test_crossings.py)と[構文木の照合](../tests/check_crossings_source.py)は `1e30da796ff1f1590fa920992d60dc8751553922`。
- [合成入力](../tests/test_interaction.py) は架空の出馬表 `2099123100000001` と固定方策、統計量は合成した発走前の参照101件と着差換算表を使う。展開事前は [regime-model.json](../models/regime/regime-model.json) の Git blob `514ee26b599faa8d212a9e2c6aa63d0d3190690d`。入力を手で補った箇所はない。
- 1,600m（場5・コース11）と1,700m（場1・コース10）で `base` と `sustain` を通常走行と展開別で比較。8条件それぞれ `default_rng(42)` で64本。介入・当日負荷なし。

## 検査結果

| 照合 | 対象 | 結果 |
|---|---|---|
| 全数比較 | 512本、延べ3,072頭 | 8組の記録でバイト単位の差が0件 |
| 通過・上がりの単体試験 | 途中の観測点、1秒内の複数通過、先頭と後続、各馬の上がりと不正な始点 | 4件を実行し失敗0件 |
| 演算の順序 | 分離した2か所を元の位置に戻して比較 | 移設前後のシミュレーターの構文木が一致 |
| 既存の展開別試行 | 保存形式と集計の回帰試験 | 7件を実行し失敗0件 |

全数比較は各秒の位置・進路・外回り分と、全地点の通過原時刻・横位置、各角の順位と秒差、上がり・ゴール・着順、走行距離、余力・再加速を含む。走行の返り値全体、通常の代表と分布、展開別の所属・確率・本数・上位3形の代表と表示、乱数の前後状態も比較した。配列は型・形状・全要素のバイト列を記録した。

## 再実行

完全なGit履歴と[制作機のPython環境](python-env.md)を使う。実行時は Windows x64、Python 3.14.3、NumPy 2.4.4、pandas 3.0.2、PyTorch 2.15.0+cu132。下の一覧の `argv` をリポジトリ直下で実行する。全数比較は基準と提出版を別々の一時領域に展開して走らせ、各条件のSHA-256を表示する。両方の記録を残す場合は `tests/check_crossings.py` に `--save` と新しい保存先を渡す。

```paddock-checks
{"id":"crossings-all","env":"machine","argv":["python","-I","-B","-X","utf8","tests/check_crossings.py"],"inputs":[]}
{"id":"crossings-unit","env":"machine","argv":["python","-I","-B","-X","utf8","-m","unittest","discover","-s","tests","-p","test_crossings.py"],"inputs":[]}
{"id":"crossings-source","env":"ci","argv":["python","-I","-B","-X","utf8","tests/check_crossings_source.py"]}
{"id":"crossings-trials","env":"ci","argv":["python","-I","-B","-X","utf8","-m","unittest","discover","-s","tests","-p","test_workflow_regime_trials.py"]}
```

`product-ci` は全履歴を取得する。構文木の照合は移設時の2版に限定し、その後の走行を固定しない。数値計算用の依存パッケージが必要な2件は制作環境で実行する。保存済み4群の別検査は制作機内で扱い、この表に含めていない。提出版の独立検査と相互査読はPRで記録する。隊列や負荷の調整、学習、当日版の切り替え、公開は行っていない。

# Python 環境（Issue #13、2026-12-13）

3.10（OpenCV）と 3.14（本体）の二重化をやめ、**Python 3.14 の 1 つの仮想環境**で全部動かす。

```powershell
py -3.14 -m venv C:\Users\jouza\Downloads\horserace_yosou\paddock-venv
C:\Users\jouza\Downloads\horserace_yosou\paddock-venv\Scripts\python.exe -m pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
C:\Users\jouza\Downloads\horserace_yosou\paddock-venv\Scripts\python.exe -m pip install -r requirements.txt
```

置き場所はリポジトリの外（映像のフォルダと同じ並び）。ワークツリーが増えても共用できる。この PC には作成済み。
DB を使うスクリプトは、これに加えて `mykeiba` のソース（`KEIBA_SOURCE`）が要る。

## 制作機の並列数

普段のコマンドはそのまま使える。各工程の開始時に [空きメモリを確認](../scripts/production_memory.py) し、Windows が認識する物理メモリが60 GiB以上、空き物理メモリと追加でコミットできるメモリがそれぞれ24 GiB以上、利用できる論理CPUが16以上のときに並列数を増やす。

| 工程 | 条件を満たす場合 | それ以外・取得不可 |
|---|---|---|
| 予想の前処理 | 出走馬とペースの予想を同時実行 | 順番に実行 |
| 清書の画像合成 | 8スレッド | 2スレッド |

前処理が両方成功してから v4 を実行する。出馬表指定時は全過去走を学習用に展開する作業を省き、出走馬ごとの履歴を従来と同じ式で集計する。学習、保存フレームの再現、Blender・UEの描画条件、動画エンコードは変えない。

他の作業を優先したいときは、そのターミナルで `$env:PADDOCK_LOW_MEMORY='1'` を設定すると従来の並列数になる。`Remove-Item Env:PADDOCK_LOW_MEMORY` で自動判定に戻る。[比較条件](production-memory-prereg.md)

## 確かめたこと

| 対象 | 結果 |
|---|---|
| `scripts/broadcast/schematic.py`（clock → templates-ref → track → laps、映像から通し） | フェブラリーS・マイルCS で、全馬の通過時刻・欠け・発走時刻が保存値と**完全に一致** |
| `scripts/v4/c_eval.py diagnose`（10 レース） | 従来の 3.14 と出力が**バイト単位で一致** |
| `scripts/training_signal.py` | 最後まで動く（約 3 分） |
| `scripts/laps/pace_response.py` | 動く。出力に差なし |
| DB への接続 | 動く |
| 全スクリプトの import | 足りないパッケージなし（`backend` は mykeiba のソース） |

## OpenCV は 4.11.0.86 から上げない

5.1.0 でも動くが、測定値が変わる：マイルCS で最大 0.33 秒ずれ、欠けの有無が 3 か所変わった（フェブラリーS は 0.001 秒以内）。同じコードを旧 3.10（4.11）で動かすと保存値と完全に一致したので、
原因は OpenCV の版。上げるときは、測定済みの全レースを測り直して JC・CC の公式ラップとの照合からやり直す。

古い記録の `py -3.10 -I …` は、そのまま動くが、新しい作業ではこの環境の python に読み替える。

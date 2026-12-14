# 横位置の読み取りの手順書 v3（読み取る人・エージェントへ。2026-12-14〜）

新しい読み取りはこの手順だけで行う。v2.1（`lateral-step2-reader.md`）は、既にある 20 レースの記録がどう読まれたかの控え。

**v2 との違い**：読み手は**画面で見えたことだけ**を書く。どちらが内か、どれだけ確かかは書かない。`scripts/broadcast/lateral_rules.py` が決める。
「迷ったら使わない」「確信があるとき」のような、読み手によって変わる条件は、下の条件に置き換えた。**条件を 1 つでも満たさないものは書かない。**

## 1. 開いてよいもの

`outputs/broadcast/lateral-ref/<CODE>/` の `card.md`・`sheet_*.jpg`・自分で作る `crop_*.jpg` と、この手順書だけ。ほか（`outputs/broadcast/<CODE>/`、
`data/laps-broadcast/` の自分の出力以外、`docs/laps-broadcast/` の他の文書、映像ファイル）は開かない。

```bash
python -I scripts/broadcast/lateral_ref.py crop <CODE> <秒> [x0 y0 x1 y1]
```

## 2. フレーム

- 最大 8。互いに 4 秒以上離す。
- `camera_run`：切り替わらずに続いている 1 本のカメラに 1 つの整数を付ける（画が切り替わったら次の番号）。同じ番号から 3 フレームまで。
- `sheet_*.jpg` を時刻の早い順に見て、下の 3〜4 の条件を満たす組が 1 つでも取れるフレームを、上の制限の中で早い順に採る。組が多そうな画を選び直さない。

## 3. 馬の特定（`id_basis`）

| 値 | 条件 |
|---|---|
| `number` | そのフレームか、同じ `camera_run` の前後 2 秒以内で、ゼッケンの数字が全桁読める |
| `cap_unique` | 帽子の色が読め、`card.md` でその枠の馬が 1 頭だけ |
| `cap_silks` | 帽子の色と、胴の色・袖の色の**両方**が読め、`card.md` で同じ組み合わせの馬がほかにいない |

黄（5 枠）と緑（6 枠）、黄と橙（7 枠）は見分けがつかないことがある。この 3 色の帽子は `cap_unique` にせず、`cap_silks` か `number` だけを使う。
どの条件も満たさない馬は書かない。

## 4. 組

2 頭の頭（鼻先）の前後の差が 1 馬身以内のときだけ書く。`head_gap`：半馬身以内なら `half`、1 馬身以内なら `one`。

| basis | 条件 |
|---|---|
| `abreast` | 2 頭の頭が両方見えている |
| `occlusion` | 横からの画（`infield`・`outside`）で、a が b の体の一部を隠しているか、その逆。隠している馬が前にいる場合は書かない |

`a_side`：馬番 a の馬が、b から見て画面のどちら側にいるか。**内外に読み替えない。**

| camera | 決め方 | a_side |
|---|---|---|
| `front` | 馬の顔が見え、カメラに近づいてくる | `left`・`right`（画面の左右） |
| `behind` | 馬の尻が見え、カメラから遠ざかる | `left`・`right` |
| `infield` | 横から。内ラチが馬の手前にある | `near`・`far`（カメラに近い・遠い。隠している方が `near`） |
| `outside` | 横から。内ラチが馬の向こうにある | `near`・`far` |

- 横からの画で内ラチが見えないフレーム、上の 4 つのどれにも当たらないフレームは使わない。
- `front`・`behind` は `half` だけを書く（望遠は前後が詰まって見え、v2 で一致率が 0.84 と低かったため）。
- `on_rail`：馬の脚と内ラチの間に芝・ダートの地面が見えない馬。内ラチが見えないフレームでは空にする。

## 5. 出力と確認

`data/laps-broadcast/lateral-ref/<CODE>.json`（2 人目は `<CODE>.reader-B.json`）

```json
{"race_code": "<CODE>", "reader": "<識別名>", "read_at": "<ISO 時刻>", "protocol": "v3",
 "frames": [{"race_sec": 59.0, "camera_run": 3, "shot": "side", "camera": "infield",
   "identified": [{"number": 2, "id_basis": "number"}, {"number": 9, "id_basis": "cap_silks"}],
   "pairs": [{"a": 2, "b": 9, "basis": "occlusion", "a_side": "near", "head_gap": "half"}],
   "on_rail": [2], "note": "切り出した範囲"}]}
```

`shot`：`straight_front`／`side`／`corner`／`other`（集計の見出し。判定には使わない）。

```bash
python -I scripts/broadcast/lateral_ref.py validate <CODE>
```

**OK が出るまでが読み取り。** 反していると出たら、画を見直して条件に合わない項目を**消す**（合うように書き換えない）。

## コードが決めること（読み手は書かない）

- 内外：`camera` と、`races.json` のトラックコードで決まる回りから。
- 確からしさ：両方の馬が `number` か `cap_unique` で、`head_gap` が `half` なら high、ほかは mid。
- 停止：出走していない馬番、一巡する内外、`on_rail` の馬の内に別の馬、フレームの数・間隔・カメラの上限。

v3 の確からしさは v2 の読み手の判断とは別の定義なので、**high だけの一致率を v2 と v3 で比べない**。

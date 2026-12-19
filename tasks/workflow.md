# 13件の作業と依存関係

[図をSVGで開く](workflow.svg)　／　[番号から手順を探す](README.md)　／　[進捗と引き継ぎ](progress.md)　／　[次の1件に戻る](../NEXT_SESSION.md)

GitHubで各手順を開くには[番号別の一覧](README.md)を使う。SVGをローカルで開くと図の箱からも移動できる。

上の3つが入口。**番号の付いた箱1つが1セッション**。矢印には次に渡すものや開始条件を示した。点線は朝日杯FSを動画にするときだけ使う。

```mermaid
---
config:
  theme: base
  themeVariables:
    fontFamily: '"Yu Gothic UI", Meiryo, sans-serif'
    fontSize: 16px
    lineColor: "#53647B"
    edgeLabelBackground: "#ffffff"
    textColor: "#273752"
  htmlLabels: false
  themeCSS: '.edgeLabel rect { opacity: 1 !important; } .edgeLabel text { font-size: 14px; } .node text { font-weight: 600; }'
  flowchart:
    nodeSpacing: 48
    rankSpacing: 38
    curve: basis
    padding: 16
---
flowchart TB
    accTitle: 予想開発・当日予想・清書の13タスク
    accDescr: 開発は阪神JFの保存記録を使用。朝日杯FSの予想保存後は、点検、確定成績での採点、オーナー指定後の動画制作に分かれる。他の開催の動画は独立して開始できる。

    jf["阪神JF　④と⑮の3角"] --> D1("D1　並走相手を照合")
    D1 -->|相手表| D2("D2　前後順位を比較")
    D2 -->|相手表と順位表| D3("D3　動きの仮説を立てる")

    asahi["朝日杯FS　当日予想"] --> A1("A1　出馬表を照合")
    A1 -->|18頭一致・天候と馬場の発表| A2("A2　発走前に両版を保存")
    A2 -->|比較ID| A3("A3　点検表を生成")
    A3 -->|リスク・内外の2表| A4("A4　対象馬の所見を書く")
    A2 -->|最終の一対と確定成績| A5("A5　両版の展開Aを採点")

    A2 -.->|オーナーが版・展開を指定| V0("V0　対象と保存版を特定")
    other["他レースの清書・修正"] ---->|事前予想または修正元| V0
    V0 -->|新規・旧形式のAS36〜38| V1("V1　演出を決める")
    V1 -->|検収と開始の合図| V2("V2　試写で構図を確認")
    V0 -->|共通形式のカメラ修正| V2
    V2 -->|検収と開始の合図| V3("V3　全編を撮影")
    V3 -->|完成映像と記録| V4("V4　別の担当が映像を検査")

    style jf fill:#166456,stroke:#166456,color:#fff
    style asahi fill:#23528A,stroke:#23528A,color:#fff
    style other fill:#59418C,stroke:#59418C,color:#fff
    classDef development fill:#E0F3EE,stroke:#258274,color:#103F39,stroke-width:1.5px
    classDef forecast fill:#E5EFFC,stroke:#3775B4,color:#173D66,stroke-width:1.5px
    classDef film fill:#F0ECFD,stroke:#7961AE,color:#402B73,stroke-width:1.5px
    class D1,D2,D3 development
    class A1,A2,A3,A4,A5 forecast
    class V0,V1,V2,V3,V4 film
    linkStyle default stroke:#657487,stroke-width:1.5px
```

## 朝日杯FSの両版を保存したら

[A2](A2.md)で保存する一対は **AI単独と田原25%**。保存後は、それぞれの条件がそろった作業から進められる。

- **点検**　[A3](A3.md)は比較IDを照合し、2つの表を一度に作る。A2の再生成と同時に走らせない。[A4](A4.md)は馬ごとに分担できる。
- **採点**　[A5](A5.md)は成績確定後に発走前最後の一対を使う。所見や撮影の完了を待たず、撮影版にかかわらず各版の展開Aを比べる。
- **動画**　[V0](V0.md)にはオーナーが指定した版と展開を渡す。ほかの開催は、そのレースの保存記録から始める。

出馬表が変わったら[A1](A1.md)で再照合する。試写で見せ場を変える場合は[V1](V1.md)へ戻す。納品後の新しい修正依頼は[V0](V0.md)から始める。

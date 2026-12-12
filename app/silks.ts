/**
 * Racing silks (勝負服), worn here by the saddle cloth since the plush horse has no jockey. They belong to the owner, so
 * race-day registrations take priority over the original list of horse names.
 *
 * The cloth carries the silks as a jacket laid over each side: the body of the jacket fills the middle of the side, from
 * the spine (the collar) down to the hem (the waist), and the sleeves hang down the front and rear edges, from the
 * shoulder at the spine to the cuff at the hem. `drawSilks` paints one side that way; the cloth shader mirrors it.
 */

/** The flat dye colours of JRA silks, a little softer than the icons' pure screen colours. */
export const SILK_COLORS = {
  白: '#f2f0ea',
  黒: '#1b1b1e',
  赤: '#d9201d',
  青: '#1d47d6',
  水色: '#3bb8ec',
  黄: '#f4d60c',
  緑: '#14a64e',
  深緑: '#2b843b',
  桃: '#ef66d9',
  灰: '#bdbdbd',
  鼠: '#91949a',
  茶: '#844620',
  薄紫: '#b79fdb',
  ロイヤルブルー: '#123ec1',
  えんじ: '#9c133b',
  藤色: '#bb95e8',
} as const;
type Dye = keyof typeof SILK_COLORS;

/** The body's pattern, by its JRA name. */
export type BodyPattern =
  | {kind: '無地'}
  | {kind: '一本輪' | '二本輪' | '三本輪'; color: Dye}
  | {kind: '襷'; color: Dye}
  | {kind: '山形一本輪' | '山形二本輪'; color: Dye}
  | {kind: '縦縞'; color: Dye}
  | {kind: '玉霰'; color: Dye}
  | {kind: '星散'; color: Dye}
  | {kind: '元禄'; color: Dye}
  | {kind: '十字襷'; color: Dye}
  | {kind: '鋸歯形'; color: Dye}
  | {kind: '菱'; color: Dye}
  | {kind: '肩章'; color: Dye};

/** The sleeves' pattern; '胴と同柄' repeats the body's pattern on them. */
export type SleevePattern =
  | {kind: '無地'}
  | {kind: '一本輪' | '二本輪' | '鋸歯形'; color: Dye}
  | {kind: '段違'; color: Dye}
  | {kind: '縦縞'; color: Dye}
  | {kind: '胴と同柄'};

export type Silks = {
  /** The silks as read, in the JRA way of writing them (胴の地色、柄、袖). */
  label: string;
  owner: string;
  body: Dye;
  pattern: BodyPattern;
  sleeves: Dye;
  sleevePattern: SleevePattern;
};

const silks = (owner: string, label: string, body: Dye, pattern: BodyPattern, sleeves: Dye, sleevePattern: SleevePattern = {kind: '無地'}): Silks =>
  ({owner, label, body, pattern, sleeves, sleevePattern});

const CARROT = silks('キャロットファーム', '緑、白二本輪、白袖赤一本輪', '緑', {kind: '二本輪', color: '白'}, '白', {kind: '一本輪', color: '赤'});
const KATSUMI_YOSHIDA = silks('吉田勝己', '黄、赤縦縞、黒袖', '黄', {kind: '縦縞', color: '赤'}, '黒');
const GODOLPHIN = silks('ゴドルフィン', '青、袖水色一本輪', '青', {kind: '無地'}, '青', {kind: '一本輪', color: '水色'});
const SILK = silks('シルクレーシング', '水色、赤玉霰、袖赤一本輪', '水色', {kind: '玉霰', color: '赤'}, '水色', {kind: '一本輪', color: '赤'});
const KANEKO = silks('金子真人ホールディングス', '黒、青袖、黄鋸歯形', '黒', {kind: '鋸歯形', color: '黄'}, '青', {kind: '鋸歯形', color: '黄'});
const MEISHO = silks('松本好雄', '青、桃襷、桃袖', '青', {kind: '襷', color: '桃'}, '桃');
const TERUYA = silks('吉田照哉', '黄、黒縦縞、赤袖', '黄', {kind: '縦縞', color: '黒'}, '赤');
const HARUYA = silks('吉田晴哉', '青、白縦縞、袖水色一本輪', '青', {kind: '縦縞', color: '白'}, '青', {kind: '一本輪', color: '水色'});
const TETSUYA = silks('吉田哲哉', '黄、茶縦縞、茶袖赤一本輪', '黄', {kind: '縦縞', color: '茶'}, '茶', {kind: '一本輪', color: '赤'});

/** Six-digit BANUSHI_CODE, retaining leading zeroes. Named keys are for unnumbered historical entries. */
export const OWNER_SILKS: Record<string, Silks> = {
  '226800': silks('サンデーレーシング', '黒、赤十字襷、袖黄縦縞', '黒', {kind: '十字襷', color: '赤'}, '黒', {kind: '縦縞', color: '黄'}),
  '415800': silks('社台レースホース', '黄、黒縦縞、袖青一本輪', '黄', {kind: '縦縞', color: '黒'}, '黄', {kind: '一本輪', color: '青'}),
  '808800': silks('G1レーシング', '黒、赤襷、袖赤一本輪', '黒', {kind: '襷', color: '赤'}, '黒', {kind: '一本輪', color: '赤'}),
  '486800': CARROT,
  '506800': SILK,
  '180800': silks('東京ホースレーシング', '赤、白星散、袖白一本輪', '赤', {kind: '星散', color: '白'}, '赤', {kind: '一本輪', color: '白'}),
  '546800': silks('サラブレッドクラブ・ラフィアン', '赤、緑袖赤一本輪', '赤', {kind: '無地'}, '緑', {kind: '一本輪', color: '赤'}),
  '170800': silks('ロードホースクラブ', '白、青一本輪、青袖', '白', {kind: '一本輪', color: '青'}, '青'),
  '854800': silks('ノルマンディーサラブレッドレーシング', '水色、白山形二本輪、袖白縦縞', '水色', {kind: '山形二本輪', color: '白'}, '水色', {kind: '縦縞', color: '白'}),
  '356803': silks('インゼルレーシング', '白、鼠元禄', '白', {kind: '元禄', color: '鼠'}, '白', {kind: '胴と同柄'}),
  '547800': silks('ヒダカ・ブリーダーズ・ユニオン', '緑、赤襷、赤袖白一本輪', '緑', {kind: '襷', color: '赤'}, '赤', {kind: '一本輪', color: '白'}),
  '148800': silks('グリーンファーム', '緑、黒三本輪', '緑', {kind: '三本輪', color: '黒'}, '緑', {kind: '胴と同柄'}),
  '542800': silks('ライオンレースホース', '黄、黒山形二本輪、白袖赤一本輪', '黄', {kind: '山形二本輪', color: '黒'}, '白', {kind: '一本輪', color: '赤'}),
  '790005': KATSUMI_YOSHIDA,
  '758005': TERUYA,
  '138007': silks('吉田和美', '赤、黄縦縞、袖緑二本輪', '赤', {kind: '縦縞', color: '黄'}, '赤', {kind: '二本輪', color: '緑'}),
  '310007': silks('吉田千津', '黄、茶縦縞', '黄', {kind: '縦縞', color: '茶'}, '黄', {kind: '胴と同柄'}),
  '231033': HARUYA,
  '221007': silks('吉田安惠', '黄、青縦縞、青袖桃一本輪', '黄', {kind: '縦縞', color: '青'}, '青', {kind: '一本輪', color: '桃'}),
  '151006': silks('吉田和子', '黄、黒縦縞、赤袖黄一本輪', '黄', {kind: '縦縞', color: '黒'}, '赤', {kind: '一本輪', color: '黄'}),
  '346031': {...TETSUYA, owner: '吉田ひとみ'},
  吉田哲哉: TETSUYA,
  吉田正志: {...HARUYA, owner: '吉田正志'},
  吉田善哉: {...TERUYA, owner: '吉田善哉'},
  '708800': KANEKO,
  '587006': {...KANEKO, owner: '金子真人'},
  '523005': MEISHO,
  '911008': {...MEISHO, owner: '松本好隆'},
  '003060': GODOLPHIN,
  '242800': silks('ゴドルフィン（海外）', 'ロイヤルブルー', 'ロイヤルブルー', {kind: '無地'}, 'ロイヤルブルー'),
  '619800': silks('ダノックス', '白、赤一本輪、赤袖白一本輪', '白', {kind: '一本輪', color: '赤'}, '赤', {kind: '一本輪', color: '白'}),
  '788800': silks('ノースヒルズ', '水色、赤十字襷、赤袖', '水色', {kind: '十字襷', color: '赤'}, '赤'),
};

/** マイルチャンピオンシップ 2026 (read from the 出馬表 icons shared on 2026-11-22). */
const BY_HORSE: Record<string, Silks> = {
  エルデナリ: silks('Aga Khan Stud', '緑、赤肩章', '深緑', {kind: '肩章', color: '赤'}, '深緑'),
  エンブロイダリー: SILK,
  ドラゴンブースト: silks('ゼットステーブル', '黄、黒山形二本輪、袖赤、青一本輪', '黄', {kind: '山形二本輪', color: '黒'}, '赤', {kind: '一本輪', color: '青'}),
  シックスペンス: CARROT,
  アドマイヤズーム: silks('近藤旬子', '水色、青鋸歯形、袖白', '水色', {kind: '鋸歯形', color: '青'}, '白'),
  ピコローズ: silks('ビジュピコ', '白、桃菱、袖同柄', '白', {kind: '菱', color: '桃'}, '白', {kind: '胴と同柄'}),
  ココナッツブラウン: silks('下河辺隆行', '白、袖赤、緑一本輪', '白', {kind: '無地'}, '赤', {kind: '一本輪', color: '緑'}),
  ロデオドライブ: KATSUMI_YOSHIDA,
  ジューンテイク: silks('吉川潤', '桃、黄星散、袖白', '桃', {kind: '星散', color: '黄'}, '白'),
  ウォーターリヒト: silks('山岡正人', '水色、青十字襷、袖桃白段違', '水色', {kind: '十字襷', color: '青'}, '白', {kind: '段違', color: '桃'}),
  ガイアフォース: silks('KRジャパン', '白、黒元禄、袖青、黄縦縞', '白', {kind: '元禄', color: '黒'}, '青', {kind: '縦縞', color: '黄'}),
  ワールズエンド: CARROT,
  レザベーション: silks('中村伊三美', '灰、青一本輪、袖青', '灰', {kind: '一本輪', color: '青'}, '青'),
  スターアニス: KATSUMI_YOSHIDA,
  エコロブルーム: silks('原村正紀', '緑、黄一本輪、袖黄、赤一本輪', '緑', {kind: '一本輪', color: '黄'}, '黄', {kind: '一本輪', color: '赤'}),
  スズハローム: silks('森達郎', 'えんじ、白玉霰、袖藤色', 'えんじ', {kind: '玉霰', color: '白'}, '藤色'),
  アンパドゥ: GODOLPHIN,
  オフトレイル: GODOLPHIN,
};

const LEGACY_CODES: Record<string, string> = {
  エルデナリ: '403803', ドラゴンブースト: '569031', アドマイヤズーム: '535031', ピコローズ: '171803',
  ココナッツブラウン: '272008', ジューンテイク: '017803', ウォーターリヒト: '312006', ガイアフォース: '300803',
  レザベーション: '036034', エコロブルーム: '783033', スズハローム: '591033',
};

export function silksFor(name: string, code?: string, label?: string): Silks | undefined {
  if (code === '911008' && label === '青、桃襷、桃袖青一本輪')
    return silks('松本好隆', label, '青', {kind: '襷', color: '桃'}, '桃', {kind: '一本輪', color: '青'});
  if (code === '346031' && label === '薄紫、黄星散、黄袖茶縦縞')
    return silks('吉田ひとみ', label, '薄紫', {kind: '星散', color: '黄'}, '黄', {kind: '縦縞', color: '茶'});
  if (code && Object.hasOwn(OWNER_SILKS, code)) {
    const registered = OWNER_SILKS[code];
    return !label || label === registered.label ? registered : undefined;
  }
  const legacy = Object.hasOwn(BY_HORSE, name) ? BY_HORSE[name] : undefined;
  // A horse name must not override a transfer to another registered owner.
  if (code && LEGACY_CODES[name] !== code) return undefined;
  return legacy;
}
export const silkedHorses = () => Object.keys(BY_HORSE);

/** Relative luminance of a dye (0..1), to pick a number colour that reads on the cloth. */
export function dyeLuminance(dye: Dye) {
  const hex = SILK_COLORS[dye];
  const [r, g, b] = [1, 3, 5].map(i => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Share of the side's length each sleeve takes, at the front and rear edges. */
const SLEEVE = 0.17;

/**
 * Paints one side of the cloth: u (x) runs from the rear edge to the front edge, v (y) from the spine to the hem. The
 * canvas has the side's own proportions, so circles stay round and stripes keep their width on the horse.
 */
export function drawSilks(ctx: CanvasRenderingContext2D, s: Silks, width: number, height: number) {
  const dye = (d: Dye) => SILK_COLORS[d];
  const unit = width / 7;                      // pattern scale: a seventh of the cloth's length, so it reads from afar
  const sleeveW = width * SLEEVE;
  const body = {x: sleeveW, w: width - 2 * sleeveW};

  ctx.save();
  ctx.fillStyle = dye(s.body);
  ctx.fillRect(0, 0, width, height);
  const bodyClip = () => {ctx.beginPath(); ctx.rect(body.x, 0, body.w, height); ctx.clip();};
  if (s.sleevePattern.kind === '胴と同柄') paintBody(0, width);
  else {
    ctx.save();
    bodyClip();
    paintBody(body.x, body.w);
    ctx.restore();
    for (const x of [0, width - sleeveW]) paintSleeve(x);
  }
  ctx.restore();

  function zigzagBand(y: number, h: number, x0: number, w: number) {
    // Both edges zigzag in step, so the band keeps its width: a row of chevrons.
    const tooth = unit * 0.9, rise = h * 0.6;
    const points = Math.ceil(w / (tooth / 2)) + 2;
    const at = (k: number): [number, number] => [x0 + (k - 1) * tooth / 2, k % 2 ? -rise / 2 : rise / 2];
    ctx.beginPath();
    for (let k = 0; k <= points; k++) {const [x, dy] = at(k); ctx.lineTo(x, y + dy);}
    for (let k = points; k >= 0; k--) {const [x, dy] = at(k); ctx.lineTo(x, y + h + dy);}
    ctx.closePath();
    ctx.fill();
  }

  function star(cx: number, cy: number, r: number) {
    ctx.beginPath();
    for (let i = 0; i < 10; i++) {
      const a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * 0.42 : r;
      ctx.lineTo(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr);
    }
    ctx.closePath();
    ctx.fill();
  }

  /** A spaced grid over the region, centred on it, for scattered dots and stars. */
  function grid(x0: number, w: number, step: number, each: (x: number, y: number) => void) {
    const cols = Math.max(1, Math.round(w / step)), rows = Math.max(1, Math.round(height / step));
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++)
      each(x0 + (c + 0.5) * w / cols, (r + 0.5) * height / rows);
  }

  function paintBody(x0: number, w: number) {
    const p = s.pattern;
    if (p.kind === '無地') return;
    ctx.fillStyle = dye(p.color);
    const band = height * 0.12;
    switch (p.kind) {
      case '一本輪':
        ctx.fillRect(x0, height * 0.38, w, band);
        break;
      case '二本輪':
        ctx.fillRect(x0, height * 0.26, w, band);
        ctx.fillRect(x0, height * 0.54, w, band);
        break;
      case '三本輪':
        for (const y of [0.17, 0.43, 0.69]) ctx.fillRect(x0, height * y, w, band);
        break;
      case '山形一本輪':
        zigzagBand(height * 0.38, band, x0, w);
        break;
      case '山形二本輪':
        zigzagBand(height * 0.24, band, x0, w);
        zigzagBand(height * 0.54, band, x0, w);
        break;
      case '縦縞': {
        const stripe = unit * 0.55;
        for (let x = x0 + stripe * 0.5; x < x0 + w; x += stripe * 2) ctx.fillRect(x, 0, stripe, height);
        break;
      }
      case '玉霰':
        grid(x0, w, unit * 2, (x, y) => {ctx.beginPath(); ctx.arc(x, y, unit * 0.48, 0, Math.PI * 2); ctx.fill();});
        break;
      case '星散':
        grid(x0, w, unit * 2, (x, y) => star(x, y, unit * 0.62));
        break;
      case '元禄': {
        const sq = unit * 0.9;
        for (let r = 0; r * sq < height; r++) for (let c = 0; c * sq < w; c++)
          if ((r + c) % 2) ctx.fillRect(x0 + c * sq, r * sq, sq, sq);
        break;
      }
      case '襷':
      case '十字襷': {
        const t = unit * 1.3;
        ctx.lineWidth = t;
        ctx.strokeStyle = dye(p.color);
        ctx.beginPath();
        ctx.moveTo(x0, 0); ctx.lineTo(x0 + w, height);
        if (p.kind === '十字襷') {ctx.moveTo(x0 + w, 0); ctx.lineTo(x0, height);}
        ctx.stroke();
        break;
      }
      case '鋸歯形': {
        // The upper part in the pattern colour, ending in a row of teeth pointing down.
        const edge = height * (s.sleevePattern.kind === '鋸歯形' ? 0.29 : 0.22), tooth = unit * 0.9;
        ctx.beginPath();
        ctx.moveTo(x0, 0);
        ctx.lineTo(x0, edge);
        for (let x = x0, k = 0; x <= x0 + w + tooth; x += tooth / 2, k++) ctx.lineTo(x, edge + (k % 2 ? tooth * 0.55 : 0));
        ctx.lineTo(x0 + w, 0);
        ctx.closePath();
        ctx.fill();
        break;
      }
      case '菱': {
        // A checker turned 45°: diamonds of the pattern colour meeting at their points, the ground showing between.
        const d = unit * 0.7, step = 2 * d;
        for (let r = -1; r * step < height + step; r++) for (let c = -1; c * step < w + step; c++) {
          const cx = x0 + c * step, cy = r * step;
          ctx.beginPath();
          ctx.moveTo(cx, cy - d); ctx.lineTo(cx + d, cy); ctx.lineTo(cx, cy + d); ctx.lineTo(cx - d, cy);
          ctx.closePath();
          ctx.fill();
        }
        break;
      }
      case '肩章':
        // Epaulettes: a bar on each shoulder, where the body meets the sleeve at the spine.
        ctx.fillRect(x0, 0, unit * 0.55, height * 0.2);
        ctx.fillRect(x0 + w - unit * 0.55, 0, unit * 0.55, height * 0.2);
        break;
    }
  }

  function paintSleeve(x: number) {
    ctx.fillStyle = dye(s.sleeves);
    ctx.fillRect(x, 0, sleeveW, height);
    const p = s.sleevePattern;
    if (p.kind === '無地' || p.kind === '胴と同柄') return;
    ctx.fillStyle = dye(p.color);
    switch (p.kind) {
      case '一本輪':
        ctx.fillRect(x, height * 0.42, sleeveW, height * 0.12);
        break;
      case '二本輪':
        for (const y of [0.26, 0.54]) ctx.fillRect(x, height * y, sleeveW, height * 0.12);
        break;
      case '鋸歯形':
        ctx.save();
        ctx.beginPath(); ctx.rect(x, 0, sleeveW, height); ctx.clip();
        paintBody(x, sleeveW);
        ctx.restore();
        break;
      case '段違': {
        const h = height / 9;
        for (let k = 1; k < 9; k += 2) ctx.fillRect(x, k * h, sleeveW, h);
        break;
      }
      case '縦縞': {
        const stripe = sleeveW / 5;
        for (let k = 1; k < 5; k += 2) ctx.fillRect(x + k * stripe, 0, stripe, height);
        break;
      }
    }
  }
}

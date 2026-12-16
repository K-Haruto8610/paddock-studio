// ローカル生成：展開別予想の形ごとに「滑らか再生を生成」で動画を作り、MP4 を保存する（Issue #28、2026-12-15）。
// 画面の操作だけで作る（予想の再抽選や描画の差し替えはしない）。開いている開発サーバーと、DevTools のポートを開けた Chrome が要る。
//
//   node scripts/video_polish/local_regime_videos.mjs <RACE_CODE> <pace_forecasts.json> <保存先フォルダー> <通常予想も作るか: yes|no>
//
// 動画はフォルダーを選ばず、ブラウザー内の保存（フォルダーを選べないときの保存先）に作ってから MP4 を保存する。
// 再生速度・カメラ・天候は画面の初期値のまま（2 倍速・馬群を追尾・天候は記録どおり）。変えた値があれば止める。
// 作った動画の名前・条件・所要時間を <保存先>/videos.json に書く。
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';

const [code, paceFile, outDir, withNormal] = process.argv.slice(2);
if (!/^\d{16}$/.test(code ?? '') || !paceFile || !outDir || !['yes', 'no'].includes(withNormal))
  throw Error('使い方：<RACE_CODE> <pace_forecasts.json> <保存先フォルダー> <yes|no>');
const port = process.env.PADDOCK_CHROME_PORT ?? '9234';
const url = process.env.PADDOCK_URL ?? 'http://127.0.0.1:5173/';
const out = path.resolve(outDir);
await fs.mkdir(out, {recursive: true});

const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const ws = new WebSocket(tabs.find((t) => t.type === 'page').webSocketDebuggerUrl);
await new Promise((resolve, reject) => {ws.onopen = resolve; ws.onerror = reject;});
let next = 0;
const pending = new Map();
ws.onmessage = (event) => {
  const {id, result, error} = JSON.parse(event.data);
  if (!pending.has(id)) return;
  const {resolve, reject} = pending.get(id);
  pending.delete(id);
  if (error) reject(Error(error.message));
  else resolve(result);
};
const send = (method, params = {}) => new Promise((resolve, reject) => {
  pending.set(++next, {resolve, reject});
  ws.send(JSON.stringify({id: next, method, params}));
});
const run = async (expression) => {
  const r = await send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true});
  if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (expression, what, ms = 60000) => {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const v = await run(expression);
    if (v) return v;
    await wait(250);
  }
  throw Error(`待ちきれません：${what}`);
};
const click = (expression, what) => run(`(() => {const el = ${expression}; if (!el) return false; el.click(); return true})()`)
  .then((ok) => assert.ok(ok, `押せません：${what}`));
const button = (label) => `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(label)} && !b.disabled)`;

const made = [];
try {
  await send('Page.enable');
  // A folder picker cannot be answered here: save in the browser's own storage (the app's fallback when it cannot pick a folder),
  // then download each MP4 from the page. The picture is made the same way either way.
  await send('Page.addScriptToEvaluateOnNewDocument', {source: 'window.showDirectoryPicker = undefined;'});
  // The video is the stage at the screen's pixel ratio (the app caps it at 2). A 1600-wide window at ratio 2: the wide layout's
  // 560 px stage, about 2,200 × 1,120 pixels, so the polish has detail to compare against.
  await send('Emulation.setDeviceMetricsOverride', {width: 1600, height: 1000, deviceScaleFactor: 2, mobile: false});
  await send('Page.navigate', {url});
  await until(`!!document.querySelector('select[aria-label="レースを選択"]')`, '画面の読み込み');
  await run(`(() => {
    const s = document.querySelector('select[aria-label="レースを選択"]');
    if (![...s.options].some((o) => o.value === ${JSON.stringify(code)})) throw Error('レースが一覧にありません');
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(s, ${JSON.stringify(code)});
    s.dispatchEvent(new Event('change', {bubbles: true}));
  })()`);
  await until(`document.querySelector('select[aria-label="レースを選択"]').value === ${JSON.stringify(code)}`, 'レースの選択');
  await click(button('モデル予想'), 'モデル予想');
  const {root} = await send('DOM.getDocument', {depth: -1});
  const {nodeId} = await send('DOM.querySelector', {nodeId: root.nodeId, selector: 'input[type=file][aria-label="展開予想JSONを取り込む"]'});
  assert.ok(nodeId, '取り込みの入力がありません');
  await send('DOM.setFileInputFiles', {nodeId, files: [path.resolve(paceFile)]});
  await until(`document.body.innerText.includes('を取り込みました')`, '展開予想JSONの取り込み');
  const shown = await run(`({
    speed: document.querySelector('select[aria-label="再生速度"]').value,
    weather: document.querySelector('select[aria-label="天候"]')?.value ?? null,
    scenarios: [...document.querySelectorAll('.scenario-options button')].map((b) => b.innerText.replace(/\\s+/g, ' ').trim()),
    strip: document.querySelector('.scenario-strip')?.innerText ?? null,
  })`);
  assert.equal(shown.speed, '2', '再生速度が 2 倍速でない');
  assert.equal(shown.scenarios.length, 4, `展開別の予想が出ていない：${JSON.stringify(shown)}`);
  await send('Browser.setDownloadBehavior', {behavior: 'allow', downloadPath: out, eventsEnabled: true});
  const targets = withNormal === 'yes' ? [0, 1, 2, 3] : [1, 2, 3];
  for (const i of targets) {
    await click(`document.querySelectorAll('.scenario-options button')[${i}]`, `形 ${i}`);
    await until(`document.querySelectorAll('.scenario-options button')[${i}].getAttribute('aria-pressed') === 'true'`, `形 ${i} の選択`);
    const label = shown.scenarios[i];
    // The file name names what is on screen: 'モデル予想' or '展開A_…'. Wait for this shape's state, not the previous one's link.
    const token = JSON.stringify(i === 0 ? '_モデル予想_' : `_展開${'ABC'[i - 1]}_`);
    const link = `[...document.querySelectorAll('a[download$=".mp4"]')].find((a) => a.getAttribute('download').includes(${token}))`;
    const before = new Set(await fs.readdir(out));
    const started = Date.now();
    await until(`!!${link} || !!${button('滑らか再生を生成')}`, `${label} の保存状態`);
    if (!(await run(`!!${link}`))) {
      await click(button('滑らか再生を生成'), '滑らか再生を生成');
      await until(`!!${link} || (!document.querySelector('.export-status') && /書き出せませんでした|書き出しを中止しました|作りませんでした/.test(document.body.innerText))`, `${label} の書き出し`, 30 * 60000);
      const failed = await run(`${link} ? null : document.body.innerText.match(/[^\\n]*(書き出せませんでした|書き出しを中止しました|作りませんでした)[^\\n]*/)?.[0]`);
      if (failed) throw Error(`${label}：${failed}`);
    }
    const name = await run(`${link}.getAttribute('download')`);
    await click(link, 'MP4を保存');
    const file = await (async () => {
      for (let k = 0; k < 600; k++) {
        const now = (await fs.readdir(out)).filter((f) => !before.has(f) && f.endsWith('.mp4'));
        if (now.length) return now[0];
        await wait(500);
      }
      throw Error(`${label}：MP4 が保存されません`);
    })();
    const {size} = await fs.stat(path.join(out, file));
    made.push({scenario: label, file, downloadName: name, bytes: size, seconds: Math.round((Date.now() - started) / 1000)});
    console.log(label, '→', file, size, 'bytes');
  }
  await fs.writeFile(path.join(out, 'videos.json'), JSON.stringify({race: code, paceFile: path.resolve(paceFile), url,
    madeAt: new Date().toISOString(), screen: shown, videos: made}, null, 1) + '\n');
} finally {
  ws.close();
}

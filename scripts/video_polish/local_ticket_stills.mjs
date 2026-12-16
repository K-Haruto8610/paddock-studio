// 開始票の静止画：本番画面で対象レースを選び、展開予想JSONを取り込んで、形ごとに各地点の画面を撮る（Issue #28、2026-12-16）。
// local_regime_videos.mjs と同じ画面・同じ表示（1600 幅、倍率 2）で、動画を作る前に植栽と画面の条件を確かめるためのもの。
//
//   node scripts/video_polish/local_ticket_stills.mjs <RACE_CODE> <pace_forecasts.json> <保存先フォルダー>
//
// 画面の状態（再生速度・天候・カメラ・形の一覧・開催の表示）を <保存先>/screen.json に書く。
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';

const [code, paceFile, outDir] = process.argv.slice(2);
if (!/^\d{16}$/.test(code ?? '') || !paceFile || !outDir) throw Error('使い方：<RACE_CODE> <pace_forecasts.json> <保存先フォルダー>');
const port = process.env.PADDOCK_CHROME_PORT ?? '9234';
const url = process.env.PADDOCK_URL ?? 'http://127.0.0.1:5173/';
const out = path.resolve(outDir);
await fs.mkdir(out, {recursive: true});

const tab = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, {method: 'PUT'})).json();
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {ws.onopen = resolve; ws.onerror = reject;});
let next = 0;
const pending = new Map();
const errors = [];
ws.onmessage = (event) => {
  const m = JSON.parse(event.data);
  if (m.method === 'Runtime.exceptionThrown') errors.push(JSON.stringify(m.params.exceptionDetails).slice(0, 400));
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map((a) => a.value ?? a.description).join(' ').slice(0, 400));
  if (!pending.has(m.id)) return;
  const {resolve, reject} = pending.get(m.id);
  pending.delete(m.id);
  if (m.error) reject(Error(m.error.message));
  else resolve(m.result);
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

try {
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', {source: 'window.showDirectoryPicker = undefined;'});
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
  const screen = await run(`({
    speed: document.querySelector('select[aria-label="再生速度"]').value,
    weather: document.querySelector('select[aria-label="天候"]')?.value ?? null,
    weatherText: document.querySelector('select[aria-label="天候"]')?.selectedOptions[0]?.textContent ?? null,
    camera: [...document.querySelectorAll('.view-buttons button')].filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.textContent.trim()),
    scenarios: [...document.querySelectorAll('.scenario-options button')].map((b) => b.innerText.replace(/\\s+/g, ' ').trim()),
    strip: document.querySelector('.scenario-strip')?.innerText ?? null,
    bottom: document.querySelector('.scene-bottom')?.innerText ?? null,
    checkpoints: [...document.querySelectorAll('.phases button')].map((b) => b.textContent.trim()),
  })`);
  assert.equal(screen.speed, '2', '再生速度が 2 倍速でない');
  assert.equal(screen.scenarios.length, 4, `展開別の予想が出ていない：${JSON.stringify(screen)}`);
  const shots = [];
  for (const i of [0, 1, 2, 3]) {
    await click(`document.querySelectorAll('.scenario-options button')[${i}]`, `形 ${i}`);
    await until(`document.querySelectorAll('.scenario-options button')[${i}].getAttribute('aria-pressed') === 'true'`, `形 ${i} の選択`);
    const labels = await run(`[...document.querySelectorAll('.phases button')].map((b) => b.textContent.trim())`);
    for (const label of labels) {
      await click(button(label), `${label}へ移動`);
      await wait(2500);
      const rect = await run(`(() => {const r = document.querySelector('.scene').getBoundingClientRect(); return {x: r.x, y: r.y + scrollY, width: r.width, height: r.height}})()`);
      const shot = await send('Page.captureScreenshot', {format: 'jpeg', quality: 90, clip: {...rect, scale: 1}, captureBeyondViewport: true});
      const file = `${'N' + 'ABC'}`[i] + '-' + label.replace(/[^\p{L}\p{N}]+/gu, '') + '.jpg';
      await fs.writeFile(path.join(out, file), Buffer.from(shot.data, 'base64'));
      shots.push({scenario: screen.scenarios[i], checkpoint: label, file});
    }
  }
  assert.equal(errors.length, 0, `画面のエラー：${errors.join('\n')}`);
  await fs.writeFile(path.join(out, 'screen.json'), JSON.stringify({race: code, paceFile: path.resolve(paceFile), url,
    madeAt: new Date().toISOString(), screen, shots}, null, 1) + '\n');
  console.log(JSON.stringify(screen, null, 1), shots.length, 'shots');
} finally {
  ws.close();
  await fetch(`http://127.0.0.1:${port}/json/close/${tab.id}`);
}

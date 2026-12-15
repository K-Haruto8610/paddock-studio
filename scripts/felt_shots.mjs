// Fixed shots of the felt racecourse for before/after comparison (docs/felt-course-tasks.md).
//   node scripts/felt_shots.mjs http://localhost:5173/visual-check <prefix> outputs/felt-shots [names...]
// Needs the dev server and a Chrome started with --headless=new --remote-debugging-port=9234.
import fs from 'node:fs/promises';
const [url, prefix, out, ...only] = process.argv.slice(2);
if (!out) throw Error('usage: felt_shots.mjs <url> <prefix> <outdir> [names...]');
const port = process.env.PADDOCK_CHROME_PORT ?? '9234';
let failed = 0;
await fs.mkdir(out, {recursive: true});
const tab = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, {method: 'PUT'})).json();
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((a, b) => {ws.onopen = a; ws.onerror = b;});
let id = 0; const wait = new Map(); const logs = [];
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(m.params.type)) logs.push(m.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 600));
  if (m.method === 'Runtime.exceptionThrown') logs.push('EXC ' + JSON.stringify(m.params.exceptionDetails).slice(0, 400));
  if (wait.has(m.id)) {wait.get(m.id)(m); wait.delete(m.id);}
};
const send = (method, params = {}) => new Promise(r => {wait.set(++id, r); ws.send(JSON.stringify({id, method, params}));});
const run = async x => {
  const r = (await send('Runtime.evaluate', {expression: x, awaitPromise: true, returnByValue: true})).result;
  if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
await send('Runtime.enable');
await send('Page.navigate', {url});
for (let i = 0; i < 300 && !await run("typeof captureRaceFrame === 'function'").catch(() => 0); i++) await new Promise(r => setTimeout(r, 300));
console.log('gpu', await run(`(()=>{const g=document.createElement('canvas').getContext('webgl2');const e=g.getExtension('WEBGL_debug_renderer_info');return g.getParameter(e.UNMASKED_RENDERER_WEBGL)})()`));
const Q = '2026111508050411', F = '2026022205010811', D = '2026053105021211';
const base = {speed: 2, selected: null, width: 1600, height: 850, reduced: false, cameraMode: 'pack', quality: 'export'};
if (only.length === 1 && only[0] === 'models') {
  try {
    const jobs = await run("import('/scripts/tree_stage.js').then(m => (window.stage=m.inspectionStage()).jobs)");
    const records = [];
    for (const job of jobs) {
      const {jpg,...record} = await run('stage.draw(...' + JSON.stringify(job) + ')');
      const file = prefix + '-' + job.join('-') + '.jpg';
      await fs.writeFile(out + '/' + file, Buffer.from(jpg, 'base64'));
      records.push({file,...record});
    }
    if (!records.length || logs.some(l => /ERROR|EXC|Shader Error/.test(l))) throw Error(logs.join('\n') || 'No images');
    await fs.writeFile(out + '/' + prefix + '-index.json', JSON.stringify(records,null,2));
    console.log(records.length, 'views', logs);
  } finally {
    await fetch('http://127.0.0.1:' + port + '/json/close/' + tab.id);
    ws.close();
  }
  process.exit(0);
}
const unknown = only.filter(name => !Object.hasOwn(shotList(), name));
if (unknown.length) throw Error('Unknown shots: ' + unknown.join(', '));
const shots = shotList();
function shotList() { return {
  notice: {raceId: Q, progress: 0.2, fixed: {position: [280, 19, -140], target: [271, 18, -109]}},
  startSign: {raceId: Q, progress: 0.2, fixed: {position: [189, 2, 197], target: [190, 1.8, 206]}},
  rail: {raceId: Q, progress: 0.2, fixed: {position: [-50, 1.45, 166], target: [-54, 0.7, 164]}},
  pole: {raceId: Q, progress: 0.2, fixed: {position: [83, 4, 195], target: [81, 3.2, 179]}},
  goal: {raceId: Q, progress: 0.2, fixed: {position: [-115, 7, 195], target: [-116, 5, 164]}},
  stalls: {raceId: Q, progress: 0, fixed: {position: [179, 3.1, 201], target: [187, 2.8, 195]}},
  stand: {raceId: Q, progress: 0.2, fixed: {position: [-60, 10, 120], target: [-60, 16, 230]}},
  hedge: {raceId: Q, progress: 0.2, fixed: {position: [-84, 2, 195], target: [-84, 1.4, 204]}},
  crowd: {raceId: Q, progress: 0.2, fixed: {position: [-84, 1.9, 219], target: [-84, 1.2, 226]}},
  tokyo: {raceId: D, progress: 0.2, fixed: {position: [185, 14, 152], target: [185, 15, 255]}},
  hanshin: {raceId: '2026061409030411', progress: 0.2, fixed: {position: [-137, 14, 154], target: [-137, 15, 260]}},
  nakayama: {raceId: '2026041906030811', progress: 0.2, fixed: {position: [-80, 14, 116], target: [-80, 15, 220]}},
  chukyo: {raceId: '2026032907010611', progress: 0.2, fixed: {position: [168, 14, 111], target: [168, 15, 215]}},
  trees: {raceId: Q, progress: 0.2, fixed: {position: [-230, 5, 140], target: [-330, 8, 190]}},
  cherry: {raceId: '2026040509020411', progress: 0.1, fixed: {position: [129, 1.5, -200], target: [133.5, 4.5, -215.6]}},
  cherryWide: {raceId: '2026040509020411', progress: 0.1, fixed: {position: [39.3, 8.3, -137.3], target: [129.6, 5, -215.8]}},
  cherryLate: {raceId: '2026041209020611', progress: 0.9, fixed: {position: [189.9, 8.8, -190.8], target: [303.2, 8, -276.5]}},
  flowers: {raceId: Q, progress: 0.2, fixed: {position: [-90, 6, 190], target: [-95, 1, 160]}},
  start: {raceId: Q, progress: 0},
  gateRearWide: {raceId: Q, progress: 0, fixed: {position: [213, 5, 185], target: [188, 1, 185]}},
  gateFrontWide: {raceId: Q, progress: 0, fixed: {position: [163, 5, 185], target: [188, 1, 185]}},
  gateFront: {raceId: Q, progress: 0, fixed: {position: [172.4, 5.1, 192.6], target: [187.8, 0.6, 185.1]}},
  pack: {raceId: Q, progress: 0.45},
  broadcast: {raceId: Q, progress: 0.75, cameraMode: 'broadcast'},
  finish: {raceId: Q, progress: 0.985},
  top: {raceId: Q, progress: 0.5, fixed: {position: [0, 1020, 720], target: [0, 0, 0]}},
  dirt: {raceId: F, progress: 0.4},
  derby: {raceId: D, progress: 0.9, cameraMode: 'broadcast'},
  packPreview: {raceId: Q, progress: 0.45, quality: 'preview'},
  dirtRain: {raceId: F, progress: 0.4, weather: 'rain', going: 4},
  broadcastRain: {raceId: Q, progress: 0.75, cameraMode: 'broadcast', weather: 'rain', going: 4},
  rain: {raceId: Q, progress: 0.45, weather: 'rain', going: 4},
  cloudy: {raceId: Q, progress: 0.75, cameraMode: 'broadcast', weather: 'cloudy'},
  snow: {raceId: Q, progress: 0.75, cameraMode: 'broadcast', weather: 'snow', going: 4},
  wear: {raceId: Q, progress: 0.45, weather: 'rain', going: 4, courseDay: 8},
}; }
if (process.env.FELT_BENCH) {
  console.log(await run(`(async()=>{
    const req = ${JSON.stringify({...base,...shots.pack})};
    await captureRaceFrame(req);
    const times = [], start = performance.now();
    do {
      const t = performance.now();
      const c = await captureRaceFrame({...req, progress: .45+(t-start)/200000, sequential:true, outputTime:(t-start)/1000});
      c.getContext('2d').getImageData(0,0,1,1);
      times.push(performance.now()-t);
    } while (performance.now()-start < 10000);
    times.sort((a,b)=>a-b);
    return {frames:times.length, median:times[Math.ceil(times.length*.5)-1], p95:times[Math.ceil(times.length*.95)-1]};
  })()`));
}
// Ten seconds of uninterrupted export history, with six inspection images per second.
if (process.env.FELT_SEQUENCE) {
  for (let i = 0; i <= 600; i++) {
    const req = {...base, ...shots.pack, progress: 0.45 + i * 34 / (60 * 2200), sequential: true, outputTime: i / 60};
    const sample = i % 10 === 0;
    const result = await run(`captureRaceFrame(${JSON.stringify(req)}).then(c => ${sample ? "c.toDataURL('image/jpeg', .9).split(',')[1]" : "true"})`);
    if (sample) await fs.writeFile(`${out}/${prefix}-seq-${i}.jpg`, Buffer.from(result, 'base64'));
  }
}
for (const [name, s] of Object.entries(shots)) {
  if (only.length && !only.includes(name)) continue;
  try {
    const t = Date.now();
    const b64 = await run(`captureRaceFrame(${JSON.stringify({...base, ...s})}).then(c => c.toDataURL('image/jpeg', .9).split(',')[1])`);
    await fs.writeFile(`${out}/${prefix}-${name}.jpg`, Buffer.from(b64, 'base64'));
    console.log(name, Date.now() - t, 'ms');
  } catch (e) {failed++; console.error(name, 'FAIL', e.message);}
}
console.log('console:', [...new Set(logs)].join('\n'));
await fetch(`http://127.0.0.1:${port}/json/close/${tab.id}`);
ws.close();
if (failed) process.exitCode = 1;

// node scripts/check_tree_layout.mjs <visual-check url> <out.json>
// Checks the tree type choice on the planted layouts of every venue (docs/STYLE_GUIDE.md「形状の選択と再現性」): per
// line (avenue row, wood block) and shape in course order, min(3, n) types, no equal neighbours, no repeated block of any
// period (as a ring where the row closes); the same input gives the same trees; a different shape seed changes only the
// types (IDs, positions, sizes, tilts and season offsets unchanged); the date is not an input of the layout.
// Needs the dev server and a Chrome started with --headless=new --remote-debugging-port=9234.
import fs from 'node:fs/promises';
const [url, out] = process.argv.slice(2);
if (!out) throw Error('usage: check_tree_layout.mjs <url> <out.json>');
const port = process.env.PADDOCK_CHROME_PORT ?? '9234';
const tab = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, {method: 'PUT'})).json();
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((a, b) => {ws.onopen = a; ws.onerror = b;});
let id = 0; const wait = new Map();
ws.onmessage = e => {const m = JSON.parse(e.data); if (wait.has(m.id)) {wait.get(m.id)(m); wait.delete(m.id);}};
const send = (method, params = {}) => new Promise(r => {wait.set(++id, r); ws.send(JSON.stringify({id, method, params}));});
const run = async x => {
  const r = (await send('Runtime.evaluate', {expression: x, awaitPromise: true, returnByValue: true})).result;
  if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
// One race per venue (as in scripts/felt_shots.mjs).
const races = {kyoto: '2026111508050411', tokyo: '2026053105021211', hanshin: '2026061409030411', nakayama: '2026041906030811',
  chukyo: '2026032907010611'};
const report = {};
try {
  await send('Page.navigate', {url});
  for (let i = 0; i < 300 && !await run("typeof captureRaceFrame === 'function'").catch(() => 0); i++) await new Promise(r => setTimeout(r, 300));
  for (const [venue, raceId] of Object.entries(races)) {
    report[venue] = await run(`(async () => {
      await captureRaceFrame({raceId: '${raceId}', progress: 0.2, speed: 2, selected: null, width: 320, height: 170,
        reduced: false, cameraMode: 'pack', quality: 'preview'});
      const types = await import('/app/treeTypes.ts');
      const layout = globalThis.paddockTreeLayout;
      if (!layout) throw Error('No layout recorded');
      const flat = list => list.map(t => [t.id, t.shape, t.variant, t.position.x, t.position.y, t.position.z, t.height, t.width,
        t.tilt, t.jitter].map(v => typeof v === 'number' ? Math.round(v * 1e6) / 1e6 : v));
      const lines = new Map();
      for (const t of layout.trees) lines.set(t.line, [...(lines.get(t.line) ?? []), t]);
      const problems = [], counts = {};
      for (const [line, members] of lines) {
        const ordered = [...members].sort((a, b) => a.along - b.along || a.id.localeCompare(b.id));
        const ring = line.startsWith('row') && ordered.length > 2 &&
          ordered[0].position.distanceTo(ordered[ordered.length - 1].position) < 1.5 * 8.5;
        for (const shape of new Set(ordered.map(t => t.shape))) {
          const seq = ordered.filter(t => t.shape === shape).map(t => t.variant);
          counts[line.startsWith('row') ? line + ':' + shape : 'wood:' + shape] =
            (counts[line.startsWith('row') ? line + ':' + shape : 'wood:' + shape] ?? 0) + seq.length;
          for (const p of types.typeSequenceProblems(seq, ring)) problems.push(line + ' ' + shape + ': ' + p);
          if (line.startsWith('row')) counts[line + ':' + shape + ':types'] = seq.join('');
        }
      }
      const again = layout.plant(layout.site, layout.track, layout.ground, types.SHAPE_SEED);
      const same = JSON.stringify(flat(again)) === JSON.stringify(flat(layout.trees));
      const other = layout.plant(layout.site, layout.track, layout.ground, types.SHAPE_SEED + 1);
      const strip = list => flat(list).map(r => r.filter((_, k) => k !== 2));
      const placementKept = JSON.stringify(strip(other)) === JSON.stringify(strip(layout.trees));
      const typesChanged = other.filter((t, i) => t.variant !== layout.trees[i].variant).length;
      return {raceId: '${raceId}', trees: layout.trees.length, seed: types.SHAPE_SEED, rule: types.SHAPE_RULE,
        problems, sameInputSameTrees: same, otherSeedKeepsPlacement: placementKept, otherSeedTypeChanges: typesChanged,
        rows: Object.fromEntries(Object.entries(counts).filter(([k]) => k.startsWith('row'))),
        woods: Object.fromEntries(Object.entries(counts).filter(([k]) => k.startsWith('wood')))};
    })()`);
    const r = report[venue];
    console.log(venue, r.trees, 'trees; problems', r.problems.length, '; same input', r.sameInputSameTrees,
      '; other seed keeps placement', r.otherSeedKeepsPlacement, '(types changed:', r.otherSeedTypeChanges + ')');
  }
} finally {
  await fetch(`http://127.0.0.1:${port}/json/close/${tab.id}`);
  ws.close();
}
await fs.writeFile(out, JSON.stringify(report, null, 2));
const bad = Object.entries(report).filter(([, r]) => r.problems.length || !r.sameInputSameTrees || !r.otherSeedKeepsPlacement);
if (bad.length) throw Error('Tree layout check failed: ' + bad.map(([v, r]) => v + ' ' + r.problems.slice(0, 5).join('; ')).join(' | '));

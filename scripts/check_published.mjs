// The bundled data as a whole: every file matches its schema and the files agree with each other, so that a race cannot
// be published on another scale, without its forecast, or with a field the screen silently replaces.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import ts from 'typescript';

const out = path.resolve('outputs/published-check');
await fs.mkdir(out, {recursive: true});
for (const name of ['dataSchema', 'paceForecast', 'courses', 'courseData', 'alignment', 'alignmentData']) {
  const js = ts.transpileModule(await fs.readFile(`app/${name}.ts`, 'utf8'),
    {compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022}}).outputText;
  await fs.writeFile(path.join(out, name + '.js'), js.replace(/from '(\.\/[^']+)'/g, "from '$1.js'"));
}
const load = (name) => import(pathToFileURL(path.join(out, name + '.js')));
const {checkDataset, checkReplays, checkConditions} = await load('dataSchema');
const {parsePaceForecast, paceForRace} = await load('paceForecast');
const {courseFor} = await load('courses');
const json = async (file) => JSON.parse(await fs.readFile(file, 'utf8'));

const data = checkDataset(await json('public/data/forecasts.json'));
const replays = checkReplays(await json('public/data/replays.json'));
const conditions = checkConditions(await json('public/data/race_conditions.json'));
const raw = await json('public/data/pace_forecasts.json');
const parsed = parsePaceForecast(raw);
assert.ok(parsed.ok, parsed.error);
const master = await json('data/g1_races.json');
const regimes = await json('app/jfRegimes.json');
const roster = await json('app/whatIfRaces.json');
// Run races that knowingly have no replay (the result could not be used). Add one only with a reason.
const NO_REPLAY = {'2026112208050611': 'マイルCS：DB の通過順が不完全'};

const ids = data.races.map((r) => r.id);
assert.equal(new Set(ids).size, ids.length, 'race ids are unique');
assert.deepEqual(Object.keys(raw.races).sort(), [...ids].sort(), 'every published race has a forecast, and only those');
const v4 = ids.filter((id) => raw.races[id].model === 'v4').sort();
const norm = (s) => s.normalize('NFKC').replace(/\s+/g, '');
const close = (a, b, what) => {
  assert.equal(a.length, b.length, what);
  a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) <= 0.00501, `${what}: ${a} / ${b}`));
};

for (const race of data.races) {
  const at = `${race.id} ${race.name}`;
  assert.equal(race.id.slice(0, 8), race.date, `${at}: date`);
  assert.equal(race.id.slice(8, 10), race.venueCode, `${at}: venue`);
  const gi = master.races.find((g) => [g.name, ...g.aliases].some((n) => norm(n) === norm(race.name)));
  assert.ok(gi, `${at}: in data/g1_races.json`);
  const moved = master.venueOverrides.find((o) => o.id === gi.id && o.year === Number(race.date.slice(0, 4)));
  assert.equal(race.venueCode, (moved ?? gi).venueCode, `${at}: venue of the GI master`);
  assert.ok((moved ?? gi).trackCodes.includes(race.trackCode), `${at}: track code of the GI master`);
  assert.deepEqual([race.surface, race.distance], [gi.surface, gi.distance], `${at}: course of the GI master`);
  courseFor(race); // throws on a course it cannot draw
  assert.equal(paceForRace(parsed.data, race).reason, undefined, at);

  // The H/M/S label: every published race is a GI, so it is compared with past GIs, on the bands of the model that made it.
  const isV4 = v4.includes(race.id);
  const pace = raw.races[race.id].pace;
  assert.equal(pace.basis, 'gi', `${at}: pace basis`);
  close(pace.bands, isV4 ? raw.model.v4.v4Pace.giBands : raw.model.pace.giBands, `${at}: bands are the GI bands of its model`);
  assert.equal(race.forecastModel === 'v4', isV4, `${at}: both files name the same model`);

  assert.ok(conditions.races[race.id], `${at}: race conditions`);
  if (race.historical) assert.ok(replays.races[race.id] || NO_REPLAY[race.id], `${at}: replay, or a stated reason without one`);
  else assert.ok(race.entries, `${at}: where its card came from`);
}
for (const id of Object.keys(replays.races)) assert.ok(ids.includes(id), `${id}: replay of a published race`);
assert.equal(data.model.publishedRaces, ids.length, 'publishedRaces');
assert.deepEqual(data.model.v4.races, v4, 'v4 races named in forecasts.json');
assert.deepEqual(raw.model.v4.races, v4, 'v4 races named in pace_forecasts.json');
assert.deepEqual([...raw.model.v4.p2Late.appliedTo].sort(), v4, 'P2 applied to every v4 race');
assert.deepEqual(raw.model.v4.samplesByRace, Object.fromEntries(v4.map((id) => [id, raw.races[id].v4.samples])), 'samples per race');

// The scenarios (展開別予想) stand beside the normal forecast: same field, same scale. The 阪神JF trial is bundled in the app;
// later races carry theirs in the forecast file (regimes; scripts/v4/release.py refuses a race without them).
const shapes = [[regimes.race, regimes.top.map(({horse, pace, data}) => ({horse, pace, race: data}))],
  ...Object.entries(raw.races).filter(([, r]) => r.regimes).map(([id, r]) => [id, r.regimes.top])];
for (const [id, top] of shapes) {
  const normal = raw.races[id];
  assert.ok(normal, `${id}: scenario race is published`);
  assert.equal(top.length, 3, `${id}: three scenarios`);
  for (const {horse, pace, race: scenario} of top) {
    const at = `${id} scenario ${horse} ${pace}`;
    assert.ok(['fast', 'medium', 'slow'].includes(pace), at);
    assert.deepEqual([scenario.pace.basis, scenario.pace.bands], [normal.pace.basis, normal.pace.bands], `${at}: same pace scale as the normal forecast`);
    assert.deepEqual(Object.keys(scenario.horses).sort(), Object.keys(normal.horses).sort(), `${at}: same field`);
    assert.deepEqual(scenario.corners, normal.corners, at);
  }
}
for (const [id, names] of Object.entries(roster)) {
  const race = data.races.find((r) => r.id === id);
  assert.ok(race, `${id}: What-If of a published race`);
  assert.deepEqual(names, Object.fromEntries(race.horses.map((h) => [String(h.number), h.name])), `${race.name}: What-If field`);
  const samples = await json(`public/what-if/${id}.json`);
  assert.equal(samples.finish.length, samples.nums.length * 1000, `${race.name}: What-If samples`);
}
assert.throws(() => checkDataset({...data, races: [{...data.races[0], surface: '砂'}]}), /surface/);
assert.throws(() => courseFor({...data.races[0], trackCode: 99}), /コースを判定できません/);
const wrong = structuredClone(raw);
wrong.races[regimes.race].pace.label = 'H';
assert.equal(parsePaceForecast(wrong).ok, false, 'a label that contradicts its bands is refused');
console.log(`PASS: published data, ${ids.length} races (${v4.length} v4), one pace scale per model, scenarios on the normal forecast's scale`);

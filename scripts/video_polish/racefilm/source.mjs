// node scripts/video_polish/racefilm/source.mjs ROOT RACE VARIANT [SETS] [--pace FILE]
// node scripts/video_polish/racefilm/source.mjs --list [SETS] [--json]
// Read Web forecasts and original entries. Never use replays, actual placings or new samples.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync} from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import ts from 'typescript';
import * as T from 'three';

const here = fileURLToPath(new URL('.', import.meta.url));
const repo = path.resolve(here, '../../..');
const base = (...parts) => path.resolve(repo, ...parts);
const read = async p => JSON.parse(await fs.readFile(p, 'utf8'));
const digest = data => createHash('sha256').update(data).digest('hex');
const fileHash = async p => digest(await fs.readFile(p));
const normalize = value => value.normalize('NFKC').replace(/\s/g, '').toUpperCase();
const forecasts = base('public/data/forecasts.json');
const published = base('public/data/pace_forecasts.json');
const master = base('data/g1_races.json');

export function resolveRace(query, races, specs) {
  const key = normalize(query);
  const match = key.match(/^(\d{4})年?(.+)$/);
  const found = races.filter(r => {
    if (/^\d{16}$/.test(key)) return r.id === key;
    if (match && !r.date.startsWith(match[1])) return false;
    const names = specs.filter(s => [s.name, ...s.aliases].some(n => normalize(n) === normalize(r.name)));
    const aliases = names.flatMap(s => [s.name, s.id, ...s.aliases]);
    return [r.name, ...aliases].map(normalize).includes(match ? match[2] : key);
  });
  if (!found.length) throw Error(query + ' の保存済み予想がありません。--list で開催と展開を確認してください');
  if (found.length > 1) throw Error(query + ' の開催が複数あります。年またはIDを指定してください ' + found.map(r => r.id));
  return found[0];
}

export function cardFor(id) {
  const venv = base('../paddock-venv/Scripts/python.exe');
  const python = process.env.PADDOCK_PYTHON || (existsSync(venv) ? venv : 'python');
  const result = spawnSync(python, ['-X', 'utf8', '-B', path.join(here, 'read_card.py'), id],
    {encoding: 'utf8', windowsHide: true});
  if (result.error) throw result.error;
  if (result.status !== 0) throw Error(result.stderr.trim() || '出馬表の照合に失敗しました');
  return JSON.parse(result.stdout);
}

export function bindHorses(race, info, card, silks) {
  assert.equal(info.race_id, race.id);
  const titles = [info.race, card.race.name].map(normalize);
  assert.ok(titles.includes(normalize(race.name)), 'レース名が出馬表と一致しません');
  for (const k of ['venueCode', 'date', 'distance', 'surface', 'trackCode', 'venue']) {
    assert.equal(race[k], card.race[k], '出馬表との差異 ' + k);
  }
  assert.deepEqual(race.horses.map(h => [h.number, h.gate]), info.cards, '出走馬・枠番の不一致');
  return race.horses.map(h => {
    const entry = card.horses.find(e => e.number === h.number);
    for (const k of ['name', 'blinker', 'gate', 'weight', 'jockey']) {
      assert.equal(h[k], entry[k], h.number + '番の出馬表との差異 ' + k);
    }
    const registered = silks[[race.id, h.number, h.name].join('/')];
    const result = {...h};
    for (const k of ['ownerCode', 'silkLabel']) {
      if (h[k] && registered?.[k]) assert.equal(h[k], registered[k], h.number + '番の勝負服の差異 ' + k);
      result[k] = h[k] || registered?.[k];
      assert.ok(result[k], h.number + '番の勝負服が未登録 ' + k);
    }
    assert.ok(typeof h.blinker === 'boolean' && typeof h.coatCode === 'string', h.number + '番の馬具・毛色');
    return result;
  });
}

// Transpile the current checkout, including the same variant selector as the Web application.
export async function webModules() {
  const out = base('outputs');
  await fs.mkdir(out, {recursive: true});
  const tmp = await fs.mkdtemp(path.join(out, 'racefilm-'));
  try {
    await fs.writeFile(path.join(tmp, 'package.json'), '{"type":"module"}');
    const files = ['courseData', 'alignmentData', 'alignment', 'courses', 'trackGeometry', 'raceRoutes',
      'closingKick', 'horseGait', 'raceClock', 'raceLayout', 'playback', 'paceForecast', 'raceLighting',
      'raceSeason', 'regimes'];
    for (const name of files) {
      const src = await fs.readFile(base('app', name + '.ts'), 'utf8');
      const js = ts.transpileModule(src, {
        compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022},
      }).outputText.replace(/from '(\.\/[^']+)'/g, "from '$1.js'");
      await fs.writeFile(path.join(tmp, name + '.js'), js);
    }
    for (const name of ['jfRegimes', 'whatIfRaces']) {
      const src = await fs.readFile(base('app', name + '.json'), 'utf8');
      await fs.writeFile(path.join(tmp, name + '.json.js'), 'export default ' + src);
    }
    const api = {};
    for (const name of files) Object.assign(api, await import(pathToFileURL(path.join(tmp, name + '.js'))));
    return api;
  } finally {
    await fs.rm(tmp, {recursive: true, force: true});
  }
}

export async function paceFile(api, file) {
  const raw = await fs.readFile(file);
  const json = JSON.parse(raw);
  const parsed = api.parsePaceForecast(json);
  if (!parsed.ok) throw Error(file + ' ' + parsed.error);
  return {data: parsed.data, path: file, sha256: digest(raw), raw: json};
}

export function choices(api, race, file) {
  const set = api.variantsFor(file.data, race, file.path === published);
  if (set?.error) throw Error(set.error);
  const all = [];
  if (file.data.races[race.id]) all.push({name: 'モデル予想', key: 'normal', file: file.data});
  for (const [i, value] of (set?.variants || []).entries()) all.push({...value, key: 'ABC'[i]});
  return all;
}

function selected(options, variant) {
  const request = normalize(variant);
  return options.find(v => (v.key === 'normal' ? ['通常', '通常予想', 'モデル予想', 'NORMAL'] :
    [v.key, '展開' + v.key, normalize(v.name)]).includes(request));
}

function localPace(race) {
  const paths = [...new Set([repo, base('../paddock-studio')])].map(p =>
    path.join(p, 'outputs/release', race.id, 'v4/pace_forecasts.json')).filter(existsSync);
  return paths;
}

export async function resolvePace(api, race, variant, file, explicit) {
  let options = choices(api, race, file);
  let choice = selected(options, variant);
  // Older local race-specific regimes can coexist with the published normal forecast.
  if (!choice && !explicit && options.length === 1 && options[0].key === 'normal' &&
      /^(?:展開)?[ABC](?:_.*)?$/.test(normalize(variant))) {
    const candidates = localPace(race);
    if (candidates.length > 1) throw Error('保存した展開予想が複数あります。--pace FILE で選択してください');
    if (candidates.length === 1) {
      file = await paceFile(api, candidates[0]);
      options = choices(api, race, file);
      choice = selected(options, variant);
    }
  }
  if (!choice) throw Error(race.name + ' に ' + variant + ' は保存されていません。選択可 ' + options.map(x => x.name));
  const matched = api.paceForRace(choice.file, race);
  if (!matched.pace) throw Error(matched.reason || '対象レースのペース予想がありません');
  const source = {path: file.path, sha256: file.sha256, generatedAt: file.data.generatedAt};
  if (file.path !== published) {
    // A pace entry is keyed by number, not by horse name. Cross-check the
    // announced field that shipped with a locally stored release.
    const paired = path.join(path.dirname(file.path), 'forecasts.json');
    const companion = await fs.readFile(paired);
    const same = JSON.parse(companion).races.filter(r => r.id === race.id);
    assert.equal(same.length, 1, '展開に付属する出馬表は1件必要です');
    const roster = r => [r.date, r.venueCode, r.distance, r.surface, r.trackCode,
      r.horses.map(h => [h.number, h.name, h.gate, h.jockey, h.weight, h.blinker])];
    assert.deepEqual(roster(same[0]), roster(race), '保存された展開と出走馬が違います');
    source.field = {path: paired, sha256: digest(companion)};
  }
  const entry = file.raw.races[race.id];
  if (entry?.v4?.inputs) source.inputs = entry.v4.inputs;
  if (choice.key !== 'normal') {
    let origin = entry?.regimes;
    if (!origin) {
      const legacy = base('app/jfRegimes.json');
      origin = await read(legacy);
      assert.ok(file.path === published && origin.race === race.id, '今回の展開と阪神JF試験版の差異');
      source.legacy = {path: legacy, sha256: await fileHash(legacy)};
    }
    const shape = origin.top['ABC'.indexOf(choice.key)];
    source.representative = {horse: choice.horse, sample: shape.sample, samples: shape.samples,
      probability: shape.probability};
  }
  const forecast = choice.file.races[race.id];
  assert.deepEqual(Object.keys(forecast.horses).map(Number).sort((a,b) => a-b), race.horses.map(h => h.number),
    'ペース予想と馬番が不一致');
  return {choice, source, forecast, pace: matched.pace};
}

function settingsFor(api, race, info, going) {
  const conditions = {weather: info.weather_code, going, courseDay: info.meeting.courseDay, postTime: info.post_time};
  assert.ok(Number.isInteger(conditions.courseDay) && conditions.courseDay > 0, '開催日数が不明です');
  const web_xyz = api.raceSunOffset(race.date, race.venueCode, info.post_time).normalize().toArray();
  const sun = {web_xyz, blender_xyz: [web_xyz[0], -web_xyz[2], web_xyz[1]],
    elevation_deg: api.solarElevation(race.date, race.venueCode, info.post_time)};
  const day = api.dayOfYear(race.date);
  const color = x => ({...x, main: x.main.toArray(), patch: x.patch.toArray(), blossom: x.blossom.toArray()});
  const season = {zelkova: color(api.foliage('zelkova', day)), enkianthus: color(api.shrubFoliage('enkianthus', day)),
    azalea: color(api.shrubFoliage('azalea', day))};
  return {conditions, source_conditions: {source: 'inputs/race.json / app/raceLighting.ts', sun}, season};
}

export function sampleAll(api, race, plan, route) {
  const {RACE_METRES_PER_SECOND: v, RACE_FPS: fps} = api;
  assert.equal(fps, 60);
  const finish = api.sampleLayouts(plan.layouts, race.distance, plan.knots);
  const limit = Math.ceil((race.distance + Math.max(...finish.map(p => p.gap)) + 1) / v * fps) + 4 * fps;
  const frames = [];
  let goal = null, last = null;
  for (let j = 0; j <= limit; j++) {
    const seconds = j / fps, travel = seconds * v;
    const field = api.sampleLayouts(plan.layouts, travel, plan.knots).map(({gap, lane}, i) => {
      const at = Math.max(0, travel - gap);
      const {point, tangent} = route.sample(at, lane);
      const a = route.sample(at + 2, lane).point, b = route.sample(Math.max(at - 2, 0), lane).point;
      const tilt = Math.atan2(a.y - b.y, Math.hypot(a.x - b.x, a.z - b.z));
      const q = new T.Quaternion().setFromEuler(new T.Euler(0, -Math.atan2(tangent.z, tangent.x), tilt));
      const kick = api.kickAt(at, plan.kicks[i]);
      const xyz = point.toArray(), spin = q.toArray(), phase = api.stridePhase(at, false, kick);
      assert.ok([at, gap, lane, ...xyz, ...spin, phase, kick.level].every(Number.isFinite), 'Invalid coordinate at ' + j);
      return {n: race.horses[i].number, at, gap, lane, p: xyz, q: spin, phase, k: kick.level};
    });
    assert.equal(field.length, race.horses.length);
    if (j === 0) assert.ok(field.every(h => h.at === 0));
    else assert.ok(field.every((h, i) => h.n === race.horses[i].number && h.at + 1e-6 >= frames[j-1].field[i].at),
      '馬番または前進方向の異常 ' + j);
    if (goal === null && field.some(h => h.at >= race.distance)) goal = j;
    if (last === null && field.every(h => h.at >= race.distance)) last = j;
    frames.push({seconds, travel, field});
    if (last !== null && j >= goal + 4 * fps) break;
  }
  assert.ok(goal > 0 && last >= goal && frames.length > goal + 4 * fps, '走行データが足りません');
  const metres = Math.max(race.distance + 80, Math.ceil(frames.at(-1).travel));
  const points = Array.from({length: metres * 4 + 1}, (_, i) =>
    [...route.sample(i / 4, 0).point.toArray(), ...route.sample(i / 4, 1).point.toArray()]);
  return {frames, points, finish, goal, last, end: frames.length - 1, fps};
}

export async function routeFor(api, race, info, sets) {
  const {slug, kind, left} = api.courseFor(race);
  const key = [slug, kind, race.distance].join('-');
  const filename = path.join(sets, key, 'route.json');
  const data = await read(filename);
  assert.deepEqual([data.id, data.venue, data.code, data.kind, data.distance, data.surface, data.left],
    [key, race.venue, race.venueCode, kind, race.distance, race.surface, left], 'コースと出馬表の差異');
  assert.ok(data.races.some(r => r.id === info.master_id), 'この経路に指定レースの登録がありません');
  const track = api.makeTrack(race, kind);
  assert.equal(data.elevationScale, track.elevationScale, '高さ倍率の差異');
  const route = api.makeRoute(race, track);
  assert.equal(data.route.length, race.distance / data.step + 1);
  for (const [i, row] of data.route.entries()) {
    const p = route.sample(i * data.step).point;
    assert.ok(Math.hypot(row[0] - p.x, row[1] + p.z, row[2] - p.y) < 1e-5, '経路の差異 ' + i);
  }
  return {key, left, route, sha256: await fileHash(filename)};
}

export async function prepare(api, raw, sets, silks) {
  const {info, card, going} = cardFor(raw.id);
  const race = {...raw, horses: bindHorses(raw, info, card, silks)};
  const course = await routeFor(api, race, info, sets);
  const settings = settingsFor(api, race, info, going);
  return {info, card, race, course, settings};
}

export function playback(api, race, choice, pace) {
  const plan = api.buildPlayback(race, 'forecast', undefined, pace);
  assert.equal(plan.source, 'pace');
  if (choice.horse) {
    const first = plan.checkpoints.find(c => c.corner);
    assert.equal(race.horses[first.ranks.indexOf(1)].number, choice.horse, '展開の先頭馬が違います');
  }
  return plan;
}

// Keep a missing condition or an unusable local release visible, without
// suppressing races or creating multi-megabyte frame files for a listing.
async function status(api, raw, sets, silks, file, explicit) {
  const row = {race_id: raw.id, race: raw.name, horses: raw.horses.length, variants: []};
  try {
    const {info, race, course} = await prepare(api, raw, sets, silks);
    Object.assign(row, {course_key: course.key, left: course.left, weather: info.weather, going: info.going,
      entries: info.sources.entries.historical ? 'DB出馬登録' : info.sources.entries.file,
      conditions: info.sources.approved_conditions || info.sources.conditions.file});
    const options = choices(api, race, file);
    const keys = options.map(v => v.key);
    if (!explicit && keys.length === 1 && keys[0] === 'normal' && localPace(race).length) keys.push('A', 'B', 'C');
    if (!keys.length) throw Error('保存されたペース予想がありません');
    for (const key of keys) {
      try {
        const {choice, source, pace} = await resolvePace(api, race, key, file, explicit);
        playback(api, race, choice, pace);
        row.variants.push({key, name: choice.name, source});
      } catch (e) {
        row.variants.push({key, error: e.message});
      }
    }
  } catch (e) {
    row.error = e.message;
  }
  row.ready = row.variants.some(v => !v.error);
  return row;
}

async function run() {
  const {positionals, values} = parseArgs({allowPositionals: true,
    options: {list: {type: 'boolean'}, json: {type: 'boolean'}, pace: {type: 'string'}}});
  const api = await webModules();
  const races = (await read(forecasts)).races;
  const specs = (await read(master)).races;
  const silks = await read(base('app/raceSilks.json'));
  const sets = path.resolve(positionals[values.list ? 0 : 3] || base('../work/AS34-courses'));
  const file = await paceFile(api, values.pace ? path.resolve(values.pace) : published);
  if (values.list) {
    assert.ok(positionals.length <= 1, '--list [SETS] [--json]');
    const rows = [];
    for (const race of races) rows.push(await status(api, race, sets, silks, file, Boolean(values.pace)));
    if (!rows.length) throw Error('保存された予想がありません');
    if (values.json) console.log(JSON.stringify(rows, null, 2));
    else for (const r of rows) {
      const labels = r.variants.map(v => v.error ? v.key + '不可 ' + v.error :
        v.name + (v.source.field ? '(保存版)' : ''));
      console.log([r.race_id, r.race, r.ready ? '入力確認済み' : '保留', labels.join(' / '),
        r.error || [r.weather, r.going, r.entries, r.conditions].join(' ')].join('\t'));
    }
    return;
  }
  assert.ok([3, 4].includes(positionals.length),
    'node scripts/video_polish/racefilm/source.mjs ROOT RACE VARIANT [SETS] [--pace FILE] または --list');
  const [dest, name, variant] = positionals;
  const root = path.resolve(dest);
  const raw = resolveRace(name, races, specs);
  const {choice, pace, forecast, source} = await resolvePace(api, raw, variant, file, Boolean(values.pace));
  const {info, card, race, course, settings} = await prepare(api, raw, sets, silks);
  const plan = playback(api, race, choice, pace);
  const {frames, points, ...clock} = sampleAll(api, race, plan, course.route);
  const complete = {race, variant: choice.name, plan, conditions: settings.conditions, ...clock,
    start: 0, speed: 1, cameraMode: 'pack', width: 1920, height: 1080, normalEnd: api.playbackEndProgress(race, plan)};
  const job = {race_id: race.id, course_key: course.key, left: course.left, variant: choice.name, sets,
    variant_key: choice.key, pace: source, route_sha256: course.sha256, forecasts_sha256: await fileHash(forecasts)};
  for (const sub of ['inputs', 'work']) await fs.mkdir(path.join(root, sub), {recursive: true});
  const files = {'inputs/settings': settings, 'inputs/race': info, 'inputs/entries': card,
    'inputs/forecast': forecast, 'work/complete-plan': complete, 'work/route': points, 'work/web': frames, job};
  for (const key of Object.keys(files)) {
    if (existsSync(path.join(root, key + '.json'))) throw Error('既存入力を保護します。別の保存先を指定してください ' + root);
  }
  for (const [key, data] of Object.entries(files)) {
    await fs.writeFile(path.join(root, key + '.json'), JSON.stringify(data), {flag: 'wx'});
  }
  console.log(JSON.stringify({...job, goal: clock.goal, last: clock.last, end: clock.end, horses: race.horses.length}));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  run().catch(e => {
    console.error(e.message);
    process.exitCode = 1;
  });
}

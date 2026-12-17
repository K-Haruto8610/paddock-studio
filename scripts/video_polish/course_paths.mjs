// node scripts/video_polish/course_paths.mjs OUTPUT [--elevation 1]
// The same inner rail and race-distance parameters as TrackScene. No forecast, date,
// horse entries, or weather are needed to build the standard venue courses.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import ts from 'typescript';

const root = fileURLToPath(new URL('../../', import.meta.url));
const {positionals, values} = parseArgs({
  allowPositionals: true,
  options: {elevation: {type: 'string'}},
});
assert.equal(positionals.length, 1, 'node scripts/video_polish/course_paths.mjs OUTPUT [--elevation 1]');
const scale = values.elevation === undefined ? undefined : Number(values.elevation);
assert.ok(scale === undefined || (Number.isFinite(scale) && scale > 0), 'Invalid height multiplier');
const output = path.resolve(positionals[0]);

// Compile this checkout's TS modules without a second implementation of the curves.
// Keep temporary modules below the repo so the same three.js package is resolved.
async function geometry() {
  const scratch = path.join(root, 'outputs');
  await fs.mkdir(scratch, {recursive: true});
  const dir = await fs.mkdtemp(path.join(scratch, 'course-paths-'));
  try {
    const files = ['courseData', 'alignmentData', 'alignment', 'courses', 'trackGeometry', 'raceRoutes'];
    for (const name of files) {
      const source = await fs.readFile(path.join(root, 'app', name + '.ts'), 'utf8');
      const js = ts.transpileModule(source, {
        compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022},
      }).outputText.replace(/from '(\.\/[^']+)'/g, "from '$1.js'");
      await fs.writeFile(path.join(dir, name + '.js'), js);
    }
    const load = name => import(pathToFileURL(path.join(dir, name + '.js')));
    return {...await load('courses'), ...await load('trackGeometry'), ...await load('raceRoutes')};
  } finally {
    await fs.rm(dir, {recursive: true, force: true});
  }
}
const {makeTrack, makeRoute, courseFor, availableKinds, drawingFor} = await geometry();
const {races} = JSON.parse(await fs.readFile(path.join(root, 'data/g1_races.json'), 'utf8'));

// Blender [X, Y, Z, outward X, outward Y]. A positive lane is away from the infield.
// Use 1 µm quantization for positions, finer precision for the horizontal unit normal.
const round = n => +n.toFixed(6);
function row({point: p, outward: n}) {
  assert.ok([p.x, p.y, p.z].every(Number.isFinite) && Math.abs(Math.hypot(n.x, n.z) - 1) < 1e-8);
  return [round(p.x), round(-p.z), round(p.y), +n.x.toFixed(9), +(-n.z).toFixed(9)];
}

function circuit(track) {
  const {lap, width, sample} = track;
  const count = Math.ceil(lap / 2);
  const points = Array.from({length: count}, (_, i) => row(sample(lap * i / count)));
  return {lap, width, points};
}

// The branch's geometric length differs from its allocation on the race clock.
// Locate its last point in race metres, not by multiplying the geometric length.
function pocket(route, distance) {
  const strip = route.chuteSurface;
  if (!strip) return {chuteLength: 0, chute: null};
  const {length, width, sample} = strip;
  const end = sample(1).point;
  const gap = d => route.sample(d).point.distanceToSquared(end);
  let best = 0, bestGap = gap(0);
  // Only look on the first lap. Hanshin 2,200m revisits this join.
  for (let d = 2; d <= Math.min(distance, length * 2); d += 2) {
    const error = gap(d);
    if (error < bestGap) {
      best = d;
      bestGap = error;
    }
  }
  let a = Math.max(0, best - 2), b = Math.min(distance, best + 2);
  for (let i = 0; i < 60; i++) {
    const l = a + (b - a) / 3, r = b - (b - a) / 3;
    if (gap(l) < gap(r)) b = r;
    else a = l;
  }
  const chuteLength = round((a + b) / 2);
  assert.ok(chuteLength > 0 && gap(chuteLength) < 1e-7);
  assert.ok(route.sample(chuteLength / 2).point.distanceTo(sample(0.5).point) < 0.001);
  const count = Math.ceil(length / 2);
  const points = Array.from({length: count + 1}, (_, i) => row(sample(i / count)));
  return {chuteLength, chute: {length: round(length), width, points}};
}

const byId = new Map();
for (const race of races) {
  const options = race.trackCodes.map(trackCode => ({...race, trackCode}));
  const {slug, kind} = courseFor(options[0]);
  assert.ok(options.every(r => courseFor(r).kind === kind), race.name + ': ambiguous course');
  const id = [slug, kind, race.distance].join('-');
  if (!byId.has(id)) byId.set(id, []);
  byId.get(id).push(options[0]);
}
assert.equal(byId.size, 17);
assert.equal(races.length, 24);
assert.equal(new Set(races.map(r => r.id)).size, races.length);
const files = [];
for (const [id, group] of byId) {
  const race = group[0];
  const {venue, venueCode: code, distance, surface} = race;
  const {slug, kind, left, straight} = courseFor(race);
  const tracks = {};
  for (const key of availableKinds(race)) {
    const drawing = drawingFor(code);
    assert.ok(drawing.rails[key] && drawing.profiles[key], id + ': missing ' + key);
    tracks[key] = circuit(makeTrack(race, key, scale));
  }
  const track = makeTrack(race, kind, scale);
  const route = makeRoute(race, track);
  assert.ok(route.spec && distance % 2 === 0, id);
  const points = Array.from({length: distance / 2 + 1}, (_, i) => row(route.sample(2 * i)));
  assert.ok(route.sample(distance).point.distanceTo(track.sample(0).point) < 0.001, id + ': finish');
  const {chuteLength, chute} = pocket(route, distance);
  files.push({
    id, venue, code, slug, kind, distance, left, width: track.width, straight, surface,
    source: route.source, elevationScale: track.elevationScale, step: 2,
    first: route.spec.first ?? kind, plan: route.spec.plan,
    markError: route.markError === null ? null : round(route.markError),
    races: group.map(({id, name}) => ({id, name})),
    route: points, tracks, chuteLength, chute,
  });
}
await fs.mkdir(output, {recursive: true});
for (const file of files) {
  await fs.writeFile(path.join(output, file.id + '.json'), JSON.stringify(file) + '\n');
  console.log(file.id, file.races.length, 'race(s)', file.source, 'height', file.elevationScale, 'chute', file.chuteLength);
}

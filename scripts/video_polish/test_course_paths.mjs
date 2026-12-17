// node --test scripts/video_polish/test_course_paths.mjs
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {G1_RACES} from '../g1_races.mjs';

const script = fileURLToPath(new URL('./course_paths.mjs', import.meta.url));
const master = JSON.parse(await fs.readFile(new URL('../../data/g1_races.json', import.meta.url), 'utf8'));
const read = async (directory, name) => JSON.parse(await fs.readFile(path.join(directory, name), 'utf8'));

// The same progression and join tolerances used by scripts/check_geometry.mjs.
// The official distance is a path parameter, not the 3D arc length.
function checkPoints(points, left) {
  let length = 0;
  for (const [i, point] of points.entries()) {
    const [x, y, z, nx, ny] = point;
    assert.ok(Math.abs(Math.hypot(nx, ny) - 1) < 1e-8);
    if (!i) continue;
    const [x0, y0, z0] = points[i - 1];
    const run = Math.hypot(x - x0, y - y0);
    assert.ok(run > 0 && run < 5 && Math.abs(z - z0) < 0.8);
    const cross = ((x - x0) * ny - (y - y0) * nx) / run;
    assert.ok((left ? -cross : cross) > 0.99, 'outward vector does not face away from the infield');
    length += Math.hypot(run, z - z0);
  }
  return length;
}

function compareScale(point, raw, scale) {
  const [x, y, z, nx, ny] = point;
  const [ax, ay, az, anx, any] = raw;
  assert.deepEqual([ax, ay, anx, any], [x, y, nx, ny]);
  assert.ok(Math.abs(z - az * scale) < 0.000005);
}

test('Blender paths cover the 24 standard GⅠ races in both Web and true height units', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'paddock-course-paths-'));
  t.after(() => fs.rm(dir, {recursive: true, force: true}));
  const web = path.join(dir, 'web'), metres = path.join(dir, 'metres');
  execFileSync(process.execPath, [script, web]);
  execFileSync(process.execPath, [script, metres, '--elevation', '1']);
  const files = await fs.readdir(web);
  assert.equal(files.length, 17);
  assert.deepEqual(files, await fs.readdir(metres));
  const ids = [], venues = new Map();
  for (const file of files) {
    const data = await read(web, file), raw = await read(metres, file);
    const {id, code, distance, kind, left, route, tracks, source, elevationScale, races, surface} = data;
    assert.equal(file, id + '.json');
    assert.equal(elevationScale, code === '08' ? 4 : 8);
    assert.equal(raw.elevationScale, 1);
    assert.equal(left, ['05', '07'].includes(code));
    assert.equal(source, G1_RACES.find(([venue, ground, , d]) =>
      venue === code && ground === surface && d === distance)[4]);
    assert.equal(data.step, 2);
    assert.equal(route.length, distance / data.step + 1);
    for (const item of [data, raw]) {
      // A closed Three.js curve uses one-sided numerical tangents at u=0 and u=1.
      const finish = item.route.at(-1), post = item.tracks[kind].points[0];
      assert.deepEqual(finish.slice(0, 3), post.slice(0, 3));
      assert.ok(Math.hypot(finish[3] - post[3], finish[4] - post[4]) < 0.01);
    }
    const length = checkPoints(route, left);
    checkPoints(raw.route, left);
    assert.ok(Math.abs(length / distance - 1) < (source === 'pinned' ? 0.05 : 0.03));
    if (source === 'chute') {
      assert.ok(data.chuteLength > 0 && data.chuteLength < distance);
      assert.deepEqual(data.chute.points[0], route[0]);
      // makeRoute fits chutes in 3D before resampling. At a new height the
      // arc length and even the count of points on that strip can change.
      for (const item of [data, raw]) {
        assert.equal(item.chute.points.length, Math.ceil(item.chute.length / 2) + 1);
        checkPoints(item.chute.points, left);
      }
    } else {
      assert.equal(data.chuteLength, 0);
      assert.equal(data.chute, null);
    }
    assert.equal(data.first, source === 'mixed' ? 'outer' : kind);
    if (venues.has(code)) assert.deepEqual(tracks, venues.get(code));
    else venues.set(code, tracks);
    for (const [key, {lap, points}] of Object.entries(tracks)) {
      assert.equal(points.length, Math.ceil(lap / 2));
      const flat = raw.tracks[key].points;
      checkPoints([...points, points[0]], left);
      assert.equal(flat.length, points.length);
      points.forEach((point, i) => compareScale(point, flat[i], elevationScale));
    }
    for (const race of races) {
      const spec = master.races.find(item => item.id === race.id);
      assert.deepEqual([race.name, code, data.venue, surface, distance],
        [spec.name, spec.venueCode, spec.venue, spec.surface, spec.distance]);
      ids.push(race.id);
    }
  }
  assert.equal(venues.size, 5);
  assert.deepEqual(ids.sort(), master.races.map(r => r.id).sort());
});

import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';

const root = process.argv[2];
let state = 20261216;
function jitter() {
  state = (Math.imul(1664525, state) + 1013904223) >>> 0;
  return (state / 2 ** 32 * 2 - 1) * 0.3;
}
// Footfalls from horseGait.ts, suspension at the peak of the Blender bounce.
function distance(phase) {
  return Math.min(...[0, .1, .3, .4, .89, 1].map(x => Math.abs(phase % 1 - x)));
}
for (const form of ['normal', 'A', 'B', 'C']) {
  const dir = path.join(root, form);
  const read = name => JSON.parse(fs.readFileSync(path.join(dir, name + '.json'), 'utf8'));
  const web = read('web'), cameras = read('web-camera'), plan = read('complete-plan');
  assert.equal(plan.fps, 60);
  assert.equal(plan.speed, 1);
  assert.equal(cameras.at(-1).source, plan.goal);
  const tracks = Array.from({length: 16}, () => []);
  const frames = cameras.map(({k, source}, index) => {
    assert.equal(k, index);
    assert.equal(source, 2 * k);
    const field = web[source].field;
    assert.equal(field.length, 16);
    field.forEach(({n, phase, p, q}, i) => {
      assert.equal(n, i + 1);
      assert([phase, ...p, ...q].every(Number.isFinite));
      tracks[i].push(phase);
    });
    return [];
  });
  const counts = [];
  tracks.forEach((track, i) => {
    let pose = 0, next = 0, angle;
    for (let k = 0; k < track.length; k++) {
      if (k === next) {
        pose = k;
        angle = jitter();
        next = k + 5;
        if (k + 6 < track.length && distance(track[k+6]) < distance(track[k+5])) next++;
      }
      frames[k].push({n:i+1, pose, phase:track[pose], rollDeg:angle});
    }
    for (let start = 0; start + 60 <= frames.length; start++) {
      let count = 0;
      for (let k = start; k < start + 60; k++) if (frames[k][i].pose === k) count++;
      assert(count >= 10 && count <= 12);
      counts.push(count);
    }
  });
  fs.writeFileSync(path.join(dir, 'poses.json'), JSON.stringify(frames));
  console.log(form, frames.length, Math.min(...counts), Math.max(...counts));
}

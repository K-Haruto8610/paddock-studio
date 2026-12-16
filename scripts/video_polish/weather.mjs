// Export Cycles input from the same TypeScript table and seeded geometry as the Web replay.
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
import ts from 'typescript';
import * as T from 'three';

const write = process.argv[2] === '--write';
assert.ok(write || process.argv[2] === '--check', 'Pass --write or --check');
const out = 'blender/weather_data';
const modules = 'outputs/polish-weather';
await fs.mkdir(modules, {recursive: true});
if (write) await fs.mkdir(out, {recursive: true});
for (const name of ['scenery', 'raceWeather']) {
  const source = await fs.readFile('app/' + name + '.ts', 'utf8');
  const js = ts.transpileModule(source, {compilerOptions: {
    module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022,
  }}).outputText.replace("from './scenery'", "from './scenery.mjs'");
  await fs.writeFile(path.join(modules, name + '.mjs'), js);
}
const web = await import(pathToFileURL(path.resolve(modules, 'raceWeather.mjs')));
const presets = {};
const clouds = new Map();
for (const name of web.WEATHERS) {
  const look = web.WEATHER_LOOKS[name];
  const preset = presets[name] = {...look, label: web.WEATHER_LABEL[name]};
  const world = new T.Scene();
  if (!web.addPrecipitation(world, look)) continue;
  const [effect] = world.children;
  const {uFall, uBox, uLength, uOpacity} = effect.material.uniforms;
  const {position, aSeed} = effect.geometry.attributes;
  const stride = effect.isPoints ? 1 : 2;
  const count = position.count / stride;
  Object.assign(preset, {count, box: uBox.value.toArray(), velocity: uFall.value.toArray(),
    length: uLength.value, opacity: uOpacity.value});
  // Store x, y, z and the per-particle speed seed, little-endian float32.
  const data = Buffer.alloc(count * 16);
  for (let i = 0; i < count; i++) {
    const k = i * stride;
    for (let j = 0; j < 3; j++) data.writeFloatLE(position.array[k * 3 + j], 16 * i + 4 * j);
    data.writeFloatLE(aSeed.getX(k), 16 * i + 12);
  }
  const previous = clouds.get(look.falling);
  if (previous) {
    const n = Math.min(previous.length, data.length);
    assert.ok(previous.subarray(0, n).equals(data.subarray(0, n)), 'Shared particle seed changed');
    if (previous.length >= data.length) continue;
  }
  clouds.set(look.falling, data);
}
for (const [name, data] of clouds) {
  const file = path.join(out, name + '.f32');
  if (write) await fs.writeFile(file, data);
  else assert.ok(data.equals(await fs.readFile(file)), file + ' differs from the Web replay');
}
const file = path.join(out, 'looks.json');
if (write) await fs.writeFile(file, JSON.stringify(presets, null, 2) + '\n');
else assert.deepEqual(JSON.parse(await fs.readFile(file, 'utf8')), presets);
console.log(write ? 'Wrote' : 'Verified', Object.keys(presets).join(', '));

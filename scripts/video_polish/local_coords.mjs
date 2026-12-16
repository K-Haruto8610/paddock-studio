// ローカル生成の等速座標：画面と同じ関数（variantsFor → paceForRace → buildPlayback → sampleLayouts）で、展開ごとの再生プランと
// 1 倍速・60fps の全馬の位置を書き出す（Issue #28、2026-12-16）。3D は描かない。TrackScene の placeHorses と同じく
// 走路上の位置 at = max(0, travel − gap)、内外 lane は sampleLayouts の値。
//
//   node scripts/video_polish/local_coords.mjs <RACE_CODE> <pace_forecasts.json> <保存先フォルダー>
//
// 保存先に normal/・A/・B/・C/ を作り、それぞれに plan.json（再生プランとその元の予想）と coords.json（等速座標）を書く。
// レースの出走表は画面と同じ public/data/forecasts.json から読む。形が 3 つでない・出走表と合わないときは止める。
// 座標は発走（0 コマ）から最後尾が決勝線を 1 m 過ぎるコマまで。先頭が決勝線に初めて届くコマ（goal）と、
// 画面の動画の終わり（playbackEndProgress、2 倍速の動画ではこのコマの半分の時刻）を別に記録する。
import ts from 'typescript';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {pathToFileURL} from 'node:url';

const [code, paceFile, outDir] = process.argv.slice(2);
if (!/^\d{16}$/.test(code ?? '') || !paceFile || !outDir) throw Error('使い方：<RACE_CODE> <pace_forecasts.json> <保存先フォルダー>');

const lib = path.resolve('outputs/coords-lib');
await fs.mkdir(lib, {recursive: true});
for (const name of ['courseData', 'alignmentData', 'alignment', 'courses', 'raceLayout', 'playback', 'paceForecast', 'closingKick', 'regimes', 'raceClock']) {
  const src = await fs.readFile(`app/${name}.ts`, 'utf8');
  const js = ts
    .transpileModule(src, {compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022}})
    .outputText.replace(/from '(\.\/[^']+)'/g, "from '$1.js'");
  await fs.writeFile(path.join(lib, name + '.js'), js);
}
for (const name of ['jfRegimes', 'whatIfRaces']) {
  await fs.writeFile(path.join(lib, name + '.json.js'), 'export default ' + await fs.readFile(`app/${name}.json`, 'utf8'));
}
const load = (name) => import(pathToFileURL(path.join(lib, name + '.js')));
const {buildPlayback, playbackEndProgress} = await load('playback');
const {sampleLayouts} = await load('raceLayout');
const {variantsFor} = await load('regimes');
const {parsePaceForecast, paceForRace} = await load('paceForecast');
const {RACE_FPS, RACE_METRES_PER_SECOND} = await load('raceClock');

const data = JSON.parse(await fs.readFile('public/data/forecasts.json', 'utf8'));
const replays = JSON.parse(await fs.readFile('public/data/replays.json', 'utf8'));
const race = data.races.find((r) => r.id === code);
assert.ok(race, `${code} が public/data/forecasts.json に無い`);
const rawText = await fs.readFile(paceFile, 'utf8');
const parsed = parsePaceForecast(JSON.parse(rawText));
assert.ok(parsed.ok, `展開予想JSONが読めない：${parsed.error}`);
const set = variantsFor(parsed.data, race, false);
assert.ok(set && 'variants' in set, `展開別の予想が無い：${JSON.stringify(set)}`);
assert.equal(set.variants.length, 3, '形が 3 つでない');

const shapes = [
  {dir: 'normal', name: 'モデル予想', file: parsed.data},
  ...set.variants.map((v, i) => ({dir: 'ABC'[i], name: v.name, file: v.file, horse: v.horse, share: v.share, samples: v.samples})),
];
const summary = [];
for (const s of shapes) {
  const match = paceForRace(s.file, race);
  assert.ok(match.pace, `${s.name}：${match.reason}`);
  // The page passes the race's replay too; a forecast never reads it (check_pace.mjs asserts this).
  const plan = buildPlayback(race, 'forecast', replays.races[race.id], match.pace);
  assert.equal(plan.source, 'pace', `${s.name}：取り込んだ予想で再生していない`);
  const endProgress = playbackEndProgress(race, plan);
  const finishGaps = sampleLayouts(plan.layouts, race.distance, plan.knots).map((p) => p.gap);
  const lastTravel = race.distance + Math.max(...finishGaps) + 1;
  const lastFrame = Math.ceil((lastTravel / RACE_METRES_PER_SECOND) * RACE_FPS);
  const frames = [];
  let goal = null;
  for (let j = 0; j <= lastFrame; j++) {
    const seconds = j / RACE_FPS, travel = seconds * RACE_METRES_PER_SECOND;
    const placements = sampleLayouts(plan.layouts, travel, plan.knots);
    const field = placements.map((p, i) => ({n: race.horses[i].number, at: Math.max(0, travel - p.gap), gap: p.gap, lane: p.lane}));
    if (goal === null && Math.max(...field.map((h) => h.at)) >= race.distance) goal = j;
    frames.push({frame: j, seconds, travel, field});
  }
  assert.ok(goal !== null, `${s.name}：先頭が決勝線に届かない`);
  assert.ok(frames[0].field.every((h) => h.at === 0), `${s.name}：発走のコマで全馬が発馬機にいない`);
  if (s.horse) {
    // The shape's leader leads at its first corner in the plan (the forecast file's own check, repeated on what is played).
    const c = plan.checkpoints.find((c) => c.corner);
    const i = race.horses.findIndex((h) => h.number === s.horse);
    assert.equal(c.ranks[i], 1, `${s.name}：最初の角の先頭が ${s.horse} 番でない`);
  }
  const videoEndFrame = Math.ceil((endProgress * race.distance / RACE_METRES_PER_SECOND) * RACE_FPS);
  const dir = path.resolve(outDir, s.dir);
  await fs.mkdir(dir, {recursive: true});
  const source = {paceFile: path.resolve(paceFile), paceSha256: crypto.createHash('sha256').update(rawText).digest('hex')};
  await fs.writeFile(path.join(dir, 'plan.json'), JSON.stringify({race: code, scenario: s.name, ...source,
    forecast: s.file.races[code], plan, endProgress}, null, 1) + '\n');
  const coords = {race: code, scenario: s.name, ...source, fps: RACE_FPS, speed: 1, metresPerSecond: RACE_METRES_PER_SECOND,
    distance: race.distance, goalFrame: goal, videoEndFrame, lastFrame,
    horses: race.horses.map((h) => ({number: h.number, gate: h.gate, name: h.name})),
    note: 'at = 走路に沿った距離（m、発馬機から）、lane = 内ラチからの横位置（m）、gap = 先頭からの差（m）。2 倍速の動画の時刻 t は frame / 60 / 2',
    frames};
  await fs.writeFile(path.join(dir, 'coords.json'), JSON.stringify(coords) + '\n');
  summary.push({dir: s.dir, scenario: s.name, goalFrame: goal, videoEndFrame, lastFrame,
    leaderAtFirstCorner: race.horses[plan.checkpoints.find((c) => c.corner).ranks.indexOf(1)].number});
}
console.log(JSON.stringify(summary, null, 1));

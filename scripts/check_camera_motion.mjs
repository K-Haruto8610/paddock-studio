// Plays the published races through the app's own camera timeline (no browser) and measures, in every
// 1/60 s frame, where the leader is in the picture and how fast it slides across it.
// Fails when the broadcast camera lets the leader slide faster than LIMIT (a shot change once threw it out of
// the picture at 81–95 px a frame). The pack camera is measured only with --report.
// Usage: node scripts/check_camera_motion.mjs [--report] [--race <id>] [--trace <from progress>,<to progress>]
import assert from 'node:assert/strict';
import ts from 'typescript';
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import * as T from 'three';

const arg = (name) => { const i = process.argv.indexOf(name); return i < 0 ? undefined : process.argv[i + 1]; };
const out = path.resolve('outputs/camera-motion');
await fs.mkdir(out, {recursive: true});
for (const file of await fs.readdir('app')) {
  if (file.endsWith('.json')) {
    await fs.writeFile(path.join(out, `${file}.js`), `export default ${await fs.readFile(`app/${file}`, 'utf8')};`);
  } else if (file.endsWith('.ts') && !file.endsWith('.d.ts')) {
    const js = ts.transpileModule(await fs.readFile(`app/${file}`, 'utf8'),
      {compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022}})
      .outputText.replace(/from '(\.\/[^']+)'/g, "from '$1.js'");
    await fs.writeFile(path.join(out, file.replace(/\.ts$/, '.js')), js);
  }
}
const load = (name) => import(pathToFileURL(path.join(out, `${name}.js`)));
const {createSceneTimeline, cameraFrame} = await load('sceneTimeline');
const {buildPlayback, playbackEndProgress} = await load('playback');
const {sampleLayouts} = await load('raceLayout');
const {parsePaceForecast, paceForRace} = await load('paceForecast');
const {makeTrack, availableKinds} = await load('trackGeometry');
const {makeRoute} = await load('raceRoutes');
const {buildCourseSet, tokyoChutes} = await load('sceneBuilders');
const {beyondRailOf} = await load('raceAvenue');
const {courseFor} = await load('courses');
const {RACE_FPS, progressAtTime, outputSeconds} = await load('raceClock');

/** Pixels per frame in a 1,920 px wide picture. A new leader in another lane is turned to at about 32. */
const LIMIT = 40;
const WIDTH = 1920, ASPECT = 16 / 9;
const report = process.argv.includes('--report');
const read = async (name) => JSON.parse(await fs.readFile(`public/data/${name}.json`, 'utf8'));
const {races} = await read('forecasts');
const pace = parsePaceForecast(await read('pace_forecasts')).data;
const trace = arg('--trace')?.split(',').map(Number);
const rows = [];
for (const race of races) {
  if (arg('--race') && race.id !== arg('--race')) continue;
  const track = makeTrack(race), route = makeRoute(race, track), {straight} = courseFor(race);
  const courses = buildCourseSet(race, track, availableKinds(race));
  const chutes = race.venueCode === '05' ? tokyoChutes(race) : [];
  const pockets = [...(route.chuteSurface && race.venueCode !== '05' ? [route.chuteSurface] : []), ...chutes.map((c) => c.surface)];
  const beyondRail = beyondRailOf(courses.tracks, pockets);
  const plan = buildPlayback(race, 'forecast', undefined, paceForRace(pace, race).pace);
  for (const mode of report ? ['broadcast', 'pack'] : ['broadcast']) for (const speed of [1, 2]) {
    const timeline = createSceneTimeline(race, route, straight, new T.Box3(), null, beyondRail);
    const camera = new T.PerspectiveCamera(40, ASPECT, 0.3, 6000);
    const options = {plan, speed, aspect: ASPECT, mode, reduced: false};
    const last = Math.floor(outputSeconds(race.distance * playbackEndProgress(race, plan), speed) * RACE_FPS);
    let before, slideBefore, lost = 0, worst = {slide: 0}, jolt = {value: 0}, shot = '';
    for (let tick = 0; tick <= last; tick++) {
      const pose = timeline.advanceTo(tick, options);
      const progress = progressAtTime(tick / RACE_FPS, race.distance, speed), travel = progress * race.distance;
      const placements = sampleLayouts(plan.layouts, travel, plan.knots);
      const points = placements.map(({gap, lane}) => route.sample(Math.max(0, travel - gap), lane).point);
      const view = cameraFrame(route, race.distance, straight, travel, placements, points);
      camera.position.copy(pose.position); camera.lookAt(pose.target); camera.updateMatrixWorld();
      // The same horse in this frame and the last: a new leader is not a movement of the picture.
      const seen = points.map((p) => p.clone().setY(p.y + 1.5).project(camera));
      const lead = points.indexOf(view.horses[0]);
      shot = view.shot;
      const slide = before ? (seen[lead].x - before[lead].x) / 2 * WIDTH : 0;
      if (Math.abs(seen[lead].x) > 1 || Math.abs(seen[lead].y) > 1 || seen[lead].z > 1) lost++;
      if (Math.abs(slide) > Math.abs(worst.slide)) worst = {slide, progress, shot};
      const change = slideBefore === undefined ? 0 : Math.abs(slide - slideBefore);
      if (change > jolt.value) jolt = {value: change, progress, shot};
      if (trace && progress >= trace[0] && progress <= trace[1] && mode === 'broadcast' && tick % (speed === 2 ? 2 : 4) === 0)
        console.log(speed, progress.toFixed(4), shot, 'x', seen[lead].x.toFixed(2), 'y', seen[lead].y.toFixed(2), 'slide', slide.toFixed(1),
          'dist', pose.position.distanceTo(points[lead]).toFixed(1), 'camY', pose.position.y.toFixed(1));
      before = seen; slideBefore = tick ? slide : undefined;
    }
    rows.push({race: race.id, venue: race.venueCode, distance: race.distance, mode, speed, slide: +worst.slide.toFixed(1),
      at: worst.progress?.toFixed(3), shot: worst.shot, jolt: +jolt.value.toFixed(1), joltAt: jolt.progress?.toFixed(3), lost});
    timeline.dispose();
  }
}
assert.ok(rows.length, 'no race to check');
if (report) console.table(rows);
for (const row of rows) if (row.mode === 'broadcast')
  assert.ok(Math.abs(row.slide) <= LIMIT, `${row.race} at ${row.speed}x: the leader slides ${row.slide} px in one frame at progress ${row.at} (${row.shot})`);
const worstRow = rows.filter((r) => r.mode === 'broadcast').sort((a, b) => Math.abs(b.slide) - Math.abs(a.slide))[0];
console.log(`Camera motion checks passed: ${rows.length} playbacks, fastest slide ${Math.abs(worstRow.slide)} px a frame (${worstRow.race}, limit ${LIMIT}).`);

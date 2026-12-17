// Capture the saved pre-race forecast. No replay or finishing data are used.
import ts from 'typescript';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import * as T from 'three';

const [root,recipe] = process.argv.slice(2);
const read = async p => JSON.parse(await fs.readFile(p,'utf8'));
const write = (p,value) => fs.writeFile(path.join(root,p+'.json'),JSON.stringify(value));
for (const sub of ['inputs','work']) await fs.mkdir(path.join(root,sub),{recursive:true});
const lib=path.resolve('outputs/cc38-lib');
await fs.mkdir(lib,{recursive:true});
for (const name of ['courseData','alignmentData','alignment','courses','trackGeometry','raceRoutes',
  'closingKick','horseGait','raceClock','raceLayout','playback','paceForecast','raceLighting']) {
  const src=await fs.readFile('app/'+name+'.ts','utf8');
  const js=ts.transpileModule(src,{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}})
    .outputText.replace(/from '(\.\/[^']+)'/g,"from '$1.js'");
  await fs.writeFile(path.join(lib,name+'.js'),js);
}
const load = name=>import(pathToFileURL(path.join(lib,name+'.js')));
const {makeTrack}=await load('trackGeometry'), {makeRoute}=await load('raceRoutes');
const {buildPlayback,playbackEndProgress}=await load('playback');
const {paceForRace,parsePaceForecast}=await load('paceForecast');
const {sampleLayouts}=await load('raceLayout'), {stridePhase}=await load('horseGait');
const {kickAt}=await load('closingKick'), {RACE_METRES_PER_SECOND:v,RACE_FPS:fps}=await load('raceClock');
const {solarElevation,raceSunOffset}=await load('raceLighting');
const id='2026120607040211', race=(await read('public/data/forecasts.json')).races.find(r=>r.id===id);
const info=(await read(recipe)).binding.race;
assert.equal(info.race_id,id);
assert.equal(race.distance,1800);
assert.deepEqual(race.horses.map(h=>[h.number,h.gate]),info.cards);
assert.equal(info.weather_code,'cloudy');
assert.equal(info.going,'重');
const registrations=await read('app/raceSilks.json');
race.horses=race.horses.map(h=>h.ownerCode||h.silkLabel?h:{...h,...registrations[[id,h.number,h.name].join('/')]});
assert.ok(race.horses.every(h=>h.ownerCode&&h.silkLabel));
const data=parsePaceForecast(await read('public/data/pace_forecasts.json'));
assert.ok(data.ok);
const forecast=paceForRace(data.data,race);
assert.ok(forecast.pace);
const plan=buildPlayback(race,'forecast',undefined,forecast.pace);
assert.equal(plan.source,'pace');
const track=makeTrack(race,'dirt'),route=makeRoute(race,track);
const conditions={weather:info.weather_code,going:3,courseDay:info.meeting.courseDay,postTime:info.post_time};
const web_xyz=raceSunOffset(race.date,race.venueCode,info.post_time).normalize().toArray();
const sun={web_xyz,blender_xyz:[web_xyz[0],-web_xyz[2],web_xyz[1]],elevation_deg:solarElevation(race.date,race.venueCode,info.post_time)};
await write('inputs/settings',{conditions,source_conditions:{source:'AS30 / app/raceLighting.ts',sun}});
console.log('sun',sun);
const points=Array.from({length:(race.distance+80)*4+1},(_,i)=>[...route.sample(i/4,0).point.toArray(),...route.sample(i/4,1).point.toArray()]);
await write('work/route',points);
const frames=[];
let goal=null,finishers=0;
for (let j=0;goal===null||j<=goal+4*fps;j++) {
  assert.ok(j<7000);
  const seconds=j/fps,travel=seconds*v;
  const field=sampleLayouts(plan.layouts,travel,plan.knots).map(({gap,lane},i)=>{
    const at=Math.max(0,travel-gap);
    const {point,tangent}=route.sample(at,lane);
    const a=route.sample(at+2,lane).point,b=route.sample(Math.max(at-2,0),lane).point;
    const tilt=Math.atan2(a.y-b.y,Math.hypot(a.x-b.x,a.z-b.z));
    const q=new T.Quaternion().setFromEuler(new T.Euler(0,-Math.atan2(tangent.z,tangent.x),tilt));
    const kick=kickAt(at,plan.kicks[i]);
    return {n:race.horses[i].number,at,gap,lane,p:point.toArray(),q:q.toArray(),phase:stridePhase(at,false,kick),k:kick.level};
  });
  finishers=field.filter(h=>h.at>=race.distance).length;
  if(finishers>0&&goal===null)goal=j;
  frames.push({seconds,travel,field});
}
const end=frames.length-1;
await write('work/complete-plan',{race,variant:'モデル予想',plan,conditions,finish:sampleLayouts(plan.layouts,race.distance,plan.knots),
 start:0,goal,end,fps,speed:1,cameraMode:'pack',width:1920,height:1080,normalEnd:playbackEndProgress(race,plan)});
await write('work/web',frames);
console.log('Chukyo',goal,end,finishers,frames[0].field[0],frames[end].field[0]);

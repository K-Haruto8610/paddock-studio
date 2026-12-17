// node --test scripts/video_polish/racefilm/test_source.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {resolveRace, resolvePace, bindHorses} from './source.mjs';

const race = {name: 'マイルチャンピオンシップ', id: '2026112208050611', date: '20261122'};
const master = [{id: 'mile-championship', name: race.name, aliases: ['マイルCS']}];
const races = [race, {...race, id: '2025112308050611', date: '20251123'}];

test('Resolve a unique alias, year and exact ID. Never guess the year or race.', () => {
  assert.equal(resolveRace('２０２６年 マイルＣＳ', races, master), race);
  assert.equal(resolveRace('マイルcs', [race], master), race);
  assert.equal(resolveRace(race.id, races, master), race);
  assert.throws(() => resolveRace('マイルCS', races, master), /複数/);
  assert.throws(() => resolveRace('マイル', races, master), /ありません/);
});

test('Never turn a missing shape into the normal forecast', async () => {
  const api = {variantsFor: () => null};
  const file = {data: {races: {[race.id]: {}}}};
  await assert.rejects(resolvePace(api, race, '展開A', file, true), /保存されていません/);
});

test('Keep scratch gaps. Resolve silks by number and horse identity.', () => {
  const entered = n => ({number: n, gate: n, name: 'テスト' + n, coatCode: '01', blinker: false});
  const horses = [entered(1), entered(3)];
  const silks = Object.fromEntries(horses.map(h => [[race.id,h.number,h.name].join('/'),
    {ownerCode: '1', silkLabel: '赤'}]));
  const info = {race_id: race.id, race: race.name, cards: [[1,1],[3,3]]};
  const card = {race, horses: [...horses, {...entered(2), status: 'scratched'}]};
  assert.deepEqual(bindHorses({...race, horses}, info, card, silks).map(h => h.number), [1,3]);
  assert.throws(() => bindHorses({...race, horses}, info, card, {}), /未登録/);
  assert.throws(() => bindHorses({...race, horses: [entered(1),entered(2)]}, info, card, silks), /不一致/);
});

import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import ts from 'typescript';

const registry = await fs.readFile('app/silkRegistrations.json', 'utf8');
const source = (await fs.readFile('app/silks.ts', 'utf8'))
  .replace("import registrations from './silkRegistrations.json';", () => 'const registrations = ' + registry + ';');
const js = ts.transpileModule(source, {compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext}}).outputText;
const {OWNER_SILKS, silksFor, parseSilks} = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
const clubs = '226800 415800 808800 486800 506800 180800 546800 170800 854800 356803 547800 148800 542800'.split(' ');
for (const code of clubs) assert.ok(OWNER_SILKS[code], code);
assert.equal(silksFor('シックスペンス', '226800').pattern.kind, '十字襷');
assert.equal(silksFor('シックスペンス', '999999'), undefined);
assert.equal(silksFor('シックスペンス').owner, 'キャロットファーム');
assert.equal(silksFor('メイショウテスト'), undefined);
assert.equal(silksFor('', '911008', '青、桃襷、桃袖青一本輪').sleevePattern.kind, '一本輪');
assert.equal(silksFor('', '911008', '青、桃襷、桃袖').sleevePattern.kind, '無地');
assert.equal(silksFor('', '003060').sleevePattern.kind, '一本輪');
assert.equal(silksFor('', '242800').sleevePattern.kind, '無地');
assert.equal(silksFor('', '226800', '未確認'), undefined);

for (const [code, record] of Object.entries(JSON.parse(registry))) {
  assert.ok(OWNER_SILKS[code], record.owner);
  assert.ok(parseSilks(record.label), record.label);
}
assert.equal(silksFor('', '897009').owner, '西山 茂行');
assert.equal(silksFor('', '897009', '赤，袖白格子').sleevePattern.kind, '格子');
assert.equal(silksFor('', undefined, '水色、赤蛇目散').pattern.kind, '蛇目散');
assert.equal(parseSilks('黄、黒袖、赤菱山形').sleeves, '黒');
assert.equal(parseSilks('白、黄井桁絣').sleevePattern.kind, '胴と同柄');
assert.equal(parseSilks('黒、青袖、緑袖'), undefined);
assert.equal(parseSilks('赤、白未知'), undefined);
assert.equal(parseSilks('白，白・赤袖').splitSleeve, '赤');
assert.equal(parseSilks('青，金色玉襷').pattern.kind, '玉襷');
assert.equal(OWNER_SILKS['147803'].cuff, '黒');

const {races} = JSON.parse(await fs.readFile('public/data/forecasts.json', 'utf8'));
const fallback = JSON.parse(await fs.readFile('app/raceSilks.json', 'utf8'));
const horses = races.flatMap(race => race.horses.map(h => h.ownerCode || h.silkLabel ? h :
  {...h, ...fallback[[race.id, h.number, h.name].join('/')]}));
const targets = horses.filter(h => OWNER_SILKS[h.ownerCode]);
assert.ok(targets.length, 'Expected DB owner registrations in published races');
// Every published starter wears its own colours; an unknown pattern is an error here, not a blank cloth in the scene.
for (const h of horses) {
  const s = silksFor(h.name, h.ownerCode, h.silkLabel);
  assert.ok(s, h.name + ' ' + h.silkLabel);
  if (h.silkLabel) assert.equal(s.label, h.silkLabel);
}
const total = horses.filter(h => silksFor(h.name, h.ownerCode, h.silkLabel)).length;
console.log('PASS:', Object.keys(OWNER_SILKS).length, 'registrations,', targets.length, 'matched starts,', total, 'renderable starts');

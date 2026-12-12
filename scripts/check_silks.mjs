import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import ts from 'typescript';

const source = await fs.readFile('app/silks.ts', 'utf8');
const js = ts.transpileModule(source, {compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext}}).outputText;
const {OWNER_SILKS, silksFor} = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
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

const {races} = JSON.parse(await fs.readFile('public/data/forecasts.json', 'utf8'));
const horses = races.flatMap(race => race.horses);
const targets = horses.filter(h => OWNER_SILKS[h.ownerCode]);
assert.ok(targets.length, 'Expected DB owner registrations in published races');
for (const h of targets) {
  const s = silksFor(h.name, h.ownerCode, h.silkLabel);
  assert.ok(s, h.name + ' ' + h.silkLabel);
  if (h.silkLabel) assert.equal(s.label, h.silkLabel);
}
const total = horses.filter(h => silksFor(h.name, h.ownerCode, h.silkLabel)).length;
console.log('PASS:', Object.keys(OWNER_SILKS).length, 'registrations,', targets.length, 'matched starts,', total, 'including legacy silks');

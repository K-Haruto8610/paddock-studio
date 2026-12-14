import {parsePaceForecast, PACE_SCHEMA} from './paceForecast';
import raw from './jfRegimes.json';
import roster from './whatIfRaces.json';
import type {Race} from './types';

const words = {fast:'ハイ', medium:'ミドル', slow:'スロー'};
const isPace = (pace: string): pace is keyof typeof words => Object.hasOwn(words, pace);
const percent = (p: number) => (100 * p).toFixed(1) + '%';
if (raw.top.length !== 3) throw Error('展開別の予想は3件のはずです');
export const variants = raw.top.map((item, i) => {
  if (!isPace(item.pace)) throw Error(`展開の区分が不明です：${item.pace}`);
  const name = '展開' + 'ABC'[i] + '_' + item.horse + '番先頭_' + words[item.pace];
  const parsed = parsePaceForecast({
    schema: PACE_SCHEMA, generatedAt: '2026-12-12', model: {name},
    races: {[raw.race]: item.data},
  });
  if (!parsed.ok) throw Error(parsed.error);
  return {...item, name, label: words[item.pace], share: percent(item.probability), file: parsed.data};
});
export const remainder = percent(raw.other);
export const thresholds = raw.cuts;
export function supportsVariants(race?: Race) {
  const names = (roster as Record<string, Record<string,string>>)[raw.race];
  return !!race && race.id === raw.race && !!names && race.horses.length === Object.keys(names).length &&
    race.horses.every(h => names[h.number] === h.name);
}

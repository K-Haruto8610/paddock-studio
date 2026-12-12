import {parsePaceForecast, PACE_SCHEMA} from './paceForecast';
import raw from './jfRegimes.json';
import roster from './whatIfRaces.json';
import type {Race} from './types';

const words: Record<string,string> = {fast:'ハイ', medium:'ミドル', slow:'スロー'};
const percent = (p: number) => (100 * p).toFixed(1) + '%';
export const variants = raw.top.map((item, i) => {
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

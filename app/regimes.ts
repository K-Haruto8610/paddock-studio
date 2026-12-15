import {parsePaceForecast, paceForRace, regimesSchema, PACE_SCHEMA, type PaceForecast, type Regimes} from './paceForecast';
import legacy from './jfRegimes.json';
import roster from './whatIfRaces.json';
import type {Race} from './types';

const words = {fast: 'ハイ', medium: 'ミドル', slow: 'スロー'} as const;
const percent = (p: number) => (100 * p).toFixed(1) + '%';

export type Variant = {
  name: string;
  horse: number;
  label: string;
  share: string;
  samples: number;
  file: PaceForecast;
};
export type VariantSet = {
  variants: Variant[];
  remainder: string;
  thresholds: readonly [number, number];
  /** Which past races the clock bands come from, as the forecast file states it. */
  basis: Regimes['cutsFrom']['basis'];
  samples: number;
};

/** 阪神JF 試験版（2026-12-12）: published before the shapes were part of the forecast file. Only with its own field. */
function legacyJf(race: Race): Regimes | null {
  const names = (roster as Record<string, Record<string, string>>)[legacy.race];
  if (race.id !== legacy.race || !names || race.horses.length !== Object.keys(names).length ||
      !race.horses.every((h) => names[h.number] === h.name)) return null;
  const parsed = regimesSchema.safeParse({
    top: legacy.top.map(({horse, pace, probability, samples, sample, data}) => ({horse, pace, probability, samples, sample, race: data})),
    other: legacy.other, cuts: legacy.cuts, cutsFrom: {basis: 'venue', races: 269}, samples: 1000,
  });
  if (!parsed.success) throw Error(`阪神JFの展開別予想を読めません：${parsed.error.issues[0].message}`);
  return parsed.data;
}

/**
 * The shapes of the race on screen: from the forecast file in use (its race entry's regimes), or the Hanshin JF trial when the
 * bundled forecast is in use. Nothing when the file has none or a shape does not fit the field shown.
 */
export function variantsFor(file: PaceForecast | null | undefined, race: Race | undefined, bundled: boolean): VariantSet | null {
  if (!race) return null;
  let regimes = file?.races[race.id]?.regimes;
  let generatedAt = file?.generatedAt ?? '';
  if (!regimes && bundled) {
    regimes = legacyJf(race) ?? undefined;
    generatedAt = '2026-12-12';
  }
  if (!regimes) return null;
  const variants: Variant[] = [];
  for (const [i, item] of regimes.top.entries()) {
    const name = '展開' + 'ABC'[i] + '_' + item.horse + '番先頭_' + words[item.pace];
    const parsed = parsePaceForecast({schema: PACE_SCHEMA, generatedAt, model: {name}, races: {[race.id]: item.race}});
    if (!parsed.ok) throw Error(parsed.error);
    if (!paceForRace(parsed.data, race).pace) return null;
    variants.push({name, horse: item.horse, label: words[item.pace], share: percent(item.probability), samples: item.samples, file: parsed.data});
  }
  return {variants, remainder: percent(regimes.other), thresholds: regimes.cuts, basis: regimes.cutsFrom.basis, samples: regimes.samples};
}

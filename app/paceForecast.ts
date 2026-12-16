// Import format for race-flow (展開予想) models: `paddock.pace-forecast/v1`.
// Any model that writes this shape can be loaded, either bundled at /data/pace_forecasts.json
// or picked from disk in the UI. See docs/pace-model.md.
import {z} from 'zod';
import type {Race} from './types';

export const PACE_SCHEMA = 'paddock.pace-forecast/v1';

const position = z.object({
  corner: z.number().int().min(1).max(4),
  rank: z.number().positive(),
  gap: z.number().min(0).max(60), // lengths behind the leader (前後)
  lane: z.number().min(0).max(12), // lateral slot counted from the inside, 0 = rail side (左右)
  // Optional race-interaction output (ポジション争い):
  wantRank: z.number().positive().optional(), // where the horse wanted to be before contention
  held: z.boolean().optional(), // its spot was taken, so it tucked in behind (控えた)
  boxed: z.boolean().optional(), // horse outside and a wall under one length ahead (包まれ)
  // Optional (revision 1.1): 50% forecast range of the position, whole positions [best, worst], containing rank.
  rankRange: z.tuple([z.number().positive(), z.number().positive()]).optional(),
});
const horse = z.object({
  positions: z.array(position).min(1),
  last3: z.number().min(28).max(50), // closing 3F in seconds (上がり), traffic included
  last3Free: z.number().min(28).max(50).optional(), // closing 3F with a clear run
  kickDelay: z.number().min(0).max(5).optional(), // seconds lost waiting for room (仕掛け遅れ)
  paceCost: z.number().min(0).max(5).optional(), // seconds lost to energy spent early (脚の消耗: pace exposure, 二の足/かかり)
  // Optional (revision 1.1): 50% forecast range of the closing 3F in seconds [fast, slow], containing last3.
  last3Range: z.tuple([z.number().min(28).max(50), z.number().min(28).max(50)]).optional(),
  finish: z.object({rank: z.number().positive(), gap: z.number().min(0).max(80)}).optional(),
});
const baseRace = z.object({
  corners: z.array(z.number().int().min(1).max(4)).min(1),
  horses: z.record(z.string().regex(/^\d{1,2}$/), horse),
  // Optional race pace (前半のペース): early 3F vs the course's usual (s, negative = faster),
  // H/M/S among comparable races (bands: H at or under the first, S at or over the second), what those races are
  // (basis: past GⅠ races or all races; without it the screen names no basis), and the horses that usually want the lead.
  pace: z
    .object({
      early: z.number().min(-10).max(10),
      label: z.enum(['H', 'M', 'S']),
      bands: z.array(z.number()).length(2).optional(),
      basis: z.enum(['gi', 'all']).optional(),
      frontRunners: z.array(z.number().int()).optional(),
    })
    .superRefine(({early, label, bands, basis}, ctx) => {
      if (!bands) {
        if (basis) ctx.addIssue({code: 'custom', message: 'basis（比較の基準）には bands（境界）が必要です'});
        return;
      }
      const [fast, slow] = bands;
      const e = 0.0101; // all three are published rounded to 0.01 s
      const fits = {H: early <= fast + e, S: early >= slow - e, M: early >= fast - e && early <= slow + e}[label];
      if (fast >= slow || !fits) ctx.addIssue({code: 'custom', message: `ペース区分 ${label} が early ${early} と境界 ${bands.join('〜')} に合いません`});
    })
    .optional(),
});
// Optional: forecasts by shape (展開別予想, scripts/v4/regime_card.py). Each shape is "this horse leads at the first corner, with the
// early clock in this band", with its estimated probability and the representative run of its own samples (a full race entry).
// The clock bands come from past races of the same surface and distance (cutsFrom.basis: this venue only, or all venues).
export const regimesSchema = z.object({
  top: z
    .array(
      z.object({
        horse: z.number().int().positive(),
        pace: z.enum(['fast', 'medium', 'slow']),
        probability: z.number().min(0).max(1),
        samples: z.number().int().positive(),
        sample: z.number().int().min(0),
        race: baseRace,
      }),
    )
    .length(3),
  other: z.number().min(0).max(1),
  cuts: z.tuple([z.number(), z.number()]),
  cutsFrom: z.object({basis: z.enum(['venue', 'allVenues']), races: z.number().int().positive()}).passthrough(),
  samples: z.number().int().positive(),
});
export type Regimes = z.infer<typeof regimesSchema>;
const race = baseRace.extend({regimes: regimesSchema.optional()});
export const paceForecastSchema = z.object({
  schema: z.literal(PACE_SCHEMA),
  revision: z.string().optional(), // revision of the v1 format ('1.1' adds rankRange / last3Range); absent = 1.0
  generatedAt: z.string(),
  model: z
    .object({
      name: z.string(),
      version: z.string().optional(),
      trainingEnd: z.string().optional(),
      validation: z.string().optional(),
      metrics: z
        .record(
          z.string(),
          z.object({
            mae: z.number(),
            baselineMae: z.number(),
            validationRows: z.number(),
            independentMae: z.number().optional(), // same model without the race-interaction layer
          }),
        )
        .optional(),
      notes: z.array(z.string()).optional(),
      // Optional: how well the formation reproduces mid-race moves (first to last corner).
      moves: z
        .object({
          model: z.object({corr: z.number(), upHit: z.number(), downHit: z.number(), falseBig: z.number().optional()}),
          withoutMoves: z
            .object({corr: z.number(), upHit: z.number(), downHit: z.number(), falseBig: z.number().optional()})
            .optional(),
          pastMeanCorr: z.number().optional(),
          rankError: z.number().optional(),
          rankErrorWithoutMoves: z.number().optional(),
        })
        .passthrough()
        .optional(),
      // Optional (revision 1.1): validation coverage of the forecast ranges per target (r1..r4, last3).
      intervals: z
        .object({
          alpha: z.array(z.number()).length(2),
          band: z.array(z.number()).length(2).optional(),
          targets: z.record(
            z.string(),
            z.object({coverage: z.number(), meanWidth: z.number(), shown: z.boolean()}).passthrough(),
          ),
        })
        .passthrough()
        .optional(),
      // Optional: validation of the race-pace model.
      pace: z
        .object({corr: z.number(), labelHit: z.number(), mae: z.number().optional(), constantMae: z.number().optional(),
                 labelShare: z.record(z.string(), z.number()).optional()})
        .passthrough()
        .optional(),
    })
    .passthrough(),
  races: z.record(z.string(), race),
});
export type PaceForecast = z.infer<typeof paceForecastSchema>;
export type PaceHorse = z.infer<typeof horse>;
/** One race resolved against the published field, horses in race.horses order. */
export type RacePace = {
  model: string;
  corners: number[];
  horses: PaceHorse[];
  racePace?: z.infer<typeof race>['pace'];
};

export function parsePaceForecast(
  json: unknown,
): {ok: true; data: PaceForecast} | {ok: false; error: string} {
  const r = paceForecastSchema.safeParse(json);
  if (r.success) return {ok: true, data: r.data};
  const first = r.error.issues[0];
  return {ok: false, error: `${first.path.join('.') || '(root)'}: ${first.message}`};
}

/** Match a forecast to the race's field; null with a reason when it cannot be used as-is. */
export function paceForRace(
  file: PaceForecast | null | undefined,
  race: Race,
): {pace: RacePace | null; reason?: string} {
  const entry = file?.races[race.id];
  if (!file || !entry) return {pace: null};
  const corners = [...new Set(entry.corners)].sort((a, b) => a - b);
  const horses: PaceHorse[] = [];
  for (const h of race.horses) {
    const p = entry.horses[String(h.number)];
    if (!p) return {pace: null, reason: `${h.number}番の予想がありません`};
    const have = p.positions.map((v) => v.corner).sort((a, b) => a - b);
    if (have.join() !== corners.join())
      return {pace: null, reason: `${h.number}番の角（${have.join(',')}）が一致しません`};
    horses.push({...p, positions: [...p.positions].sort((a, b) => a.corner - b.corner)});
  }
  const extra = Object.keys(entry.horses).filter(
    (n) => !race.horses.some((h) => String(h.number) === n),
  );
  if (extra.length) return {pace: null, reason: `出走していない馬番 ${extra.join(',')} が含まれます`};
  return {pace: {model: file.model.name, corners, horses, racePace: entry.pace}};
}

/** What the H/M/S label compares with, as the file states it; nothing when it does not say. */
export const PACE_BASIS = {gi: '（GⅠ比）', all: '（全レース比）'} as const;
export const PACE_LABELS = {H: 'ハイペース', M: '平均ペース', S: 'スローペース'} as const;
/** "3〜8番手" / "5番手" for a forecast position range. */
export const rankRangeLabel = ([lo, hi]: readonly [number, number]) =>
  lo === hi ? `${lo}番手` : `${lo}〜${hi}番手`;
/** "33.8〜35.1秒" for a closing-3F range. */
export const last3RangeLabel = ([lo, hi]: readonly [number, number]) =>
  lo === hi ? `${lo.toFixed(1)}秒` : `${lo.toFixed(1)}〜${hi.toFixed(1)}秒`;
export const laneLabel = (lane: number) => (lane < 0.5 ? '内' : lane < 1.5 ? '中' : '外');

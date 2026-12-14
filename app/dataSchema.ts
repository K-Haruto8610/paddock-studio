// The bundled JSON files are checked when they are read, with the same schemas CI uses (scripts/check_published.mjs),
// so a missing field is an error message instead of an undefined value somewhere in the scene.
import {z} from 'zod';
import type {Dataset, Replays} from './types';
import type {RaceConditionsFile} from './raceWeather';

const raceId = z.string().regex(/^\d{16}$/);
const day = z.string().regex(/^\d{8}$/);
const gate = z.number().int().min(1).max(8);
const number = z.number().int().min(1).max(18);

const horse = z.object({
  number, gate,
  name: z.string().min(1),
  coat: z.string().min(1), // '不明' for a horse without a JRA start, never empty
  coatCode: z.string(),
  ownerCode: z.string().optional(),
  silkLabel: z.string().optional(),
  blinker: z.boolean().nullable(),
  jockey: z.string().min(1),
  age: z.number().int().min(2),
  weight: z.number().min(45).max(70),
  positions: z.array(z.number().min(0).max(1)).length(4),
  last3: z.number().min(28).max(50),
  history: z.array(z.object({
    date: day, name: z.string(), distance: z.number(), field: z.number(),
    corners: z.array(z.number().nullable()).length(4), last3: z.number().nullable(),
  })),
});
const race = z.object({
  id: raceId, date: day, name: z.string().min(1),
  venue: z.string().min(1), venueCode: z.enum(['05', '06', '07', '08', '09']),
  distance: z.number().int().positive(),
  surface: z.enum(['芝', 'ダート']),
  trackCode: z.number().int(),
  course: z.string(),
  horses: z.array(horse).min(3),
  historical: z.boolean(),
  entries: z.object({
    source: z.string().min(1), fetchedAt: z.string().min(1), status: z.literal('declared'),
    scratched: z.array(z.object({number: z.number().nullable(), name: z.string(), reason: z.string().nullable()})),
    changes: z.array(z.object({at: z.string(), kind: z.string()}).passthrough()),
  }).optional(),
});
const dataset = z.object({
  generatedAt: z.string().min(1),
  races: z.array(race).min(1),
  model: z.object({
    rows: z.number(), races: z.number(), excludedRows: z.number(), trainingEnd: z.string(), validation: z.string(),
    inferenceTrainingEnd: z.string(), notes: z.array(z.string()),
    metrics: z.record(z.string(), z.object({mae: z.number(), baselineMae: z.number(), validationRows: z.number()})),
  }).passthrough(),
});
const place = z.number().int().min(1).max(18).nullable();
const replays = z.object({
  generatedAt: z.string(), note: z.string(),
  races: z.record(raceId, z.object({
    horses: z.record(z.string().regex(/^\d{1,2}$/), z.object({
      corners: z.array(place).length(4), finish: place, officialFinish: place, last3: z.number().nullable(), abnormality: z.string(),
    })),
    corners: z.array(z.number().int().min(1).max(4)).min(1), partialCorners: z.array(z.number()),
    completeFinish: z.boolean(), source: z.string().min(1), raceDate: day,
  })),
});
const conditions = z.object({
  races: z.record(raceId, z.object({
    weather: z.number().int().min(1).max(6).optional(), // absent = not recorded yet
    going: z.number().int().min(1).max(4).optional(),
    meeting: z.object({kai: z.number().int(), day: z.number().int(), course: z.string().optional(),
      courseDay: z.number().int().optional(), estimated: z.boolean().optional()}),
    postTime: z.string().regex(/^\d{2}:\d{2}$/),
    postTimeEstimated: z.boolean().optional(),
  })),
});

/** The value itself (nothing is dropped) once it matches; an Error naming the first bad field otherwise. */
function checked<T>(schema: z.ZodTypeAny, file: string) {
  return (value: unknown): T => {
    const r = schema.safeParse(value);
    if (r.success) return value as T;
    const first = r.error.issues[0];
    throw Error(`${file} の形式が違います（${first.path.join('.') || '全体'}：${first.message}）`);
  };
}
export const checkDataset = checked<Dataset>(dataset, 'forecasts.json');
export const checkReplays = checked<Replays>(replays, 'replays.json');
export const checkConditions = checked<RaceConditionsFile>(conditions, 'race_conditions.json');

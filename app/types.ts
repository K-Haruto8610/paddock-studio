export type Horse = {
  number: number;
  gate: number;
  name: string;
  coat: string;
  coatCode: string;
  ownerCode?: string;
  silkLabel?: string;
  blinker: boolean | null;
  jockey: string;
  age: number;
  weight: number;
  positions: number[];
  last3: number;
  history: {
    date: string;
    name: string;
    distance: number;
    field: number;
    corners: (number | null)[];
    last3: number | null;
  }[];
};
export type Race = {
  id: string;
  date: string;
  name: string;
  venue: string;
  venueCode: string;
  distance: number;
  surface: string;
  trackCode: number;
  course: string;
  horses: Horse[];
  historical: boolean;
  // Upcoming races only: where the declared field came from and race-day changes.
  entries?: RaceEntries;
};
export type RaceEntries = {
  source: string;
  fetchedAt: string;
  status: string;
  scratched: {number: number | null; name: string; reason: string | null}[];
  changes: {
    at: string;
    kind: string;
    number?: number | null;
    name?: string;
    label?: string;
    before?: unknown;
    after?: unknown;
    reason?: string | null;
  }[];
};
export type Dataset = {
  generatedAt: string;
  races: Race[];
  model: {
    rows: number;
    races: number;
    excludedRows: number;
    trainingEnd: string;
    validation: string;
    inferenceTrainingEnd: string;
    notes: string[];
    metrics: Record<string, {mae: number; baselineMae: number; validationRows: number}>;
  };
};
export type ReplayHorse = {
  corners: (number | null)[];
  finish: number | null;
  officialFinish: number | null;
  last3: number | null;
  abnormality: string;
};
export type ReplayRace = {
  horses: Record<string, ReplayHorse>;
  corners: number[];
  partialCorners: number[];
  completeFinish: boolean;
  source: string;
  raceDate: string;
};
export type Replays = {generatedAt: string; races: Record<string, ReplayRace>; note: string};
export type PlaybackMode = 'replay' | 'forecast';

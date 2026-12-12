export type CornerSamples = {corner: number; middle?: boolean; rank: number[]; gap: number[]; lane: number[]};
export type Samples = {nums: number[]; ranks: number[][]; corners: CornerSamples[]; finish: number[]};
export type Condition = {horse: number; metric: 'rank' | 'gap'; value: number; lane: number | null};

export function summarize(data: Samples, point: CornerSamples, condition: Condition) {
  const n = data.nums.length;
  const horse = data.nums.indexOf(condition.horse);
  if (horse < 0 || !Number.isFinite(condition.value)) throw Error('Invalid condition');
  const matches: number[] = [];
  const tolerance = condition.metric === 'rank' ? 1 : 1.5;
  for (let offset = 0; offset < data.finish.length; offset += n) {
    const i = offset + horse;
    if (Math.abs(point[condition.metric][i] - condition.value) <= tolerance &&
        (condition.lane === null || point.lane[i] === condition.lane)) matches.push(offset);
  }
  const count = matches.length;
  if (count < 50) return {count, result: null};
  // Every point has the same field size. Doubling midranks preserves the medoid.
  const score = new Float64Array(count);
  for (const ranks of data.ranks) {
    const mean = new Float64Array(n);
    for (const offset of matches)
      for (let i = 0; i < n; i++) mean[i] += ranks[offset + i] / count;
    matches.forEach((offset, k) => {
      for (let i = 0; i < n; i++) score[k] += (ranks[offset + i] - mean[i]) ** 2;
    });
  }
  const best = matches[score.indexOf(Math.min(...score))];
  const result = data.nums.map((number, i) => {
    const hist = Array<number>(n).fill(0);
    for (const offset of matches) hist[data.finish[offset + i] - 1]++;
    const quantile = (q: number) => {
      let sum = 0;
      return 1 + hist.findIndex(v => (sum += v) >= q * count);
    };
    return {number, hist, low: quantile(.25), high: quantile(.75),
      positions: data.corners.map(c => c.rank[best+i]), finish: data.finish[best+i]};
  });
  return {count, result};
}

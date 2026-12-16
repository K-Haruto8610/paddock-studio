/**
 * Which type (A, B, C = 0, 1, 2) of its shape each planted tree takes (docs/STYLE_GUIDE.md「形状の選択と再現性」).
 *
 * A line (an avenue row, or a block of the woods) is taken in course order; for each shape its trees are lifted out in
 * that order and given types so that, in the lifted sequence, no two neighbours match, no block of p ≥ 2 types repeats
 * straight after itself (ABAB, ABCABC, …), and min(3, n) types appear. A line whose last tree stands next to its first is
 * checked as a ring. The order the types are tried in comes from a hash of the fixed shape seed, the rule version, the
 * site, the line, the shape and the planting ID only: never the date, the drawing order, or the placement and season
 * random streams. A dead end backtracks; when no assignment exists the line is named in the error.
 */

/** Seed of the shape choice alone; changing it moves no tree and changes no season value. */
export const SHAPE_SEED = 281216;
/** Version of the selection rule; recorded with the layouts it made. */
export const SHAPE_RULE = 'tree-types-v1';
const TYPES = 3;

/** FNV-1a, 32 bits. */
function hash(text: string) {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  return h >>> 0;
}

/** Candidate order of the types for one tree: hashed, with `avoid` (if any) tried last. */
function order(key: string, seed: number, avoid?: number) {
  const ranked = Array.from({length: TYPES}, (_, t) => ({t, h: hash(`${seed}|${SHAPE_RULE}|${key}|${t}`)}))
    .sort((a, b) => a.h - b.h).map(c => c.t);
  return avoid === undefined ? ranked : [...ranked.filter(t => t !== avoid), avoid];
}

/** Whether the sequence ends (at index `i`) without a square: a block of length p followed by the same block. */
function squareFreeAt(s: number[], i: number) {
  for (let p = 1; 2 * p <= i + 1; p++) {
    let same = true;
    for (let k = 0; k < p && same; k++) same = s[i - k] === s[i - p - k];
    if (same) return false;
  }
  return true;
}

/** Every rule on a finished sequence, as a ring when `ring` (all start points, all periods with 2p ≤ n). */
export function typeSequenceProblems(s: number[], ring: boolean) {
  const n = s.length, problems: string[] = [];
  if (new Set(s).size < Math.min(TYPES, n)) problems.push(`only ${new Set(s).size} types in ${n}`);
  const at = (i: number) => s[((i % n) + n) % n];
  for (let start = 0; start < n; start++)
    for (let p = 1; 2 * p <= n; p++) {
      if (!ring && start + 2 * p > n) continue;
      let same = true;
      for (let k = 0; k < p && same; k++) same = at(start + k) === at(start + p + k);
      if (same) problems.push(`${p === 1 ? 'neighbours' : `period ${p}`} repeat at ${start}`);
    }
  return problems;
}

/** For a ring whose straight run is already square-free: whether no block repeats across the seam. */
function seamFree(s: number[]) {
  const n = s.length;
  for (let p = 1; 2 * p <= n; p++)
    for (let start = n - 2 * p + 1; start < n; start++) {
      let same = true;
      for (let k = 0; k < p && same; k++) same = s[(start + k) % n] === s[(start + p + k) % n];
      if (same) return false;
    }
  return true;
}

/** Search steps allowed in one round, and rounds (fresh candidate orders, `round` joining the hash key) before giving up. */
const STEPS = 2e5, ROUNDS = 40;

/**
 * Types for one lifted sequence (one shape on one line). `keys` are the trees' planting keys in course order; `avoid`
 * optionally names a type to try last for each tree (the nearest tree of the same shape in the row in front). Depth-first
 * in course order with backtracking: each tree takes its first candidate that keeps the run square-free; a ring must also
 * be square-free across its seam when complete, or the search backtracks from the end. A round that runs out of steps
 * starts again with the next round's candidate orders.
 */
export function chooseTypes(line: string, keys: string[], ring: boolean, seed: number, avoid: (number | undefined)[] = []) {
  const n = keys.length;
  if (n === 0) return [];
  for (let round = 0; round < ROUNDS; round++) {
    const orders = keys.map((key, i) => order(round ? `${line}|${key}|${round}` : `${line}|${key}`, seed, avoid[i]));
    const s: number[] = [], tried = new Array(n).fill(0);
    let i = 0;
    for (let steps = 0; steps < STEPS; steps++) {
      if (tried[i] >= TYPES) {
        tried[i] = 0;
        if (--i < 0) throw Error(`Tree types: no assignment exists for ${line} (${n} trees${ring ? ', ring' : ''})`);
        tried[i]++;
        continue;
      }
      s[i] = orders[i][tried[i]];
      let ok = squareFreeAt(s, i);
      if (ok && i === n - 1) ok = new Set(s).size >= Math.min(TYPES, n) && (!ring || seamFree(s));
      if (!ok) tried[i]++;
      else if (++i === n) return s.slice();
    }
  }
  throw Error(`Tree types: no assignment found in ${ROUNDS} rounds for ${line} (${n} trees${ring ? ', ring' : ''})`);
}

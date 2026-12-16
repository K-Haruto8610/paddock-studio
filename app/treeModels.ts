import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import * as T from 'three';
import {seeded} from './scenery';
import shapeData from './treeShapes.json';

/**
 * Trees as a felt-and-boa model (docs/STYLE_GUIDE.md「樹木と生け垣の検収基準」): a felt-wrapped cone trunk with a few
 * round-ended felt limbs, under two to four large boa masses, or, for the maple, two or three flat umbrella domes covered
 * in felt leaves of mixed size. Every species has at least three types (`treeShapes.json`, each type its own silhouette;
 * the masses and their centres are in metres, model space, y up from the ground). The limbs end inside the masses, so the
 * same skeleton stands bare in winter.
 */

export type TreeShape = 'zelkova' | 'ginkgo' | 'cherry' | 'maple' | 'camphor' | 'pine';

type V3 = [number, number, number];
/** One mass (a dome for the maple): centre, half widths, and how it is shaped beyond an ellipsoid. */
export type Mass = {
  c: V3; r: V3;
  /** Width at the top relative to the bottom (1 = ellipsoid, under 1 = cone or bell). */
  taper?: number;
  /** Soft waves round the lower edge: count and depth (fraction of the width). */
  scallop?: [number, number];
  /** A maple dome whose leaves hang down further (a short drooping branch). */
  droop?: boolean;
};
export type TreeType = {name: string; lean: number; forks?: number[]; masses: Mass[]};
type Shape = {height: number; width: number; radius: number; leader: boolean; form: 'boa' | 'dome'; types: TreeType[]};

export const SHAPES = shapeData as unknown as Record<TreeShape, Shape>;

/** Number of types (separate silhouettes) of every shape. */
export const TREE_TYPES = 3;
for (const [name, shape] of Object.entries(SHAPES))
  if (shape.types.length !== TREE_TYPES) throw Error(`${name}: ${shape.types.length} types, expected ${TREE_TYPES}`);

export type TreeModel = {wood: T.BufferGeometry; leaves: T.BufferGeometry; shape: Shape; type: TreeType};

/**
 * Tapering felt tubes with bark uv (u round the bark in 0.6 m repeats, v up it in 1.2 m repeats), closed at the far end
 * with a round cap. The trunk uses a dense ring so the silhouette reads as a smooth cone, not a prism. Each tube's centre
 * line is kept (`userData.trunks` for the trunks, `userData.branches` for the limbs) for the acceptance measurements.
 */
class Wood {
  trunks: T.Vector3[][] = [];
  branches: T.Vector3[][] = [];
  pos: number[] = []; nor: number[] = []; uv: number[] = []; idx: number[] = [];
  /** `radii` are the model radii before the felt wrap (r × 1.25 + 0.018). */
  tube(points: T.Vector3[], radii: number[], sides: number, cap = true) {
    radii = radii.map(r => r * 1.25 + 0.018);
    const base = this.pos.length / 3;
    let along = 0;
    let reference = new T.Vector3(1, 0, 0.3).normalize();
    const wraps = Math.max(1, Math.round((2 * Math.PI * radii[0]) / 0.6));
    let side = new T.Vector3(), other = new T.Vector3(), dir = new T.Vector3();
    const ring = (p: T.Vector3, radius: number, lift: number, out: number) => {
      for (let s = 0; s <= sides; s++) {
        const a = (s / sides) * Math.PI * 2;
        const n = side.clone().multiplyScalar(Math.cos(a)).addScaledVector(other, Math.sin(a));
        const normal = n.clone().multiplyScalar(out).addScaledVector(dir, lift).normalize();
        this.pos.push(p.x + n.x * radius, p.y + n.y * radius, p.z + n.z * radius);
        this.nor.push(normal.x, normal.y, normal.z);
        this.uv.push((s / sides) * wraps, along / 1.2);
      }
    };
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      dir = (i < points.length - 1 ? points[i + 1].clone().sub(p) : p.clone().sub(points[i - 1])).normalize();
      if (i > 0) along += p.distanceTo(points[i - 1]);
      side = reference.clone().addScaledVector(dir, -reference.dot(dir));
      if (side.lengthSq() < 1e-6) side = new T.Vector3(0, 0, 1).addScaledVector(dir, -dir.z);
      side.normalize();
      reference = side.clone();
      other = new T.Vector3().crossVectors(dir, side);
      ring(p, radii[i], 0, 1);
    }
    let rings = points.length;
    if (cap) {
      // A half-sphere cap of the end radius (round felt ends, proposal-3a), ending in a ring of zero radius.
      const end = points[points.length - 1], r = radii[radii.length - 1];
      const steps = 5;
      for (let k = 1; k <= steps; k++) {
        const a = (k / steps) * Math.PI / 2;
        along += r * (Math.PI / 2) / steps;
        ring(end.clone().addScaledVector(dir, r * Math.sin(a)), r * Math.cos(a), Math.sin(a), Math.cos(a));
      }
      rings += steps;
    }
    for (let i = 0; i < rings - 1; i++)
      for (let s = 0; s < sides; s++) {
        const a = base + i * (sides + 1) + s, b = a + sides + 1;
        this.idx.push(a, a + 1, b, a + 1, b + 1, b);
      }
  }
  geometry() {
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(this.pos, 3));
    g.setAttribute('normal', new T.Float32BufferAttribute(this.nor, 3));
    g.setAttribute('uv', new T.Float32BufferAttribute(this.uv, 2));
    g.setIndex(this.idx);
    g.userData = {trunks: this.trunks, branches: this.branches};
    return g;
  }
}

const hash3 = (x: number, y: number, z: number) =>
  ((Math.sin(x * 12.9898 + y * 78.233 + z * 37.719) * 43758.5453) % 1 + 1) % 1;

/** Horizontal scale of a mass at unit height `u` (−1 bottom, 1 top), its widest point scaled to 1. */
function profile(taper: number) {
  const raw = (u: number) => Math.sqrt(Math.max(0, 1 - u * u)) * (1 - (1 - taper) * (u + 1) / 2);
  let peak = 0;
  for (let i = 0; i <= 400; i++) peak = Math.max(peak, raw(-1 + i / 200));
  return {width: (u: number) => (1 - (1 - taper) * (u + 1) / 2) / peak, peak};
}

/** Domes are flatter underneath than on top (an umbrella), with no crease at the rim. */
const domeHeight = (u: number) => u * (0.8 + 0.2 * Math.tanh(3 * u));

const LAT = 32, LON = 48;

/**
 * The crown: boa masses (and for the maple, leaves). Each vertex carries `aCard` = (anchor height, bloom hash, patch hash)
 * and a grey shade in `color`. `masses` keeps the vertex range of each mass for the measurements.
 */
class Crown {
  // Positive for trees, negative for clipped shrubs whose length must stay fixed.
  constructor(readonly anchorY: number) {}
  pos: number[] = []; nor: number[] = []; card: number[] = []; col: number[] = []; idx: number[] = [];
  masses: {start: number; count: number; seed: number}[] = [];
  leafRange = {start: 0, count: 0, small: 0, large: 0};

  /** Point of a mass at unit sphere direction (s·cosφ, u, s·sinφ) with s = √(1−u²). */
  static point(m: Mass, dome: boolean, u: number, phi: number, seed: number) {
    const {width} = profile(m.taper ?? 1);
    const s = Math.sqrt(Math.max(0, 1 - u * u)) * width(u);
    let wave = 1;
    if (m.scallop) wave += m.scallop[1] * Math.cos(m.scallop[0] * phi + seed * 6.28) * ((1 - u) / 2) ** 2;
    // A soft, position-locked bulge, as stuffing fills cloth unevenly; smooth, so normals stay continuous.
    const bulge = 1 + 0.045 * Math.sin(4 * Math.cos(phi) * s + seed * 6) * Math.cos(4 * u + 2 * Math.sin(phi) * s);
    const y = dome ? domeHeight(u) : u;
    return new T.Vector3(m.c[0] + Math.cos(phi) * s * m.r[0] * wave * bulge, m.c[1] + y * m.r[1] * bulge,
      m.c[2] + Math.sin(phi) * s * m.r[2] * wave * bulge);
  }

  addMass(m: Mass, dome: boolean, random: () => number, shade = 1) {
    const seed = random();
    const g = new T.BufferGeometry();
    const pos: number[] = [];
    const push = (p: T.Vector3) => pos.push(p.x, p.y, p.z);
    push(Crown.point(m, dome, -1, 0, seed));
    for (let j = 1; j < LAT; j++) {
      const u = -Math.cos((j / LAT) * Math.PI);
      for (let i = 0; i < LON; i++) push(Crown.point(m, dome, u, (i / LON) * Math.PI * 2, seed));
    }
    push(Crown.point(m, dome, 1, 0, seed));
    const top = pos.length / 3 - 1, at = (j: number, i: number) => 1 + (j - 1) * LON + (i % LON);
    const idx: number[] = [];
    for (let i = 0; i < LON; i++) idx.push(0, at(1, i), at(1, i + 1));
    for (let j = 1; j < LAT - 1; j++)
      for (let i = 0; i < LON; i++) idx.push(at(j, i), at(j + 1, i), at(j, i + 1), at(j, i + 1), at(j + 1, i), at(j + 1, i + 1));
    for (let i = 0; i < LON; i++) idx.push(at(LAT - 1, i), top, at(LAT - 1, i + 1));
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    const normals = g.attributes.normal as T.BufferAttribute;
    if (normals.getY(top) < 0) throw Error('Crown mass is inside out');
    const base = this.pos.length / 3;
    this.masses.push({start: base, count: pos.length / 3, seed});
    for (let i = 0; i < pos.length / 3; i++) {
      const x = pos[i * 3], y = pos[i * 3 + 1], z = pos[i * 3 + 2];
      this.pos.push(x, y, z);
      const ny = normals.getY(i);
      this.nor.push(normals.getX(i), ny, normals.getZ(i));
      this.card.push(this.anchorY, hash3(x * 2.3, y * 1.9 + seed, z * 2.1), hash3(x * 1.1, y * 1.3, z * 1.5 + seed));
      // Darker toward the underside.
      const tone = shade * (0.55 + 0.45 * Math.max(0, Math.min(1, 0.5 + 0.5 * ny)));
      this.col.push(tone, tone, tone);
    }
    for (const k of idx) this.idx.push(base + k);
  }

  /**
   * One palmate felt leaf (seven lobes) of length `length`, gently cupped so its normals vary smoothly: base point, the
   * direction to the tip, and its face normal.
   */
  addLeaf(base: T.Vector3, tip: T.Vector3, face: T.Vector3, length: number, patch: number, tone: number) {
    const f = tip.clone().addScaledVector(face, -tip.dot(face)).normalize();
    const n = face.clone().normalize();
    const s = new T.Vector3().crossVectors(n, f);
    const lobes = [[0, 1], [0.7, 0.92], [-0.7, 0.92], [1.4, 0.75], [-1.4, 0.75], [2.15, 0.48], [-2.15, 0.48]]
      .sort((a, b) => a[0] - b[0]);
    const rim: [number, number][] = [];
    lobes.forEach(([a, r], k) => {
      rim.push([a, r]);
      const next = lobes[k + 1];
      rim.push(next ? [(a + next[0]) / 2, 0.32 * Math.min(r, next[1])] : [Math.PI, 0.16]);
    });
    const half = length * 0.55, cup = 0.14;
    const start = this.pos.length / 3;
    const add = (a: number, r: number) => {
      const du = Math.cos(a) * r * half, dw = Math.sin(a) * r * half;
      const p = base.clone().addScaledVector(f, du).addScaledVector(s, dw).addScaledVector(n, cup * (du * du + dw * dw) / half);
      const normal = n.clone().addScaledVector(f, -2 * cup * du / half).addScaledVector(s, -2 * cup * dw / half).normalize();
      this.pos.push(p.x, p.y, p.z);
      this.nor.push(normal.x, normal.y, normal.z);
      this.card.push(this.anchorY, 0, patch);
      this.col.push(tone, tone, tone);
    };
    add(0, 0);
    for (const [a, r] of rim) add(a, r);
    for (let k = 0; k < rim.length; k++) this.idx.push(start, start + 1 + k, start + 1 + ((k + 1) % rim.length));
  }

  geometry() {
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(this.pos, 3));
    g.setAttribute('normal', new T.Float32BufferAttribute(this.nor, 3));
    g.setAttribute('aCard', new T.Float32BufferAttribute(this.card, 3));
    g.setAttribute('color', new T.Float32BufferAttribute(this.col, 3));
    g.setIndex(this.idx);
    g.computeBoundingSphere();
    g.userData = {masses: this.masses, leaves: this.leafRange};
    return g;
  }
}

/** How far inside the masses a point lies: under 1 inside (the least over the masses, ignoring the small bulges). */
function depthIn(masses: Mass[], dome: boolean, p: T.Vector3) {
  let best = Infinity;
  for (const m of masses) {
    let u = (p.y - m.c[1]) / m.r[1];
    if (dome) u = u < 0 ? u / 0.6 : u;   // the flatter underside (domeHeight at −1 is −0.6)
    if (Math.abs(u) >= 1) { best = Math.min(best, Math.abs(u)); continue; }
    const w = profile(m.taper ?? 1).width(Math.max(-1, Math.min(1, u)));
    const dx = (p.x - m.c[0]) / (m.r[0] * w), dz = (p.z - m.c[2]) / (m.r[2] * w);
    best = Math.min(best, Math.sqrt(dx * dx + dz * dz + u * u));
  }
  return best;
}

const curve = (points: T.Vector3[], n: number) => new T.CatmullRomCurve3(points, false, 'centripetal').getPoints(n);

/** Point of a polyline at height `y` (the first crossing), and the fraction of the way along it. */
function atHeight(path: T.Vector3[], y: number) {
  for (let i = 1; i < path.length; i++)
    if (path[i].y >= y) {
      const t = (y - path[i - 1].y) / Math.max(1e-6, path[i].y - path[i - 1].y);
      return {point: path[i - 1].clone().lerp(path[i], t), at: (i - 1 + t) / (path.length - 1)};
    }
  return {point: path[path.length - 1].clone(), at: 1};
}

/** Direction `dir` turned by `angle` about a random axis square to it. */
function turn(dir: T.Vector3, angle: number, random: () => number) {
  const axis = new T.Vector3().crossVectors(dir, new T.Vector3(random() - 0.5, random() - 0.5, random() - 0.5)).normalize();
  return dir.clone().applyAxisAngle(axis, angle).normalize();
}

const models = new Map<string, TreeModel>();

/**
 * Type `variant` (0, 1, 2 = A, B, C) of a shape. Built from its own fixed seed (shape and type), so a model never depends
 * on where or when it is drawn. Cached.
 */
export function treeModel(name: TreeShape, variant: number): TreeModel {
  const key = `${name}:${variant}`;
  const cached = models.get(key);
  if (cached) return cached;
  const shape = SHAPES[name];
  const type = shape.types[variant];
  if (!type) throw Error(`${name} has no type ${variant}`);
  const random = seeded(1009 + variant * 7919 + name.length * 131 + name.charCodeAt(0) * 17);
  const R = shape.radius, dome = shape.form === 'dome';
  const masses = type.masses, main = masses[0];
  const wood = new Wood();
  const inside = (p: T.Vector3, limit: number) => depthIn(masses, dome, p) < limit;

  // A limb from `from` toward `to`, shortened until its end lies well inside the crown (`limit`); skipped when too short.
  const limb = (from: T.Vector3, to: T.Vector3, r0: number, r1: number, arch: number, limit = 0.82) => {
    let end = to.clone();
    for (let k = 0; k < 12 && !inside(end, limit); k++) end = from.clone().lerp(end, 0.85);
    if (!inside(end, limit) || end.distanceTo(from) < 0.3) return null;
    const mid = from.clone().lerp(end, 0.5).add(new T.Vector3(0, arch * end.distanceTo(from), 0));
    const path = new T.QuadraticBezierCurve3(from, mid, end).getPoints(6);
    wood.tube(path, path.map((_, i) => r0 + (r1 - r0) * i / (path.length - 1)), r0 > R * 0.4 ? 16 : 12);
    wood.branches.push(path);
    return path;
  };
  // Side limbs off a limb (2 or 3) and twigs off the upper side limbs, each 0.58–0.72 of its parent's thickness.
  const fork = (path: T.Vector3[], r0: number, r1: number, count: number, depth: number) => {
    for (let k = 0; k < count; k++) {
      const t = count === 1 ? 0.7 : 0.5 + 0.35 * k / (count - 1);
      const i = Math.min(path.length - 2, Math.floor(t * (path.length - 1)));
      const from = path[i];
      const dir = path[i + 1].clone().sub(from).normalize();
      const out = turn(dir, (30 + 20 * random()) * Math.PI / 180, random);
      const length = path[0].distanceTo(path[path.length - 1]) * (0.5 + 0.2 * random());
      const radius = (r0 + (r1 - r0) * t) * (0.58 + 0.14 * random());
      const child = limb(from, from.clone().addScaledVector(out, length), radius, Math.max(0.0216, radius * 0.6), 0.08, 0.9);
      if (child && depth > 0) fork(child, radius, radius * 0.6, child[child.length - 1].y > from.y ? 2 : 1, depth - 1);
    }
  };

  const crownTop = Math.max(...masses.map(m => m.c[1] + m.r[1]));
  const crownBottom = Math.min(...masses.map(m => m.c[1] - (dome ? 0.6 : 1) * m.r[1]));
  let anchor: number;

  if (dome) {
    // Maple: one stem per dome, split from a common foot just above the ground, curving in a soft S up into the dome;
    // flat shelf limbs run out under each dome's crown.
    const foot = new T.Vector3(0.1 * type.lean, 0.6, 0.03);
    masses.forEach((m, j) => {
      const end = new T.Vector3(m.c[0] * 0.8, m.c[1] + 0.35 * m.r[1], m.c[2] * 0.8);
      const across = new T.Vector3(-(end.z - foot.z), 0, end.x - foot.x).normalize().multiplyScalar(0.55 * (j % 2 ? -1 : 1));
      const controls = [foot.clone(), foot.clone().lerp(end, 0.35).add(across), foot.clone().lerp(end, 0.7).sub(across), end];
      const stem = curve(j === 0 ? [new T.Vector3(0, 0, 0), ...controls] : controls, 10);
      const radii = stem.map((_, i) => j === 0 ? R * (1.35 - 0.53 * i / (stem.length - 1)) : R * (1.0 - 0.4 * i / (stem.length - 1)));
      wood.tube(stem, radii, j === 0 ? 32 : 20);
      wood.trunks.push(j === 0 ? stem : [new T.Vector3(0, 0, 0), ...stem]);
      const shelves = j === 0 ? 4 : 3;
      const outward = Math.atan2(m.c[2], m.c[0] || 1e-3);
      for (let k = 0; k < shelves; k++) {
        const a = (j === 0 ? random() * 6.28 : outward) + (k - (shelves - 1) / 2) * (j === 0 ? 1.57 : 0.9) + (random() - 0.5) * 0.4;
        // Shelf limbs arch out from the stem's tip and down toward the rim, inside the dome (an umbrella's ribs).
        const path: T.Vector3[] = [];
        for (let t = 0; t <= 6; t++) {
          const f = 0.85 * t / 6;
          path.push(new T.Vector3(end.x + (m.c[0] + Math.cos(a) * f * m.r[0] - end.x) * Math.min(1, t / 2),
            m.c[1] + m.r[1] * (0.35 - 0.5 * f * f), end.z + (m.c[2] + Math.sin(a) * f * m.r[2] - end.z) * Math.min(1, t / 2)));
        }
        wood.tube(path, path.map((_, i) => R * (0.6 - 0.32 * i / 6)), 16);
        wood.branches.push(path);
        fork(path, R * 0.6, R * 0.28, 2, 1);
      }
    });
    anchor = masses[0].c[1] - masses[0].r[1];
  } else if (shape.leader) {
    // Ginkgo and pine: a central stem from the ground to near the top, leaning toward the top mass; short limbs radiate
    // from it inside the crown.
    const topY = crownTop - 0.12 * crownTop;
    const stem: T.Vector3[] = [];
    for (let i = 0; i <= 10; i++) {
      const y = topY * i / 10, t = y / topY;
      stem.push(new T.Vector3(main.c[0] * t * t + 0.04 * type.lean * Math.sin(3 * t), y, main.c[2] * t * t));
    }
    wood.tube(stem, stem.map((_, i) => R * (1.35 - 1.23 * i / 10)), 32);
    wood.trunks.push(stem);
    const count = name === 'pine' ? 9 : 12;
    for (let k = 0; k < count; k++) {
      const y = crownBottom + 0.4 + (topY * 0.85 - crownBottom - 0.4) * (k + 0.5) / count;
      const {point, at} = atHeight(stem, y);
      const a = k * 2.39996 + random() * 0.5;
      const rise = name === 'pine' ? 0.1 + 0.1 * random() : 0.6 + 0.4 * random();   // pine flat, ginkgo 45–60° from upright
      const dir = new T.Vector3(Math.cos(a), rise, Math.sin(a)).normalize();
      const radius = R * (1.35 - 1.23 * at) * 0.75;
      const path = limb(point, point.clone().addScaledVector(dir, 3), radius, radius * 0.5, 0.05);
      if (path && name === 'ginkgo') fork(path, radius, radius * 0.5, 2, 0);
    }
    anchor = (crownBottom + crownTop) / 2;
  } else {
    // Cherry, zelkova, camphor: a cone trunk into the main mass, with one main limb per other mass (and one up into the
    // main mass and one to the back), each forking twice, at different heights on each side.
    const end = new T.Vector3(main.c[0] * 0.45, main.c[1] - 0.2 * main.r[1], main.c[2] * 0.45);
    const s = type.lean;
    const stem = curve([new T.Vector3(0, 0, 0), new T.Vector3(0.05 * s, 0.3 * end.y, 0.02),
      new T.Vector3(0.5 * end.x + 0.12 * s, 0.62 * end.y, 0.5 * end.z + 0.04), end], 10);
    wood.tube(stem, stem.map((_, i) => R * (1.35 - 0.53 * i / (stem.length - 1))), 32);
    wood.trunks.push(stem);
    // Each main limb reaches out toward the far side of its mass, so the bare tree keeps the crown's outline (proposal-3a).
    const outTo = (m: Mass, up: number, out: number) => {
      let ux = m.c[0], uz = m.c[2];
      const l = Math.hypot(ux, uz);
      if (l < 0.3) { const a = random() * Math.PI * 2; ux = Math.cos(a); uz = Math.sin(a); } else { ux /= l; uz /= l; }
      return new T.Vector3(m.c[0] + ux * out * m.r[0], m.c[1] + up * m.r[1], m.c[2] + uz * out * m.r[2]);
    };
    const targets = [
      ...masses.slice(1).map(m => outTo(m, 0.25, 0.6)),
      new T.Vector3(main.c[0] - 0.35 * main.r[0] * Math.sign(s), main.c[1] + 0.6 * main.r[1], main.c[2] + 0.1 * main.r[2]),
      new T.Vector3(main.c[0] + 0.2 * main.r[0] * Math.sign(s), main.c[1] + 0.25 * main.r[1], main.c[2] - 0.65 * main.r[2]),
      ...(masses.length < 4 ? [new T.Vector3(main.c[0] + 0.15 * main.r[0] * Math.sign(s), main.c[1] + 0.3 * main.r[1],
        main.c[2] + 0.65 * main.r[2])] : []),
    ];
    const forks = type.forks ?? [0.85];
    targets.forEach((target, k) => {
      const {point} = atHeight(stem, end.y * forks[k % forks.length] * (k >= forks.length ? 0.97 : 1));
      const path = limb(point, target, R * 0.6, R * 0.36, 0.12, 0.85);
      if (path) fork(path, R * 0.6, R * 0.36, k % 2 ? 2 : 3, 1);
    });
    anchor = end.y;
  }

  const crown = new Crown(anchor);
  for (const m of masses) crown.addMass(m, dome, random, dome ? 0.72 : 1);
  if (dome) addMapleLeaves(crown, masses, random);
  const model = {wood: wood.geometry(), leaves: crown.geometry(), shape, type};
  models.set(key, model);
  return model;
}

/** Leaf length at scale 1 (an exaggerated miniature, STYLE_GUIDE「樹木と生け垣」). */
export const MAPLE_LEAF = 0.45;
/** Leaves per square metre of a dome's plan (its x and z half widths multiplied). */
const LEAF_DENSITY = 170;

/**
 * The maple's leaves, laid like roof tiles over each dome: full-size (0.85–1.05) on the top and body, half-size
 * (0.45–0.65) round the rim, underneath and where the dome droops, so one tree always mixes the two.
 */
function addMapleLeaves(crown: Crown, masses: Mass[], random: () => number) {
  crown.leafRange.start = crown.pos.length / 3;
  const up = new T.Vector3(0, 1, 0);
  masses.forEach((m, j) => {
    const seed = crown.masses[j].seed;
    const count = Math.round(LEAF_DENSITY * m.r[0] * m.r[2]);
    const low = -1;
    for (let k = 0; k < count; k++) {
      const u = low + (1 - low) * random(), phi = random() * Math.PI * 2;
      const surface = Crown.point(m, true, u, phi, seed);
      const normal = new T.Vector3((surface.x - m.c[0]) / m.r[0] ** 2, (surface.y - m.c[1]) / m.r[1] ** 2,
        (surface.z - m.c[2]) / m.r[2] ** 2).normalize();
      // Standing a little off the dome (0.06–0.22 m), so the leaves, not the dome under them, make the surface.
      const at = surface.addScaledVector(normal, 0.06 + 0.16 * random());
      const rim = u < -0.2;
      const small = rim || random() < 0.14;
      const scale = small ? 0.45 + 0.2 * random() : 0.85 + 0.2 * random();
      const outward = new T.Vector3(Math.cos(phi), 0, Math.sin(phi));
      // Faces tilt up from the surface; rim leaves hang their tips down (more so on a drooping dome).
      const face = normal.clone().addScaledVector(up, rim ? 0.15 : 0.55).add(new T.Vector3(random() - 0.5, random() - 0.5,
        random() - 0.5).multiplyScalar(0.5)).normalize();
      const tip = outward.clone().addScaledVector(up, rim ? (m.droop ? -0.9 : -0.35) : -0.15 * random());
      const length = MAPLE_LEAF * scale;
      const base = at.clone().addScaledVector(tip.clone().normalize(), -0.3 * length);
      crown.addLeaf(base, tip, face, length, random(), (0.82 + 0.25 * random()) * (u < 0 ? 0.8 : 1));
      if (small) crown.leafRange.small++; else crown.leafRange.large++;
    }
  });
  crown.leafRange.count = crown.pos.length / 3 - crown.leafRange.start;
}

export type ShrubForm = 'ball' | 'hedge';
const shrubs = new Map<string, {twigs: T.BufferGeometry; core: T.BufferGeometry; leaves: T.BufferGeometry}>();
const unit = new T.SphereGeometry(1, 48, 32);

/**
 * A clipped shrub, in metres, standing on y = 0: a rounded azalea ball (玉作り, 1.4 m across, 0.85 m tall) or a 3.6 m piece of
 * clipped hedge (1 m wide and tall, square with rounded edges; pieces overlap a little and read as one hedge). A dark core
 * keeps it from being seen through; a thick band of wool surrounds the core as a clipped face looks.
 */
export function shrubModel(form: ShrubForm, variant: number) {
  const key = `${form}:${variant}`;
  const cached = shrubs.get(key);
  if (cached) return cached;
  const random = seeded(6007 + variant * 409 + (form === 'hedge' ? 77 : 0));
  const crown = new Crown(-0.5);
  let core: T.BufferGeometry;
  if (form === 'ball') {
    const [a, b] = [0.7 * (0.92 + 0.16 * random()), 0.46 * (0.9 + 0.2 * random())];
    core = unit.clone();
    core.scale(a * 0.9, b * 0.9, a * 0.9);
    core.translate(0, b * 0.85, 0);
    crown.addMass({c: [0, b * 0.85, 0], r: [a, b, a]}, false, random);
  } else {
    const L = 3.6, D = 1.0, Hh = 1.0, round = 0.28;
    core = new RoundedBoxGeometry(L - 0.04, Hh - 0.08, D - 0.08, 6, round);
    core.translate(0, (Hh - 0.12) / 2, 0);
    const band = new RoundedBoxGeometry(L + 0.08, Hh + 0.08, D + 0.08, 6, round);
    band.translate(0, Hh / 2, 0);
    const {position, normal} = band.attributes;
    const seed = random();
    for (let i = 0; i < position.count; i++) {
      const x = position.getX(i), y = position.getY(i), z = position.getZ(i);
      crown.pos.push(x, y, z);
      crown.nor.push(normal.getX(i), normal.getY(i), normal.getZ(i));
      crown.card.push(crown.anchorY, hash3(y, z + seed, x), hash3(z, x, y + seed));
      const shade = 0.78 + 0.22 * normal.getY(i);
      crown.col.push(shade, shade, shade);
      crown.idx.push(i);
    }
  }
  const twigs = new Wood();
  if (form === 'hedge') {
    for (let i = 0; i < 18; i++) {
      const x = (i - 8.5) * 0.19, z = (random() - 0.5) * 0.55;
      const fork = new T.Vector3(x, 0.4, z);
      twigs.tube([new T.Vector3(x, 0, z), fork], [0.025, 0.016], 12, false);
      for (const sign of [-1, 1]) {
        const tip = new T.Vector3(x + sign * 0.16, 0.7 + 0.26 * random(), z + 0.18 * (random() - 0.5));
        twigs.tube([fork, tip], [0.016, 0.003], 12);
      }
    }
  }
  const model = {core, leaves: crown.geometry(), twigs: twigs.geometry()};
  shrubs.set(key, model);
  return model;
}

/** Crown fabric: long curly boa for the masses and hedges, flat felt for the maple's leaves (seen from both sides). */
export type Fabric = 'boa' | 'leaf';

/**
 * The crown material: boa/fleece (roughness 1, a soft sheen, a curly pile in the normal that fades out with distance so it
 * never flickers), darker in the inner colour band, contracting as leaves fall through the autumn. Takes `snow` for the
 * top-facing white cover and leaves season per instance (see raceTrees.ts: aState, aMain, aPatch, aBlossom). No seam
 * line is drawn: seams sink into the pile (STYLE_GUIDE「素材と造形」).
 */
export function foliageMaterial(snow: number, fabric: Fabric) {
  const leaf = fabric === 'leaf';
  const material = new T.MeshPhysicalMaterial({color: '#fff', roughness: 1, vertexColors: true, sheen: leaf ? 0.35 : 1,
    sheenRoughness: 0.8, sheenColor: new T.Color(leaf ? '#8a8a8a' : '#d8d8d8'), side: leaf ? T.DoubleSide : T.FrontSide});
  material.onBeforeCompile = shader => {
    shader.uniforms.uSnow = {value: snow};
    shader.uniforms.uPile = {value: leaf ? 0.12 : 0.55};
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
        attribute vec3 aCard;
        attribute vec4 aState;
        attribute vec3 aMain;
        attribute vec3 aPatch;
        attribute vec3 aBlossom;
        varying vec3 vCard;
        varying float vLeaf;
        varying float vBloom;
        varying vec3 vMain;
        varying vec3 vPatch;
        varying vec3 vBlossom;
        varying vec3 vSpot;
        varying vec3 vLocal;
        varying float vUp;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vCard = aCard; vLeaf = aState.x; vBloom = aState.z;
        vMain = aMain; vPatch = aPatch; vBlossom = aBlossom;
        // Keep each mass connected during leaf-out. Clipped bands retain their span along x.
        float fullness = pow(aState.x, 1.0 / 3.0);
        vec3 anchor = vec3(aCard.x < 0.0 ? position.x : 0.0, abs(aCard.x), 0.0);
        transformed = mix(anchor, transformed, fullness);
        vSpot = position * 0.3 + aState.w * 23.0;
        vLocal = position;
        vUp = normal.y;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
        uniform float uSnow;
        uniform float uPile;
        varying vec3 vCard;
        varying float vLeaf;
        varying float vBloom;
        varying vec3 vMain;
        varying vec3 vPatch;
        varying vec3 vBlossom;
        varying vec3 vSpot;
        varying vec3 vLocal;
        varying float vUp;
        float leafHash(vec3 p) { return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
        float leafNoise(vec3 p) {
          vec3 i = floor(p), f = fract(p);
          f = f * f * (3.0 - 2.0 * f);
          return mix(
            mix(mix(leafHash(i), leafHash(i + vec3(1, 0, 0)), f.x), mix(leafHash(i + vec3(0, 1, 0)), leafHash(i + vec3(1, 1, 0)), f.x), f.y),
            mix(mix(leafHash(i + vec3(0, 0, 1)), leafHash(i + vec3(1, 0, 1)), f.x), mix(leafHash(i + vec3(0, 1, 1)), leafHash(i + vec3(1, 1, 1)), f.x), f.y),
            f.z);
        }
        // Curly pile: ridged noise, one curl about 8 cm across.
        float pileCurl(vec3 p) {
          return abs(2.0 * leafNoise(p) - 1.0) + 0.5 * abs(2.0 * leafNoise(p * 2.3 + 7.1) - 1.0);
        }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        bool flower = vCard.y < vBloom;
        if (vLeaf <= 0.0) discard;
        float patchy = smoothstep(0.3, 0.7, 0.6 * leafNoise(vSpot) + 0.4 * vCard.z);
        diffuseColor.rgb *= flower ? vBlossom : mix(vMain, vPatch, patchy);
        vec3 pileAt = vLocal * 12.0;
        float pileFade = 1.0 - smoothstep(0.35, 0.9, length(fwidth(pileAt)));
        diffuseColor.rgb *= 1.0 - uPile * 0.25 * pileFade * (pileCurl(pileAt) - 0.6);
        diffuseColor.rgb *= 0.92 + 0.16 * leafNoise(vLocal * vec3(38., 95., 38.));
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.86, 0.88, 0.9), uSnow * smoothstep(0.15, 0.75, vUp));`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        {
          // Bump from the pile's height (about 2 cm), by screen-space derivatives as three's bump map does.
          vec3 q = vLocal * 12.0;
          float fade = 1.0 - smoothstep(0.35, 0.9, length(fwidth(q)));
          float height = uPile * 0.03 * fade * pileCurl(q);
          vec3 sx = dFdx(-vViewPosition), sy = dFdy(-vViewPosition);
          vec3 r1 = cross(sy, normal), r2 = cross(normal, sx);
          float det = dot(sx, r1);
          vec3 grad = sign(det) * (dFdx(height) * r1 + dFdy(height) * r2);
          if (abs(det) > 0.0) normal = normalize(abs(det) * normal - grad);
        }`);
  };
  material.customProgramCacheKey = () => `wool-crown-${fabric}`;
  return material;
}

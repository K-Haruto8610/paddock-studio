import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import * as T from 'three';
import {seeded} from './scenery';

/**
 * Rounded wool tufts on cloth-wrapped limbs follow the original species silhouettes.
 *
 * Everything is generated in metres at a species' nominal size; instances scale it by a little. Leaves carry only lightness;
 * their colour (season, autumn patches, blossom) comes from the instance (see `foliageMaterial`).
 */

export type TreeShape = 'zelkova' | 'ginkgo' | 'cherry' | 'maple' | 'camphor' | 'pine';
export type ShrubLeaf = 'azalea' | 'enkianthus' | 'box';
export type LeafKind = TreeShape | ShrubLeaf;

type Shape = {
  /** Nominal height and crown width (m). */
  height: number; width: number;
  /** Crown outline: where it starts (fraction of height), where it is widest (fraction of the crown), how full (0.4 boxy … 1 pointed). */
  base: number; widest: number; round: number;
  /** Trunk radius at the foot (m). */
  radius: number;
  /** Scaffold trees: trunk to `trunk` (fraction of height), `limbs` limbs at `angle` from vertical, `reach` long (fraction of height). */
  trunk: number; limbs: number; angle: number; reach: number;
  /** Leader trees (ginkgo, pine): whorls of `perWhorl` branches every `step` m from `trunk`, at `angle`. */
  leader?: {step: number; perWhorl: number};
  /** Children per level below the scaffold, their angle off the parent, upward bias and length ratio. */
  children: number[]; spread: number; rise: number; ratio: number;
  /** Candidate sites per tree and their size (m). Pads: sites gather in flat pads at the tips (pine). */
  cards: number; card: number; pads?: boolean;
};

export const SHAPES: Record<TreeShape, Shape> = {
  zelkova: {height: 13, width: 12, base: 0.3, widest: 0.72, round: 0.42, radius: 0.32, trunk: 0.3, limbs: 5, angle: 0.62,
    reach: 0.5, children: [3, 2, 2], spread: 0.55, rise: 0.16, ratio: 0.62, cards: 680, card: 1.7},
  ginkgo: {height: 14, width: 5.6, base: 0.14, widest: 0.32, round: 0.9, radius: 0.27, trunk: 0.2, limbs: 0, angle: 1.0,
    reach: 0, leader: {step: 1.1, perWhorl: 3}, children: [3], spread: 0.5, rise: 0.22, ratio: 0.6, cards: 440, card: 1.2},
  cherry: {height: 8, width: 11, base: 0.26, widest: 0.5, round: 0.38, radius: 0.3, trunk: 0.22, limbs: 4, angle: 1.15,
    reach: 0.75, children: [3, 2, 2], spread: 0.6, rise: 0.05, ratio: 0.62, cards: 620, card: 1.55},
  maple: {height: 8.5, width: 8, base: 0.24, widest: 0.5, round: 0.5, radius: 0.19, trunk: 0.28, limbs: 5, angle: 0.72,
    reach: 0.45, children: [3, 2, 2], spread: 0.6, rise: 0.12, ratio: 0.62, cards: 440, card: 1.2},
  camphor: {height: 12, width: 12, base: 0.2, widest: 0.45, round: 0.5, radius: 0.36, trunk: 0.22, limbs: 6, angle: 0.8,
    reach: 0.45, children: [3, 2, 2], spread: 0.6, rise: 0.1, ratio: 0.62, cards: 700, card: 1.75},
  pine: {height: 10, width: 7, base: 0.42, widest: 0.38, round: 0.6, radius: 0.22, trunk: 0.42, limbs: 0, angle: 1.32,
    reach: 0, leader: {step: 1.15, perWhorl: 2}, children: [3], spread: 0.55, rise: 0.02, ratio: 0.55, cards: 360, card: 1.3,
    pads: true},
};

export type TreeModel = {wood: T.BufferGeometry; leaves: T.BufferGeometry; shape: Shape};

/** Tapering tubes with bark uv (u round the bark in 0.6 m repeats, v up it in 1.2 m repeats). */
class Wood {
  pos: number[] = []; nor: number[] = []; uv: number[] = []; idx: number[] = [];
  tube(points: T.Vector3[], radii: number[], sides: number) {
    radii = radii.map(r => r * 1.25 + 0.018);
    const base = this.pos.length / 3;
    let along = 0;
    let reference = new T.Vector3(1, 0, 0.3).normalize();
    const wraps = Math.max(1, Math.round((2 * Math.PI * radii[0]) / 0.6));
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      const dir = (i < points.length - 1 ? points[i + 1].clone().sub(p) : p.clone().sub(points[i - 1])).normalize();
      if (i > 0) along += p.distanceTo(points[i - 1]);
      let side = reference.clone().addScaledVector(dir, -reference.dot(dir));
      if (side.lengthSq() < 1e-6) side = new T.Vector3(0, 0, 1).addScaledVector(dir, -dir.z);
      side.normalize();
      reference = side.clone();
      const other = new T.Vector3().crossVectors(dir, side);
      for (let s = 0; s <= sides; s++) {
        const a = (s / sides) * Math.PI * 2;
        const n = side.clone().multiplyScalar(Math.cos(a)).addScaledVector(other, Math.sin(a));
        this.pos.push(p.x + n.x * radii[i], p.y + n.y * radii[i], p.z + n.z * radii[i]);
        this.nor.push(n.x, n.y, n.z);
        this.uv.push((s / sides) * wraps, along / 1.2);
      }
    }
    for (let i = 0; i < points.length - 1; i++)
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
    return g;
  }
}

// Sample the same seeded canopy sites without changing the layout of the branches.
const puff = new T.SphereGeometry(1, 10, 7);
class Wool {
  pos: number[] = []; nor: number[] = []; card: number[] = []; col: number[] = []; idx: number[] = [];
  sites = 0;
  constructor(private readonly stride: number) {}
  add(center: T.Vector3, facing: T.Vector3, outward: T.Vector3, size: number, roll: number, card: [number, number, number], shade: number) {
    if (this.sites++ % this.stride) return;
    const base = this.pos.length / 3;
    const n = new T.Vector3();
    for (let i = 0; i < puff.attributes.position.count; i++) {
      n.fromBufferAttribute(puff.attributes.position, i).applyAxisAngle(facing, roll);
      const r = size * (0.89 + 0.09 * card[2]);
      this.pos.push(center.x + n.x * r, center.y + n.y * r * 0.88, center.z + n.z * r);
      n.addScaledVector(outward, 0.22).normalize();
      this.nor.push(n.x, n.y, n.z);
      this.card.push(...card);
      this.col.push(shade, shade, shade);
    }
    for (const index of puff.index!.array) this.idx.push(base + index);
  }
  geometry() {
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(this.pos, 3));
    g.setAttribute('normal', new T.Float32BufferAttribute(this.nor, 3));
    g.setAttribute('aCard', new T.Float32BufferAttribute(this.card, 3));
    g.setAttribute('color', new T.Float32BufferAttribute(this.col, 3));
    g.setIndex(this.idx);
    g.computeBoundingSphere();
    return g;
  }
}

const randomUnit = (random: () => number) => {
  const z = random() * 2 - 1, a = random() * Math.PI * 2, r = Math.sqrt(1 - z * z);
  return new T.Vector3(r * Math.cos(a), z, r * Math.sin(a));
};

const models = new Map<string, TreeModel>();

/** One tree of a shape (`variant` picks the random layout; a few per shape keep a row from repeating). Cached. */
export function treeModel(name: TreeShape, variant: number): TreeModel {
  const key = `${name}:${variant}`;
  const cached = models.get(key);
  if (cached) return cached;
  const shape = SHAPES[name];
  const random = seeded(1009 + variant * 7919 + name.length * 131 + name.charCodeAt(0) * 17);
  const {height: H, width: W} = shape;
  const crownFrom = shape.base * H, crownSpan = H - crownFrom, centre = crownFrom + crownSpan * 0.5;
  const p = Math.log(0.5) / Math.log(shape.widest);
  // Each tree's outline is the species' outline with a few soft bulges, so no two variants share a silhouette.
  const bulge = [0, 1, 2].map(() => ({angle: random() * Math.PI * 2, amount: 0.08 + random() * 0.1}));
  const radiusAt = (y: number, x = 0, z = 0) => {
    const t = (y - crownFrom) / crownSpan;
    if (t <= 0 || t >= 1) return 0;
    const azimuth = Math.atan2(z, x);
    const wobble = 1 + bulge.reduce((s, b) => s + b.amount * Math.cos(azimuth - b.angle), 0) - 0.04;
    return (W / 2) * wobble * Math.pow(Math.sin(Math.PI * Math.pow(t, p)), shape.round);
  };
  const inside = (v: T.Vector3, margin = 1) => Math.hypot(v.x, v.z) <= radiusAt(v.y, v.x, v.z) * margin;
  const wood = new Wood();
  const tips: {at: T.Vector3; dir: T.Vector3}[] = [];
  const up = new T.Vector3(0, 1, 0);
  const sides = (r: number) => (r > 0.12 ? 7 : r > 0.06 ? 5 : 3);
  const last = shape.children.length + 1;

  const grow = (from: T.Vector3, dir: T.Vector3, length: number, radius: number, level: number) => {
    let to = from.clone().addScaledVector(dir, length);
    if (inside(from) && !inside(to)) {
      let lo = 0, hi = 1;
      for (let i = 0; i < 10; i++) {
        const mid = (lo + hi) / 2;
        if (inside(from.clone().lerp(to, mid))) lo = mid; else hi = mid;
      }
      to = from.clone().lerp(to, Math.max(lo, 0.3));
    }
    const span = from.distanceTo(to);
    // A slight bend, and sag where the branch runs out sideways.
    const bend = randomUnit(random).multiplyScalar(span * 0.07);
    const mid = from.clone().lerp(to, 0.5).add(bend);
    mid.y -= span * 0.05 * (1 - Math.abs(dir.y));
    const end = radius * 0.7;
    if (level >= last - 1) wood.tube([from, to], [radius, end], sides(radius));
    else wood.tube([from, mid, to], [radius, radius * 0.85, end], sides(radius));
    if (level === last) {
      tips.push({at: to, dir: dir.clone()});
      return;
    }
    const n = shape.children[level - 1];
    for (let k = 0; k < n; k++) {
      const t = k === 0 ? 1 : 0.4 + 0.55 * random();
      const at = t < 0.5 ? from.clone().lerp(mid, t * 2) : mid.clone().lerp(to, t * 2 - 1);
      const across = new T.Vector3().crossVectors(dir, Math.abs(dir.y) > 0.95 ? new T.Vector3(1, 0, 0) : up).normalize()
        .applyAxisAngle(dir, (k / n) * Math.PI * 2 + random() * 1.2);
      const child = dir.clone().applyAxisAngle(across, shape.spread * (k === 0 ? 0.45 : 1) * (0.7 + 0.6 * random()));
      child.y += shape.rise;
      child.normalize();
      const r = Math.min(end, radius * (k === 0 ? 0.72 : 0.58));
      grow(at, child, length * shape.ratio * (0.8 + 0.4 * random()) * (k === 0 ? 1 : 0.88), r, level + 1);
    }
  };

  const R = shape.radius;
  if (shape.leader) {
    // A central stem to the top, bending a little, with whorls of branches that shorten with the outline.
    const points = [new T.Vector3(0, 0, 0)], radii = [R * 1.35];
    const steps = 7;
    const lean = randomUnit(random).setY(0).multiplyScalar(name === 'pine' ? 0.06 : 0.015);
    for (let i = 1; i <= steps; i++) {
      const y = (i / steps) * H * 0.97;
      const wander = name === 'pine' ? 0.12 * Math.sin(i * 1.7 + variant) : 0.03;
      points.push(new T.Vector3(lean.x * y + wander * (random() - 0.5), y, lean.z * y + wander * (random() - 0.5)));
      radii.push(R * Math.max(0.12, 1 - (i / steps) * 0.9));
    }
    wood.tube(points, radii, 8);
    const stemAt = (y: number) => {
      const f = Math.min(steps - 1e-3, (y / (H * 0.97)) * steps), i = Math.floor(f);
      return {point: points[i].clone().lerp(points[i + 1], f - i), radius: T.MathUtils.lerp(radii[i], radii[i + 1], f - i)};
    };
    for (let y = shape.trunk * H; y < H * 0.95; y += shape.leader.step * (0.8 + 0.4 * random())) {
      const turn = random() * Math.PI * 2;
      for (let k = 0; k < shape.leader.perWhorl; k++) {
        const a = turn + (k / shape.leader.perWhorl) * Math.PI * 2 + (random() - 0.5) * 0.6;
        const angle = shape.angle * (0.85 + 0.3 * random());
        const dir = new T.Vector3(Math.cos(a) * Math.sin(angle), Math.cos(angle), Math.sin(a) * Math.sin(angle));
        const {point, radius} = stemAt(y);
        const reach = Math.max(0.6, radiusAt(y + 0.5, dir.x, dir.z) * 1.05) / Math.sin(angle);
        grow(point, dir, reach * 0.6, Math.max(0.02, radius * 0.45), 1);
      }
    }
  } else {
    // A trunk to the first fork, then scaffold limbs fanning out.
    const top = shape.trunk * H;
    const lean = randomUnit(random).setY(0).multiplyScalar(0.03);
    const points = [0, 0.35, top * 0.55, top].map(y => new T.Vector3(lean.x * y, y, lean.z * y));
    wood.tube(points, [R * 1.35, R, R * 0.92, R * 0.82], 8);
    const turn = random() * Math.PI * 2;
    for (let i = 0; i < shape.limbs; i++) {
      const a = turn + (i / shape.limbs) * Math.PI * 2 + (random() - 0.5) * 0.7;
      const angle = shape.angle * (0.8 + 0.4 * random());
      const dir = new T.Vector3(Math.cos(a) * Math.sin(angle), Math.cos(angle), Math.sin(a) * Math.sin(angle));
      const from = points[3].clone().lerp(points[2], random() * 0.25);
      grow(from, dir, shape.reach * H * (0.75 + 0.35 * random()) * 0.55, R * 0.82 * (0.5 + 0.15 * random()), 1);
    }
    // The leader often carries on up the middle.
    grow(points[3].clone(), new T.Vector3(0, 1, 0), shape.reach * H * 0.5, R * 0.45, 1);
  }

  // Tuft sites in clusters: most at the twig tips, the rest filling out the outline so the silhouette is the species'.
  // 36 triangles replace 18 quads per tuft.
  const cards = new Wool(18);
  const clusters = Math.round(shape.cards / 5);
  const fromTips = shape.pads ? clusters : Math.round(clusters * 0.5);
  const order = tips.map((tip, i) => ({tip, key: random() + i * 0})).sort((a, b) => a.key - b.key).map(t => t.tip);
  const centres: T.Vector3[] = [];
  for (let i = 0; i < fromTips && order.length; i++) centres.push(order[i % order.length].at.clone());
  for (let tries = 0; centres.length < clusters && tries < 20000; tries++) {
    const v = new T.Vector3((random() - 0.5) * W * 1.2, crownFrom + random() * crownSpan, (random() - 0.5) * W * 1.2);
    const R0 = radiusAt(v.y, v.x, v.z);
    if (R0 <= 0) continue;
    const r = Math.hypot(v.x, v.z) / R0;
    if (r <= 1 && (r > 0.6 || random() < 0.1)) centres.push(v);
  }
  const halfX = W / 2, halfY = crownSpan / 2;
  for (const c of centres) {
    const clusterDrop = random();
    const patch = random();
    for (let j = 0; j < 5; j++) {
      const offset = randomUnit(random).multiplyScalar(shape.card * (0.25 + 0.45 * random()));
      if (shape.pads) offset.y *= 0.3;
      const at = c.clone().add(offset);
      const limit = radiusAt(at.y, at.x, at.z);
      const r = Math.hypot(at.x, at.z);
      if (limit > 0 && r > limit * 1.04) at.multiply(new T.Vector3(limit * 1.04 / r, 1, limit * 1.04 / r));
      // Out of the crown: the gradient of its ellipsoid; for pads, mostly up.
      const outward = shape.pads
        ? new T.Vector3(at.x * 0.3, 1, at.z * 0.3).normalize()
        : new T.Vector3(at.x / (halfX * halfX), (at.y - centre) / (halfY * halfY), at.z / (halfX * halfX)).normalize();
      const facing = outward.clone().addScaledVector(randomUnit(random), shape.pads ? 0.5 : 0.95).normalize();
      // Darker toward the inside and the underside of the crown.
      const depth = limit > 0 ? Math.min(1, r / limit) : 0.5;
      const shade = T.MathUtils.clamp(0.42 + 0.48 * Math.pow(depth, 1.5) + 0.22 * ((at.y - crownFrom) / crownSpan), 0.35, 1.08);
      cards.add(at, facing, outward, shape.card * (0.75 + 0.5 * random()), random() * Math.PI * 2,
        [0.65 * clusterDrop + 0.35 * random(), random(), 0.7 * patch + 0.3 * random()], shade);
    }
  }
  const model = {wood: wood.geometry(), leaves: cards.geometry(), shape};
  models.set(key, model);
  return model;
}

export type ShrubForm = 'ball' | 'hedge';
const shrubs = new Map<string, {core: T.BufferGeometry; leaves: T.BufferGeometry}>();

/**
 * A clipped shrub, in metres, standing on y = 0: a rounded azalea ball (玉作り, 1.4 m across, 0.85 m tall) or a 3.6 m piece of
 * clipped hedge (1 m wide and tall, square with rounded edges; pieces overlap a little and read as one hedge). A dark core
 * keeps it from being seen through; wool tufts sit over its surface, facing out, as a clipped face looks.
 */
export function shrubModel(form: ShrubForm, variant: number) {
  const key = `${form}:${variant}`;
  const cached = shrubs.get(key);
  if (cached) return cached;
  const random = seeded(6007 + variant * 409 + (form === 'hedge' ? 77 : 0));
  const cards = new Wool(10);
  let core: T.BufferGeometry;
  const card = form === 'hedge' ? 0.4 : 0.34;
  if (form === 'ball') {
    const [a, b] = [0.7 * (0.92 + 0.16 * random()), 0.46 * (0.9 + 0.2 * random())];
    core = new T.IcosahedronGeometry(1, 2);
    core.scale(a * 0.9, b * 0.9, a * 0.9);
    core.translate(0, b * 0.85, 0);
    const count = 120;
    for (let i = 0; i < count; i++) {
      const n = randomUnit(random);
      if (n.y < -0.35) n.y = -0.35 + random() * 0.2;
      n.normalize();
      const bump = 1 + 0.06 * (random() - 0.5);
      const at = new T.Vector3(n.x * a * bump, b * 0.85 + n.y * b * bump, n.z * a * bump);
      const outward = new T.Vector3(n.x / a, n.y / b, n.z / a).normalize();
      const facing = outward.clone().addScaledVector(randomUnit(random), 0.7).normalize();
      const shade = T.MathUtils.clamp(0.62 + 0.38 * outward.y, 0.4, 1.05);
      cards.add(at, facing, outward, card * (0.8 + 0.4 * random()), random() * 6.3, [random(), random(), random()], shade);
    }
  } else {
    const L = 3.6, D = 1.0, Hh = 1.0, round = 0.28;
    core = new RoundedBoxGeometry(L - 0.04, Hh - 0.08, D - 0.08, 2, round);
    core.translate(0, (Hh - 0.12) / 2, 0);
    const half = new T.Vector3(L / 2, Hh / 2, D / 2), inner = half.clone().subScalar(round);
    // Surface area of the visible faces (top, both sides, ends); cards in proportion.
    const faces: [T.Vector3, number][] = [
      [new T.Vector3(0, 1, 0), L * D], [new T.Vector3(0, 0, 1), L * Hh], [new T.Vector3(0, 0, -1), L * Hh],
      [new T.Vector3(1, 0, 0), D * Hh], [new T.Vector3(-1, 0, 0), D * Hh],
    ];
    const total = faces.reduce((s, [, area]) => s + area, 0);
    const count = 230;
    for (let i = 0; i < count; i++) {
      let pick = random() * total, normal = faces[0][0];
      for (const [n, area] of faces) { if ((pick -= area) < 0) { normal = n; break; } }
      // A point on that face of the box, then pulled onto the rounded box.
      const p = new T.Vector3((random() * 2 - 1) * half.x, (random() * 2 - 1) * half.y, (random() * 2 - 1) * half.z);
      if (normal.x) p.x = normal.x * half.x;
      if (normal.y) p.y = half.y;
      if (normal.z) p.z = normal.z * half.z;
      if (p.y < -half.y + 0.12) p.y = -half.y + 0.12;
      const clamped = p.clone().clamp(inner.clone().negate(), inner);
      const out = p.clone().sub(clamped);
      const outward = out.lengthSq() > 1e-6 ? out.normalize() : normal.clone();
      const at = clamped.addScaledVector(outward, round * (1 + 0.05 * (random() - 0.5)));
      at.y += half.y;
      const facing = outward.clone().addScaledVector(randomUnit(random), 0.7).normalize();
      const shade = T.MathUtils.clamp(0.6 + 0.4 * outward.y + 0.12 * (at.y / Hh), 0.4, 1.08);
      cards.add(at, facing, outward, card * (0.8 + 0.4 * random()), random() * 6.3, [random(), random(), random()], shade);
    }
  }
  const model = {core, leaves: cards.geometry()};
  shrubs.set(key, model);
  return model;
}

export function foliageMaterial(snow: number) {
  const material = new T.MeshStandardMaterial({color: '#fff', roughness: 1, vertexColors: true});
  material.onBeforeCompile = shader => {
    shader.uniforms.uSnow = {value: snow};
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
        varying float vUp;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vCard = aCard; vLeaf = aState.x; vBloom = aState.z;
        vMain = aMain; vPatch = aPatch; vBlossom = aBlossom;
        vSpot = position * 0.3 + aState.w * 23.0;
        vUp = normal.y;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
        uniform float uSnow;
        varying vec3 vCard;
        varying float vLeaf;
        varying float vBloom;
        varying vec3 vMain;
        varying vec3 vPatch;
        varying vec3 vBlossom;
        varying vec3 vSpot;
        varying float vUp;
        float leafHash(vec3 p) { return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
        float leafNoise(vec3 p) {
          vec3 i = floor(p), f = fract(p);
          f = f * f * (3.0 - 2.0 * f);
          return mix(
            mix(mix(leafHash(i), leafHash(i + vec3(1, 0, 0)), f.x), mix(leafHash(i + vec3(0, 1, 0)), leafHash(i + vec3(1, 1, 0)), f.x), f.y),
            mix(mix(leafHash(i + vec3(0, 0, 1)), leafHash(i + vec3(1, 0, 1)), f.x), mix(leafHash(i + vec3(0, 1, 1)), leafHash(i + vec3(1, 1, 1)), f.x), f.y),
            f.z);
        }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        bool flower = vCard.y < vBloom;
        if (vCard.x >= vLeaf) discard;
        float patchy = smoothstep(0.3, 0.7, 0.6 * leafNoise(vSpot) + 0.4 * vCard.z);
        diffuseColor.rgb *= flower ? vBlossom : mix(vMain, vPatch, patchy);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.86, 0.88, 0.9), uSnow * smoothstep(0.15, 0.75, vUp));`)
      .replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
        normal = normalize(vNormal);`);
  };
  material.customProgramCacheKey = () => 'wool-crown';
  return material;
}

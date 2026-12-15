import * as T from 'three';
import type {HorseModel} from './blenderHorse';
import {type HeadSettings, type Point, SAVED_HEAD, bodyDistance, hoodDistance} from './horseShape';
import {HEAD_AXIS, HEAD_BLEND, HEAD_PIVOT} from './horseRig';

// The mane and tail: strands grown from guides, and the shader that streams them.

type Strand = {points: T.Vector3[]; radius: number; shade: number};
type HairTemplate = {
  positions: Float32Array; normals: Float32Array; colors: Float32Array; index: Uint32Array;
  /** For the sway shader: 0 at the root to 1 at the tip, a random seed per hair, the hair's root, and its path per unit of fraction. */
  fractions: Float32Array; seeds: Float32Array; roots: Float32Array; spans: Float32Array;
};
/** Bump when the template layout changes, so stale templates (hot reload) are never reused. */
const HAIR_TEMPLATE_VERSION = 2;
type Solid = (x: number, y: number, z: number) => number;

/** Thin tapering tubes, one per hair, merged into a single mesh. */
function strandTemplate(strands: Strand[]): HairTemplate {
  const sides = 4;
  const rings = strands.reduce((n, s) => n + s.points.length, 0);
  const positions = new Float32Array(rings * sides * 3), normals = new Float32Array(rings * sides * 3), colors = new Float32Array(rings * sides * 3);
  const fractions = new Float32Array(rings * sides), seeds = new Float32Array(rings * sides);
  const roots = new Float32Array(rings * sides * 3), spans = new Float32Array(rings * sides * 3);
  const index: number[] = [];
  const tangent = new T.Vector3(), side = new T.Vector3(), across = new T.Vector3(), offset = new T.Vector3();
  let v = 0;
  for (const [n, strand] of strands.entries()) {
    const last = strand.points.length - 1;
    let length = 0;
    for (let i = 0; i < last; i++) length += strand.points[i].distanceTo(strand.points[i + 1]);
    // Golden-ratio spacing: any run of neighbouring hairs gets well-spread seeds.
    const seed = ((n + 1) * 0.6180339887) % 1;
    for (let i = 0; i <= last; i++) {
      tangent.copy(strand.points[Math.min(i + 1, last)]).sub(strand.points[Math.max(i - 1, 0)]).normalize();
      // Carry the frame along the hair so the tube never twists.
      if (i === 0) side.set(tangent.y, -tangent.x, 0.3).cross(tangent);
      side.addScaledVector(tangent, -side.dot(tangent)).normalize();
      across.crossVectors(tangent, side);
      const t = i / last;
      const radius = strand.radius * (1 - 0.96 * Math.pow(t, 1.35)) * T.MathUtils.lerp(0.6, 1, T.MathUtils.smoothstep(t, 0, 0.15));
      // Darker where the hairs crowd together at the root, lighter toward the loose tips.
      const shade = strand.shade * T.MathUtils.lerp(0.72, 1.04, T.MathUtils.smoothstep(t, 0, 0.7));
      const p = strand.points[i];
      for (let j = 0; j < sides; j++) {
        const a = j / sides * Math.PI * 2;
        offset.copy(side).multiplyScalar(Math.cos(a)).addScaledVector(across, Math.sin(a));
        positions.set([p.x + offset.x * radius, p.y + offset.y * radius, p.z + offset.z * radius], v * 3);
        normals.set([offset.x, offset.y, offset.z], v * 3);
        colors.set([shade, shade, shade], v * 3);
        fractions[v] = t;
        seeds[v] = seed;
        roots.set([strand.points[0].x, strand.points[0].y, strand.points[0].z], v * 3);
        spans.set([tangent.x * length, tangent.y * length, tangent.z * length], v * 3);
        if (i < last) {
          const next = v - j + (j + 1) % sides;
          index.push(v, next, v + sides, next, next + sides, v + sides);
        }
        v++;
      }
    }
  }
  return {positions, normals, colors, index: Uint32Array.from(index), fractions, seeds, roots, spans};
}

// One geometry per template, shared by every horse: the sway is done by the vertex shader, so nothing per-horse is baked in.
const hairGeometries = new WeakMap<HairTemplate, T.BufferGeometry>();
function hairGeometry(template: HairTemplate) {
  const shared = hairGeometries.get(template);
  if (shared) return shared;
  const geometry = new T.BufferGeometry();
  hairGeometries.set(template, geometry);
  geometry.setAttribute('position', new T.BufferAttribute(template.positions, 3));
  geometry.setAttribute('normal', new T.BufferAttribute(template.normals, 3));
  geometry.setAttribute('color', new T.BufferAttribute(template.colors, 3));
  geometry.setAttribute('hairFrac', new T.BufferAttribute(template.fractions, 1));
  geometry.setAttribute('hairSeed', new T.BufferAttribute(template.seeds, 1));
  geometry.setAttribute('hairRoot', new T.BufferAttribute(template.roots, 3));
  geometry.setAttribute('hairSpan', new T.BufferAttribute(template.spans, 3));
  geometry.setIndex(new T.BufferAttribute(template.index, 1));
  return geometry;
}

/**
 * Grow one hair from its root: it leaves in `direction`, bends under gravity, and is pushed back out of
 * `solid` (the stuffed body) so it lies on the surface instead of passing through it.
 */
function growStrand(
  root: T.Vector3, direction: T.Vector3, length: number, segments: number,
  shape: {gravity: T.Vector3; droop: number; solid: Solid; clearance: number; wave: number; random: () => number},
) {
  const {gravity, droop, solid, clearance, wave, random} = shape;
  const points = [root.clone()];
  const p = root.clone(), v = direction.clone().normalize(), previous = new T.Vector3(), normal = new T.Vector3();
  const phase = random() * Math.PI * 2, frequency = 0.7 + random() * 0.9;
  const waveAxis = new T.Vector3(random() - 0.5, random() - 0.5, random() - 0.5).normalize();
  const e = 0.01;
  for (let i = 1; i <= segments; i++) {
    previous.copy(p);
    v.addScaledVector(gravity, droop).addScaledVector(waveAxis, wave * Math.sin(phase + i * frequency)).normalize();
    p.addScaledVector(v, length / segments);
    const gap = clearance * Math.min(1, i / 2);
    let touched = false;
    for (let pass = 0; pass < 2; pass++) {
      const d = solid(p.x, p.y, p.z);
      if (d >= gap) break;
      normal.set(
        solid(p.x + e, p.y, p.z) - solid(p.x - e, p.y, p.z),
        solid(p.x, p.y + e, p.z) - solid(p.x, p.y - e, p.z),
        solid(p.x, p.y, p.z + e) - solid(p.x, p.y, p.z - e),
      );
      if (normal.lengthSq() === 0) break;
      p.addScaledVector(normal.normalize(), gap - d);
      touched = true;
    }
    if (touched) v.copy(p).sub(previous).normalize();
    points.push(p.clone());
  }
  return points;
}

const maneTemplates = new Map<string, HairTemplate>();
/**
 * Outline of the mane as the user drew it, in body units: seen from the side, the range of x at each height
 * (on the centre plane); seen from behind, the range of z. The hair fills the volume inside both outlines.
 */
const MANE_SIDE: [number, number, number][] = [
  [3.1, 0.24, 0.58], [3.04, 0.12, 0.63], [2.95, 0.04, 0.63], [2.9, -0.03, 0.62], [2.8, -0.09, 0.6],
  [2.7, -0.13, 0.62], [2.6, -0.16, 0.6], [2.5, -0.17, 0.52], [2.4, -0.2, 0.46], [2.3, -0.25, 0.41],
  [2.2, -0.34, 0.35], [2.1, -0.5, 0.27], [2.02, -0.52, 0.12],
];
const MANE_BACK: [number, number, number][] = [
  [3.12, -0.08, 0.12], [3.07, -0.22, 0.26], [3.01, -0.28, 0.32], [2.95, -0.33, 0.37], [2.65, -0.33, 0.37],
  [2.45, -0.31, 0.35], [2.35, -0.28, 0.32], [2.25, -0.24, 0.28], [2.19, -0.2, 0.24], [2.13, -0.12, 0.16], [2.03, -0.03, 0.07],
];
/**
 * How far hair may stray past the drawn outline: a little front-to-back, and further sideways where it lies on the
 * side of the head and neck. The side drawing reaches down the neck further than the rear drawing is wide; 0.2 is the
 * measured best balance between the two.
 */
const MANE_SPILL = 0.05, MANE_SIDE_SPILL = 0.2;
function outlineSpan(table: [number, number, number][], y: number): [number, number] | null {
  if (y > table[0][0] || y < table[table.length - 1][0]) return null;
  for (let i = 0; i + 1 < table.length; i++) {
    const [ya, a0, a1] = table[i], [yb, b0, b1] = table[i + 1];
    if (y <= ya && y >= yb) {
      const t = (ya - y) / (ya - yb);
      return [T.MathUtils.lerp(a0, b0, t), T.MathUtils.lerp(a1, b1, t)];
    }
  }
  return null;
}

/** The mane, in body coordinates: locks of hair rising from the crest and swept back, from the poll to the withers. */
export function maneGeometry(settings: HeadSettings, menko: boolean, model: HorseModel | null = null) {
  const cacheKey = JSON.stringify(settings) + menko + HAIR_TEMPLATE_VERSION + (model ? 'B' : '');
  let template = maneTemplates.get(cacheKey);
  if (!template) {
    const {headWidth} = settings;
    // Taller or shorter about the crest, with the drawn outline at the saved setting.
    const stretch = 1 + (SAVED_HEAD.maneHeight - settings.maneHeight) * 0.3;
    const base = 2.0;
    const side = (y: number) => outlineSpan(MANE_SIDE, base + (y - base) / stretch);
    const back = (y: number) => outlineSpan(MANE_BACK, base + (y - base) / stretch);
    const top = base + (MANE_SIDE[0][0] - base) * stretch;
    const inside = (p: T.Vector3, tolerance = 0, sideways = tolerance) => {
      const sx = side(p.y), bz = back(p.y);
      return !!sx && !!bz && p.x >= sx[0] - tolerance && p.x <= sx[1] + tolerance && p.z >= bz[0] - sideways && p.z <= bz[1] + sideways;
    };
    const skin: Solid = (x, y, z) => menko
      ? Math.min(bodyDistance(x, y, z, settings), hoodDistance(x, y, z, settings))
      : bodyDistance(x, y, z, settings);
    // The ears, as thin ellipsoids, so the hair parts around them instead of passing through.
    const ear = (x: number, y: number, z: number) => {
      const hx = (x - 0.67) / 1.18, hy = (y - 1.91) / 1.18, hz = z / 1.18;
      const s = hz < 0 ? -1 : 1, a = -s * 0.2;
      const ly = hy - 0.58, lz = hz - s * 0.3 * headWidth;
      const ry = ly * Math.cos(a) - lz * Math.sin(a), rz = ly * Math.sin(a) + lz * Math.cos(a);
      return (Math.hypot((hx + 0.06) / 0.07, (ry - 0.33) / 0.36, rz / 0.17) - 1) * 0.07 * 1.18;
    };
    const solid: Solid = (x, y, z) => Math.min(skin(x, y, z), ear(x, y, z));
    const gradient = (f: Solid, p: T.Vector3) => {
      const e = 0.01;
      return new T.Vector3(
        f(p.x + e, p.y, p.z) - f(p.x - e, p.y, p.z),
        f(p.x, p.y + e, p.z) - f(p.x, p.y - e, p.z),
        f(p.x, p.y, p.z + e) - f(p.x, p.y, p.z - e),
      ).normalize();
    };
    const normalAt = (p: T.Vector3) => gradient(skin, p);
    // Hair that meets the head or neck lies on it rather than passing through.
    const pushOut = (p: T.Vector3, clearance: number) => {
      for (let pass = 0; pass < 4; pass++) {
        const d = solid(p.x, p.y, p.z);
        if (d >= clearance) return;
        p.addScaledVector(gradient(solid, p), clearance - d);
      }
    };
    const surfaceBelow = (x: number, z: number) => {
      let lo = 1, hi = top + 0.3;
      if (skin(x, hi, z) < 0 || skin(x, lo, z) > 0) return null;
      for (let k = 0; k < 22; k++) {
        const y = (lo + hi) / 2;
        if (skin(x, y, z) < 0) lo = y; else hi = y;
      }
      return new T.Vector3(x, (lo + hi) / 2, z);
    };
    let seed = 9157;
    const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
    const strands: Strand[] = [];
    const steps = 16, perLock = 40;
    const backward = new T.Vector3(-1, 0, 0), sideways = new T.Vector3(0, 0, 1);
    /**
     * One guide hair per lock. It leaves the crest along the skin's normal, sweeps back toward the tail and fans a
     * little to one side, and ends where it meets the drawn outline, so the tips of the locks trace that outline.
     */
    const growGuide = (root: T.Vector3, lean: number, fan: number, curl: number, drape: boolean) => {
      const normal = normalAt(root);
      const v = drape
        ? normal.clone().multiplyScalar(0.35).addScaledVector(backward, 0.4).addScaledVector(sideways, fan < 0 ? -1 : 1).normalize()
        : normal.clone().addScaledVector(backward, lean).addScaledVector(sideways, fan).normalize();
      // Standing locks curl gently backward at the tip; draped ones fall down the side of the neck.
      const bend = drape ? new T.Vector3(-0.25, -1, 0).multiplyScalar(0.22) : new T.Vector3(-0.8, -0.45, 0).multiplyScalar(curl);
      const step = (drape ? 0.45 : 0.8) / steps;
      const points = [root.clone()], p = root.clone();
      for (let i = 1; i <= steps; i++) {
        v.add(bend);
        if (!drape) v.z *= 0.97;
        p.addScaledVector(v.normalize(), step);
        pushOut(p, 0.012);
        if (!drape) {
          // Slide along the side of the outline rather than stopping there: the lock keeps its length.
          const bz = back(p.y);
          if (bz) p.z = T.MathUtils.clamp(p.z, bz[0], bz[1]);
        }
        if (!inside(p, drape ? MANE_SPILL : 0.012, drape ? MANE_SIDE_SPILL : 0.012)) break;
        points.push(p.clone());
      }
      return points;
    };
    // The crest climbs steeply from the withers to the poll: space the roots evenly along it, not along x.
    const crestX: number[] = [], crestLength: number[] = [];
    for (let i = 0, previous: T.Vector3 | null = null, total = 0; i <= 110; i++) {
      const at = surfaceBelow(-0.5 + i * 0.01, 0);
      if (!at) continue;
      if (previous) total += at.distanceTo(previous);
      previous = at;
      crestX.push(at.x); crestLength.push(total);
    }
    const crestAt = (u: number) => {
      const target = u * crestLength[crestLength.length - 1];
      let i = 1;
      while (i < crestLength.length - 1 && crestLength[i] < target) i++;
      return T.MathUtils.mapLinear(target, crestLength[i - 1], crestLength[i], crestX[i - 1], crestX[i]);
    };
    // Hairs scattered around one guide: each starts a little apart from the root and gathers toward the guide.
    const scatter = (root: T.Vector3, guide: T.Vector3[], locks: number) => {
      const phase = random() * Math.PI * 2, twist = (random() - 0.5) * 2.4;
      const shade = 0.9 + random() * 0.22;
      for (let n = 0; n < locks; n++) {
        // Each hair starts a little apart from the guide and gathers toward it, so the lock tapers to a tip.
        const angle = random() * Math.PI * 2, r = 0.055 * Math.sqrt(random());
        const at = surfaceBelow(root.x + Math.cos(angle) * r, root.z + Math.sin(angle) * r);
        if (!at) continue;
        const offset = at.sub(root);
        const reach = 0.62 + 0.38 * Math.pow(random(), 0.6);
        const last = Math.max(3, Math.round((guide.length - 1) * reach));
        const frizz = 0.002 + random() * 0.004, wave = random() * Math.PI * 2;
        const points: T.Vector3[] = [];
        for (let i = 0; i <= last; i++) {
          const t = i / (guide.length - 1);
          const gather = T.MathUtils.lerp(1, 0.5, Math.pow(t, 0.8));
          // The lock turns slightly about its own axis as it rises.
          const c = Math.cos(twist * t), s = Math.sin(twist * t);
          const point = guide[i].clone().add(new T.Vector3(
            (offset.x * c - offset.z * s) * gather,
            offset.y * (1 - t),
            (offset.x * s + offset.z * c) * gather,
          ));
          const ripple = Math.sin(t * 9 + phase + wave * 0.3) * frizz * t;
          point.x += ripple;
          point.z += Math.cos(t * 7 + wave) * frizz * t;
          if (i > 0) pushOut(point, 0.008);
          points.push(point);
        }
        strands.push({points, radius: 0.0016 + random() * 0.001, shade: shade * (0.94 + random() * 0.12)});
      }
    };
    const guides = model ? (menko ? model.hair.maneGuidesMenko : model.hair.maneGuides) : null;
    if (guides) {
      // Guides modelled in Blender: the same lock-by-lock scattering around them, the crest set by where the roots were put.
      const locks = Math.max(1, Math.round(9000 / guides.length));
      for (const modelled of guides) {
        const guide = modelled.map(point => point.clone());
        for (const point of guide) point.y = base + (point.y - base) * stretch;
        scatter(guide[0].clone(), guide, locks);
      }
    } else     for (let tries = 0; strands.length < 9000 && tries < 6000; tries++) {
      // Roots along the sewn crest line, which widens into a patch between the ears.
      const x = crestAt(random());
      const poll = T.MathUtils.smoothstep(x, 0.15, 0.5);
      const halfWidth = T.MathUtils.lerp(0.15, 0.2, poll);
      const across = random() * 2 - 1;
      const surface = surfaceBelow(x, across * halfWidth);
      if (!surface || !inside(surface, 0.03)) continue;
      const root = surface.addScaledVector(normalAt(surface), -0.01);
      const drape = x > 0.05 && Math.abs(across) > 0.6 && random() < 0.3;
      // Hair fans away from the centre line in proportion to how far out it is rooted, so no two locks cross;
      // further at the poll, where the outline is widest.
      const fan = (across + (random() - 0.5) * 0.3) * T.MathUtils.lerp(0.9, 0.7, poll);
      // Upright at the poll to reach the top of the outline; swept further back down the neck.
      const sweep = T.MathUtils.lerp(0.35 + random() * 0.9, random() * 0.55, poll);
      const curl = T.MathUtils.lerp(0.05, 0.008, poll) * (0.6 + random() * 0.8);
      let guide: T.Vector3[] = [];
      for (let attempt = 0; attempt < 5 && guide.length < 6; attempt++) {
        // Try the full backward sweep first; near the back edge of the outline only upright locks have room.
        guide = growGuide(root, sweep * (1 - attempt / 5), fan, curl, drape);
      }
      if (guide.length < 4) continue;
      scatter(root, guide, perLock);
    }
    template = strandTemplate(strands);
    if (maneTemplates.size >= 8) maneTemplates.delete(maneTemplates.keys().next().value!);
    maneTemplates.set(cacheKey, template);
  }
  return hairGeometry(template);
}

export const TAIL_ROOT: Point = [-1.22, 1.38, 0];
const tailTemplates = new Map<string, HairTemplate>();
/** The tail, in the tail group's coordinates: long hairs that leave the dock, arch, and hang clear of the hindquarters. */
export function tailGeometry(settings: HeadSettings, model: HorseModel | null = null) {
  const cacheKey = JSON.stringify(settings) + HAIR_TEMPLATE_VERSION + (model ? 'B' : '');
  let template = tailTemplates.get(cacheKey);
  if (!template) {
    const solid: Solid = (x, y, z) => bodyDistance(x + TAIL_ROOT[0], y + TAIL_ROOT[1], z + TAIL_ROOT[2], settings, false);
    let seed = 2203;
    const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
    const gravity = new T.Vector3(-0.04, -1, 0).normalize();
    const strands: Strand[] = [];
    // One curved centre line keeps the long hairs together at the tip.
    // The Blender model's spine (in the horse frame) replaces the grown one; the hairs wrap around either.
    const spine = model
      ? model.hair.tailSpine.map(point => point.clone().sub(new T.Vector3(...TAIL_ROOT)))
      : growStrand(new T.Vector3(-0.15, 0, 0), new T.Vector3(-1, 0.4, 0), 1.5, 36,
        {gravity, droop: 0.085, solid, clearance: 0.12, wave: 0, random});
    for (let n = 0; n < 1500; n++) {
      const angle = random() * Math.PI * 2, spread = Math.sqrt(random());
      // Outer hairs finish earlier; only a few central hairs reach the very end.
      const reach = 0.52 + 0.48 * Math.pow(1 - spread, 0.7);
      const points: T.Vector3[] = [];
      for (let i = 0; i <= 18; i++) {
        const t = i / 18 * reach, sample = t * (spine.length - 1);
        const k = Math.min(Math.floor(sample), spine.length - 2);
        const center = spine[k].clone().lerp(spine[k + 1], sample - k);
        const tangent = spine[k + 1].clone().sub(spine[k]).normalize();
        const across = new T.Vector3(-tangent.y, tangent.x, 0);
        // A narrow dock opens into a full middle, then closes to a tapered tip.
        const envelope = 0.065 * (1 - t) + 0.25 * Math.pow(Math.sin(Math.PI * t), 1.1);
        const radius = spread * envelope;
        center.addScaledVector(across, Math.cos(angle) * radius);
        center.z += Math.sin(angle) * radius;
        points.push(center);
      }
      strands.push({
        points,
        radius: 0.00175 + random() * 0.001,
        shade: 0.86 + random() * 0.3,
      });
    }
    template = strandTemplate(strands);
    if (tailTemplates.size >= 8) tailTemplates.delete(tailTemplates.keys().next().value!);
    tailTemplates.set(cacheKey, template);
  }
  return hairGeometry(template);
}

export type HairUniforms = {
  hairPhase: {value: number}; hairAmount: {value: number}; hairKick: {value: number}; hairWind: {value: number}; hairHead: {value: number};
  hairToBody: {value: T.Matrix4}; hairFromBody: {value: T.Matrix4};
};
const hairUniforms = (): HairUniforms => ({
  hairPhase: {value: 0}, hairAmount: {value: 0}, hairKick: {value: 0}, hairWind: {value: 0}, hairHead: {value: 0},
  hairToBody: {value: new T.Matrix4()}, hairFromBody: {value: new T.Matrix4()},
});

/**
 * Sway tuning, one set per kind of hair. Displacements are in units of the hair's own length (times fraction^2), so
 * `wind` 0.35 leans the tip of a mane hair back by about a third of its length.
 * natural/drop: how fast a hair swings by itself (relative to the stride) at the root and how much slower toward the tip;
 * bounce: how much of the body's vertical shake it picks up; wind/lift: streaming back and up; side/sideRate: sideways
 * sway and its rate in cycles per stride; flutter: the fine 2x/3x ripple; travel: radians of phase lag from root to tip.
 */
const HAIR_TUNING = {
  mane: {natural: 3.4, drop: 1.5, bounce: 1.0, wind: 0.35, lift: 0.12, side: 0.05, sideRate: 1, flutter: 0.06, travel: 0.9},
  tail: {natural: 3.0, drop: 1.4, bounce: 1.7, wind: 0.55, lift: 0.06, side: 0.3, sideRate: 0.5, flutter: 0.08, travel: 1.3},
};
// Hair never passes through the body: ellipsoids just inside the stuffed shell (centre, radii), in body coordinates.
// Checked numerically against bodyDistance: every point of each lies at least 0.02 inside the shell.
const HAIR_BARREL = {center: [-0.15, 1.22, 0], radii: [1.19, 0.84, 0.77]};
const HAIR_RUMP = {center: [-0.7, 1.2, 0], radii: [0.6, 0.75, 0.65]};
// The neck: a tapered capsule from `from` to `to`, flattened sideways by `width` like the chest it is built from.
const HAIR_NECK = {from: [0.55, 1.25], to: [0.93, 1.9], radii: [0.54, 0.46], width: 0.92};
const glsl = (v: number[]) => `vec${v.length}(${v.map(n => n.toFixed(3)).join(', ')})`;

/**
 * Vertex-shader sway for mane and tail. Everything is a pure function of the stride phase, so it repeats exactly
 * when paused, seeked or recorded. Per hair: the root is fixed, the offset grows with the square of the root-to-tip
 * fraction, a wave runs toward the tip, and a seed gives it its own phase, stiffness and amplitude.
 * Work is done in body coordinates (the meshes pass matrices to and from them), so wind, the body's shake and the
 * collision ellipsoids are written once, whatever group the hair hangs from.
 */
function hairShader(kind: 'mane' | 'tail', depth: boolean) {
  const k = HAIR_TUNING[kind], f = (n: number) => n.toFixed(3);
  return `
${kind === 'mane' ? '#define HAIR_MANE' : ''}
${depth ? '#define HAIR_DEPTH' : ''}
attribute float hairFrac;
attribute float hairSeed;
attribute vec3 hairRoot;
attribute vec3 hairSpan;
uniform float hairPhase;
uniform float hairAmount;
uniform float hairKick;
uniform float hairWind;
uniform float hairHead;
uniform mat4 hairToBody;
uniform mat4 hairFromBody;

float hairHash(float x) { return fract(sin(x * 91.3458 + 17.17) * 47453.5453); }

// Pull a point out of an ellipsoid along the ray from its centre.
vec3 hairOut(vec3 p, vec3 c, vec3 r) {
  vec3 q = (p - c) / r;
  float k = dot(q, q);
  return k < 1.0 ? c + q * (r * inversesqrt(max(k, 1e-4))) : p;
}
vec3 hairCollide(vec3 p) {
  p = hairOut(p, ${glsl(HAIR_BARREL.center)}, ${glsl(HAIR_BARREL.radii)});
  p = hairOut(p, ${glsl(HAIR_RUMP.center)}, ${glsl(HAIR_RUMP.radii)});
  vec3 a = vec3(${HAIR_NECK.from.map(f).join(', ')}, 0.0), ab = vec3(${HAIR_NECK.to.map(f).join(', ')}, 0.0) - a;
  vec3 q = vec3(p.xy, p.z / ${f(HAIR_NECK.width)});
  float t = clamp(dot(q - a, ab) / dot(ab, ab), 0.0, 1.0);
  vec3 c = a + ab * t, v = q - c;
  float radius = mix(${f(HAIR_NECK.radii[0])}, ${f(HAIR_NECK.radii[1])}, t), l = length(v);
  if (l < radius && l > 1e-4) { q = c + v * (radius / l); p = vec3(q.xy, q.z * ${f(HAIR_NECK.width)}); }
  return p;
}

// Hair bobbing against the body's own vertical shake, as a damped oscillator driven by the body's acceleration
// (x'' + 2 zeta w x' + w^2 x = -y''). Solved in closed form per harmonic n of the stride: a hair that is slow
// to respond (low w) lags the body, so the body dropping lifts it late and the body rising drops it late.
float hairBob(float phi, float w, float n, float weight) {
  float a = n * (phi - 5.5292); // the body is highest at stride phase 0.88
  vec2 den = vec2(w * w - n * n, 0.8 * w * n);
  vec2 inv = vec2(den.x, -den.y) / dot(den, den);
  return n * n * weight * (inv.x * cos(a) - inv.y * sin(a));
}

// Where the hair is pushed, in body coordinates, at fraction f.
vec3 hairSway(float f, float len, vec3 along, vec4 r, float lock) {
  float stiff = mix(0.8, 1.3, r.x), gain = mix(0.7, 1.3, r.y);
  // The wave reaches the tip later than the root; each hair (and each lock of them) is a little out of step.
  float phi = 6.2831853 * hairPhase - ${f(k.travel)} * f - (lock + r.z) * 0.35;
  float w = (${f(k.natural)} - ${f(k.drop)} * f) * stiff;
  float bob = hairBob(phi, w, 1.0, 1.0) + hairBob(phi, w, 2.0, 0.3);
  vec3 d = vec3(0.0);
  d.y = bob * ${f(k.bounce)} * gain * (1.0 + 0.4 * hairKick) * hairAmount;
  d.x = -hairWind * ${f(k.wind)} * (0.8 + 0.4 * r.w);
  d.y += hairWind * ${f(k.lift)};
  d.z = hairAmount * ${f(k.side)} * gain * sin(${f(k.sideRate)} * phi + 6.2831853 * r.y);
  float flutter = 0.6 * sin(2.0 * phi + 6.2831853 * r.z) + 0.4 * sin(3.0 * phi + 6.2831853 * r.w);
  d.yz += ${f(k.flutter)} * hairAmount * vec2(flutter, 0.5 * sin(3.0 * phi + 9.0 * r.x) + 0.5 * cos(2.0 * phi + 3.0 * r.y));
  d *= f * f * len;
  // A hair bends rather than stretches: nearly all of the push along its own length is dropped.
  return d - 0.9 * along * dot(along, d);
}

// A hair keeps its length: the push swings the point about the hair's root instead of dragging it away, so a hard
// wind lays the tail out behind the horse rather than stretching it.
vec3 hairBend(vec3 base, vec3 span, float f, float len, vec3 d) {
  vec3 rel = span * f + d;
  float l = length(rel);
  return base - span * f + (l > 1e-5 ? rel * (f * len / l) : rel);
}

vec3 hairTurn(vec3 p, float a) {
  float c = cos(a), s = sin(a);
  return vec3(c * p.x - s * p.y, s * p.x + c * p.y, p.z);
}

void hairDeform(out vec3 outPosition, out vec3 outNormal) {
  mat3 toBody = mat3(hairToBody);
  vec3 base = (hairToBody * vec4(position, 1.0)).xyz, span = toBody * hairSpan, n0 = toBody * normal;
#ifdef HAIR_MANE
  // The mane rides the neck, not the head: only the hair at the poll turns with the head.
  float turn = hairHead * smoothstep(${f(HEAD_BLEND[0])}, ${f(HEAD_BLEND[1])}, dot(hairRoot.xy - vec2(${HEAD_PIVOT.map(f).join(', ')}), vec2(${HEAD_AXIS.map(f).join(', ')})));
  vec3 pivot = vec3(${HEAD_PIVOT.map(f).join(', ')}, 0.0);
  base = pivot + hairTurn(base - pivot, turn); span = hairTurn(span, turn); n0 = hairTurn(n0, turn);
#endif
  float len = length(span);
  vec3 along = span / max(len, 1e-5);
  vec4 r = vec4(hairHash(hairSeed), hairHash(hairSeed + 0.37), hairHash(hairSeed + 0.71), hairHash(hairSeed + 0.13));
  float lock = dot(hairRoot, vec3(4.0, 2.5, 7.0));
  // Collision is faded in with the motion, so the standing pose is exactly the authored hair.
  float solid = smoothstep(0.0, 0.15, hairAmount);
  vec3 p0 = hairBend(base, span, hairFrac, len, hairSway(hairFrac, len, along, r, lock));
  p0 = mix(p0, hairCollide(p0), solid);
  outPosition = (hairFromBody * vec4(p0, 1.0)).xyz;
#ifdef HAIR_DEPTH
  outNormal = vec3(0.0);
#else
  // Normals follow the bend: turn them by the rotation that carries the hair's rest direction to its bent one.
  float e = 0.06;
  vec3 p1 = hairBend(base + span * e, span, hairFrac + e, len, hairSway(hairFrac + e, len, along, r, lock));
  p1 = mix(p1, hairCollide(p1), solid);
  vec3 b = normalize(p1 - p0), v = cross(along, b);
  float c = dot(along, b);
  vec3 n = n0 * c + cross(v, n0) + v * (dot(v, n0) / max(1.0 + c, 0.1));
  outNormal = normalize(mat3(hairFromBody) * n);
#endif
}`;
}

/** Mane and tail share one look but each gets its own material (so its own uniforms) and a matching shadow material. */
export function hairMaterials(kind: 'mane' | 'tail') {
  const uniforms = hairUniforms();
  const material = new T.MeshPhysicalMaterial({color: '#2f2b2d', vertexColors: true, roughness: 0.82, metalness: 0, sheen: 0.85, sheenRoughness: 0.72, sheenColor: '#605650', specularIntensity: 0.35});
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\n${hairShader(kind, false)}`)
      .replace('#include <beginnormal_vertex>', 'vec3 hairPosition, objectNormal;\nhairDeform(hairPosition, objectNormal);')
      .replace('#include <begin_vertex>', 'vec3 transformed = hairPosition;');
  };
  material.customProgramCacheKey = () => `hair-${kind}`;
  // The sun's shadow map draws the hair with this, so the shadow sways exactly as the hair does.
  const depth = new T.MeshDepthMaterial({depthPacking: T.RGBADepthPacking});
  depth.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\n${hairShader(kind, true)}`)
      .replace('#include <begin_vertex>', 'vec3 hairNormal, transformed;\nhairDeform(transformed, hairNormal);');
  };
  depth.customProgramCacheKey = () => `hair-${kind}-depth`;
  return {uniforms, material, depth};
}

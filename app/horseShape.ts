import * as T from 'three';
import {MarchingCubes} from 'three/addons/objects/MarchingCubes.js';
import type {PlushOptions} from './plushHorse';

// The cloth shell of the plush horse: the signed-distance body, head and hood, and the geometry built from them.

export type Point = [number, number, number];
// STRIDE_LENGTH (race metres per stride) lives in closingKick.ts, next to the cadence that is integrated over it.

export const DEFAULT_LEG_WIDTH = 0.8;
export type HeadSettings = {
  headWidth: number; noseSize: number; noseTaper: number; foreheadSlope: number;
  faceBlend: number; chestSlope: number; noseColor: number; eyeScale: number; maneHeight: number;
};
export const PREVIOUS_HEAD: HeadSettings = {headWidth: 1, noseSize: 0, noseTaper: 0, foreheadSlope: 0, faceBlend: 0, chestSlope: 0, noseColor: 0, eyeScale: 0, maneHeight: 0};
export const CURRENT_HEAD: HeadSettings = {headWidth: 0.8, noseSize: 1, noseTaper: 1, foreheadSlope: 1, faceBlend: 1, chestSlope: 1, noseColor: 1, eyeScale: 1, maneHeight: 1};
/** The head the user picked with the preview sliders; used everywhere by default. */
export const SAVED_HEAD: HeadSettings = {headWidth: 0.95, noseSize: 0.25, noseTaper: 0.5, foreheadSlope: 0.15, faceBlend: 0.15, chestSlope: 0.25, noseColor: 0.5, eyeScale: 0, maneHeight: 0.3};
export function normalizeHead(options: PlushOptions = {}): HeadSettings {
  const settings = {...SAVED_HEAD};
  for (const key of Object.keys(settings) as (keyof HeadSettings)[]) {
    const value = options[key];
    if (typeof value === 'number' && Number.isFinite(value)) settings[key] = T.MathUtils.clamp(value, key === 'headWidth' ? 0.6 : 0, 1);
  }
  return settings;
}
function smoothUnion(a: number, b: number, k: number) {
  if (k <= 0) return Math.min(a, b);
  const h = Math.max(k - Math.abs(a - b), 0) / k;
  return Math.min(a, b) - h * h * k * 0.25;
}

/** The head alone (forehead + muzzle), in body units. */
function faceDistance(px: number, py: number, pz: number, settings: HeadSettings) {
  const {headWidth} = settings;
  const power = 2 / 0.82;
  // A tapered continuous volume replaces the separate forehead and muzzle balls.
  const hx = (px - 0.67) / 1.18;
  const hy = (py - 1.91) / 1.18;
  const hz = pz / (1.18 * headWidth);
  const rounded = (x: number, y: number, z: number, sx: number, sy: number, sz: number) =>
    (Math.pow(Math.pow(Math.abs(x / sx), power) + Math.pow(Math.abs(y / sy), power) + Math.pow(Math.abs(z / sz), power), 1 / power) - 1) * Math.min(sx, sy, sz);
  const oldForehead = rounded(hx - 0.24, hy - 0.15, hz, 0.72, 0.68, 0.61);
  const t = T.MathUtils.clamp((hx + (hy - 0.15) * -0.33) / 1.1089, 0, 1);
  const slopedForehead = Math.hypot(hx - t, hy - (0.15 - 0.33 * t), hz) - (0.59 - 0.32 * t);
  const forehead = T.MathUtils.lerp(oldForehead, slopedForehead, settings.foreheadSlope);
  const nx = hx - 0.79, ny = hy + 0.24;
  const rotatedX = nx * Math.cos(0.13) - ny * Math.sin(0.13);
  const rotatedY = nx * Math.sin(0.13) + ny * Math.cos(0.13);
  const taper = 1 - settings.noseTaper * 0.4 * T.MathUtils.smoothstep(hx, 0.5, 1.35);
  const nose = rounded(rotatedX, rotatedY, hz / taper,
    T.MathUtils.lerp(0.59, 0.44, settings.noseSize), T.MathUtils.lerp(0.47, 0.3, settings.noseSize), T.MathUtils.lerp(0.59, 0.4, settings.noseSize));
  return smoothUnion(forehead, nose, 0.2 * settings.faceBlend) * 1.18 * headWidth;
}

export function bodyDistance(px: number, py: number, pz: number, settings: HeadSettings, includeHead = true) {
  const {headWidth} = settings;
  const blend = (a: number, b: number) => {
    const smoothing = 0.32 * T.MathUtils.smoothstep(py, 0.22, 0.65);
    if (smoothing === 0) return Math.min(a, b);
    const h = Math.max(smoothing - Math.abs(a - b), 0) / smoothing;
    return Math.min(a, b) - h * h * smoothing * 0.25;
  };
  const power = 2 / 0.82;
  const d = (Math.pow(Math.pow(Math.abs((px + 0.15) / 1.22), power) + Math.pow(Math.abs((py - 1.22) / 0.87), power) + Math.pow(Math.abs(pz / 0.8), power), 1 / power) - 1) * 0.8;
  let feetDistance = Infinity;
  for (const lx of [-0.82, 0.64]) for (const lz of [-0.43, 0.43]) {
    // Circular cross-section, with softly rounded ends. The whole upper end
    // merges inside the belly rather than leaving a shoulder outside its outline.
    const bevel = 0.06;
    const radial = Math.hypot(px - lx, pz - lz) - (0.35 * DEFAULT_LEG_WIDTH - bevel);
    const vertical = Math.abs(py - 0.59) - (0.59 - bevel);
    const foot = Math.hypot(Math.max(radial, 0), Math.max(vertical, 0)) + Math.min(Math.max(radial, vertical), 0) - bevel;
    feetDistance = Math.min(feetDistance, foot);
  }
  const body = blend(d, feetDistance);
  if (!includeHead) return body;
  const face = faceDistance(px, py, pz, settings);
  const lean = T.MathUtils.clamp(((px - 0.55) * 0.38 + (py - 1.25) * 0.65) / 0.5669, 0, 1);
  const chest = (Math.hypot(px - (0.55 + 0.38 * lean), py - (1.25 + 0.65 * lean), pz / headWidth) - (0.57 - 0.08 * lean)) * headWidth;
  const base = smoothUnion(body, face, 0.32 * settings.faceBlend);
  const joined = blend(blend(body, chest), face);
  return T.MathUtils.lerp(base, joined, settings.chestSlope);
}

const HOOD_THICKNESS = 0.035;
// Felt colours a menko comes in; each horse wears the one its name picks, in every race.
export const MENKO_COLORS = ['#327ca6', '#b8343c', '#2f7d52', '#d9a62e', '#6a4a9c', '#d0688f', '#23396f', '#d9712c', '#2a2b30', '#e9e4d6', '#3aa39a', '#8c2f55'];
const smoothMax = (a: number, b: number, k: number) => -smoothUnion(-a, -b, k);
/**
 * Menko (racing hood) as a solid of felt: the shell grown by the cloth thickness, cut to the hood's outline,
 * with eye holes. The part inside the head is hidden, so only the outer cloth and its rounded rim show.
 */
export function hoodDistance(px: number, py: number, pz: number, settings: HeadSettings) {
  const ux = (px - 0.67) / 1.18, uy = (py - 1.91) / 1.18;
  const k = 0.035;
  // Outline in head coordinates. Front edge: the head/nose border the user traced, from below the eye
  // up to the nose bridge; on the bridge it stops under the noseband so the strap hides the rim.
  const border = ((ux - 0.5) - (uy + 0.39) * 0.76) / Math.hypot(1, 0.76);
  const noseband = ((ux - 0.778) - (uy + 0.15) * 0.34) / Math.hypot(1, 0.34);
  const front = smoothMax(border, noseband, k);
  const below = -0.42 - uy;
  const behind = -0.5 - ux;
  const outline = smoothMax(smoothMax(front, below, k), behind, k) * 1.18;
  const eyeX = T.MathUtils.lerp(0.47, 0.36, settings.eyeScale);
  const eyeY = T.MathUtils.lerp(0.26, 0.25, settings.eyeScale);
  const eyeR = 0.13 * T.MathUtils.lerp(1.24, 1, settings.eyeScale) + 0.035;
  const eyeHole = (Math.hypot((ux - eyeX) / 1.05, uy - eyeY) - eyeR) * 1.18;
  // Follow the real shell (so the cloth never dives into the body), but only where the head is:
  // the rim ends where the shell drifts away from the head volume toward the torso.
  const headOnly = faceDistance(px, py, pz, settings) - 0.07;
  const cloth = bodyDistance(px, py, pz, settings) - HOOD_THICKNESS;
  return smoothMax(smoothMax(smoothMax(cloth, outline, k * 1.18), headOnly, k * 1.18), -eyeHole, k * 1.18);
}

const hoodTemplates = new Map<string, {positions: Float32Array; normals: Float32Array}>();
export function hoodGeometry(settings: HeadSettings) {
  const cacheKey = JSON.stringify(settings);
  let template = hoodTemplates.get(cacheKey);
  if (!template) {
    // A finer grid than the body, only around the head, so the cloth rim stays crisp.
    const resolution = 84, size = 2.2, cx = 1.05, cy = 2.1;
    const material = new T.MeshBasicMaterial();
    const field = new MarchingCubes(resolution, material, false, false, 80000);
    field.isolation = 0;
    for (let z = 0; z < resolution; z++) for (let y = 0; y < resolution; y++) for (let x = 0; x < resolution; x++) {
      const px = (x / resolution - 0.5) * size + cx;
      const py = (y / resolution - 0.5) * size + cy;
      const pz = (z / resolution - 0.5) * size;
      field.field[x + resolution * (y + resolution * z)] = -hoodDistance(px, py, pz, settings);
    }
    field.update();
    const count = field.geometry.drawRange.count;
    const positions = new Float32Array(field.geometry.attributes.position.array.slice(0, count * 3));
    for (let i = 0; i < positions.length; i += 3) {
      positions[i] = positions[i] * size / 2 + cx;
      positions[i + 1] = positions[i + 1] * size / 2 + cy;
      positions[i + 2] *= size / 2;
    }
    template = {positions, normals: new Float32Array(field.geometry.attributes.normal.array.slice(0, count * 3))};
    if (hoodTemplates.size >= 8) hoodTemplates.delete(hoodTemplates.keys().next().value!);
    hoodTemplates.set(cacheKey, template);
    field.geometry.dispose();
    material.dispose();
  }
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('position', new T.BufferAttribute(template.positions.slice(), 3));
  geometry.setAttribute('normal', new T.BufferAttribute(template.normals.slice(), 3));
  const uv = new Float32Array(template.positions.length / 3 * 2);
  for (let i = 0; i < uv.length / 2; i++) {
    uv[i * 2] = template.positions[i * 3] * 0.45 + template.positions[i * 3 + 2] * 0.2;
    uv[i * 2 + 1] = template.positions[i * 3 + 1] * 0.45;
  }
  geometry.setAttribute('uv', new T.BufferAttribute(uv, 2));
  return geometry;
}

// Keep CPU arrays only. Each horse owns a disposable copy of the seamless shell.
const shellTemplates = new Map<string, {positions: Float32Array; normals: Float32Array}>();
export function stuffedBodyGeometry(color: T.Color, settings: HeadSettings) {
  const cacheKey = JSON.stringify(settings);
  let shellTemplate = shellTemplates.get(cacheKey);
  if (!shellTemplate) {
    const resolution = 58;
    const temporaryMaterial = new T.MeshBasicMaterial();
    const field = new MarchingCubes(resolution, temporaryMaterial, false, false, 20000);
    field.isolation = 0;
    for (let z = 0; z < resolution; z++) for (let y = 0; y < resolution; y++) for (let x = 0; x < resolution; x++) {
      const px = (x / resolution - 0.5) * 4.2 + 0.35;
      const py = (y / resolution - 0.5) * 4.2 + 1.5;
      const pz = (z / resolution - 0.5) * 4.2;
      field.field[x + resolution * (y + resolution * z)] = -bodyDistance(px, py, pz, settings);
    }
    field.update();
    const count = field.geometry.drawRange.count;
    const positions = new Float32Array(field.geometry.attributes.position.array.slice(0, count * 3));
    for (let i = 0; i < positions.length; i += 3) {
      positions[i] = positions[i] * 2.1 + 0.35;
      positions[i + 1] = Math.max(0, positions[i + 1] * 2.1 + 1.5);
      positions[i + 2] *= 2.1;
    }
    shellTemplate = {positions, normals: new Float32Array(field.geometry.attributes.normal.array.slice(0, count * 3))};
    if (shellTemplates.size >= 8) shellTemplates.delete(shellTemplates.keys().next().value!);
    shellTemplates.set(cacheKey, shellTemplate);
    field.geometry.dispose();
    temporaryMaterial.dispose();
  }
  return shellGeometry(shellTemplate.positions.slice(), shellTemplate.normals.slice(), color, settings);
}

/** The stuffed shell's attributes (coat, socks and nose colour; planar uv) on a body shell given as positions and normals. */
/** Seams modelled in Blender (blender/seams.py): per vertex, the nearest point on a seam (horse frame) and the arc length there. */
export type SewnLines = {at: Float32Array; along: Float32Array};

/**
 * `occlusionKey`: the model's own position array, under which the crease shading (shellOcclusion) is cached for every horse
 * built from it. Without one (the code-built fallback shell, a dense triangle soup) the shell is left fully open.
 */
export function shellGeometry(positions: Float32Array, normals: Float32Array, color: T.Color, settings: HeadSettings, index?: ArrayLike<number>, sewn?: SewnLines, occlusionKey?: ArrayLike<number>) {
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('occlusion', new T.BufferAttribute(occlusionKey
    ? shellOcclusion(positions, normals, index, occlusionKey).slice()
    : new Float32Array(positions.length / 3).fill(1), 1));
  if (index) geometry.setIndex(Array.from(index));
  const colors = new Float32Array(positions.length);
  const uvs = new Float32Array(positions.length / 3 * 2);
  const sock = new T.Color('#29272a');
  const oldNoseColor = color.clone().lerp(new T.Color('#dac8ae'), 0.28);
  for (let i = 0; i < positions.length / 3; i++) {
    const y = positions[i * 3 + 1];
    // A color change on the same surface: no separate sole or inflated cuff.
    const c = sock.clone().lerp(color, T.MathUtils.smoothstep(y, 0.23, 0.27));
    const noseAmount = T.MathUtils.smoothstep(positions[i * 3], 1.35, 1.65) * T.MathUtils.smoothstep(y, 1.2, 1.5);
    c.lerp(oldNoseColor, noseAmount * (1 - settings.noseColor));
    c.toArray(colors, i * 3);
    uvs[i * 2] = positions[i * 3] * 0.45 + positions[i * 3 + 2] * 0.2;
    uvs[i * 2 + 1] = y * 0.45;
  }
  geometry.setAttribute('position', new T.BufferAttribute(positions, 3));
  geometry.setAttribute('normal', new T.BufferAttribute(normals, 3));
  geometry.setAttribute('color', new T.BufferAttribute(colors, 3));
  geometry.setAttribute('uv', new T.BufferAttribute(uvs, 2));
  if (sewn) {
    geometry.setAttribute('seamAt', new T.BufferAttribute(sewn.at, 3));
    geometry.setAttribute('seamAlong', new T.BufferAttribute(sewn.along, 1));
  }
  return geometry;
}

/**
 * How open each vertex of a closed shell is to the sky around it (1 open, toward 0 deep in a crease): under the belly,
 * where the legs meet the body, round the jaw and behind the ears. A plush in a photo is darkest there, because the
 * soft light from around never reaches in; the sun's shadow map is far too coarse to show it. Computed once per shape
 * (every horse of a race shares the Blender body), treating each vertex as a small disc that shades the others
 * (Bunnell's disc occlusion, two passes so discs in shadow shade less).
 */
const occlusionCache = new WeakMap<ArrayLike<number>, Float32Array>();
function shellOcclusion(positions: Float32Array, normals: Float32Array, index?: ArrayLike<number>, key: ArrayLike<number> = positions) {
  const cached = occlusionCache.get(key);
  if (cached) return cached;
  const n = positions.length / 3;
  const area = new Float32Array(n);
  const triangles = index ? index.length / 3 : n / 3;
  const corner = (t: number, k: number) => index ? index[t * 3 + k] : t * 3 + k;
  const a = new T.Vector3(), b = new T.Vector3(), c = new T.Vector3();
  for (let t = 0; t < triangles; t++) {
    const i0 = corner(t, 0), i1 = corner(t, 1), i2 = corner(t, 2);
    a.fromArray(positions, i0 * 3); b.fromArray(positions, i1 * 3); c.fromArray(positions, i2 * 3);
    const third = b.sub(a).cross(c.sub(a)).length() / 6;
    area[i0] += third; area[i1] += third; area[i2] += third;
  }
  // Emitters: every vertex, or every k-th one with k times the area for dense shells, so the cost stays near 10^8.
  const step = Math.max(1, Math.ceil(n / 9000));
  const emitters: number[] = [];
  for (let j = 0; j < n; j += step) emitters.push(j);
  let open = new Float32Array(n).fill(1);
  for (let pass = 0; pass < 2; pass++) {
    const next = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const px = positions[i * 3], py = positions[i * 3 + 1], pz = positions[i * 3 + 2];
      const nx = normals[i * 3], ny = normals[i * 3 + 1], nz = normals[i * 3 + 2];
      let shade = 0;
      for (const j of emitters) {
        if (j === i) continue;
        const dx = positions[j * 3] - px, dy = positions[j * 3 + 1] - py, dz = positions[j * 3 + 2] - pz;
        const r2 = dx * dx + dy * dy + dz * dz + 1e-6;
        const r = Math.sqrt(r2);
        const facing = (nx * dx + ny * dy + nz * dz) / r;
        if (facing <= 0) continue;
        const back = -(normals[j * 3] * dx + normals[j * 3 + 1] * dy + normals[j * 3 + 2] * dz) / r;
        const disc = area[j] * step;
        shade += (1 - 1 / Math.sqrt(1 + disc / (Math.PI * r2))) * Math.min(1, Math.max(0, back) + 0.25) * Math.min(1, 4 * facing) * open[j];
      }
      next[i] = Math.max(0, 1 - shade);
    }
    open = next;
  }
  occlusionCache.set(key, open);
  return open;
}

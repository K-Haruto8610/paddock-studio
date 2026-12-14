import {cloth} from './courseCloth';
import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import {seeded, tileNoise} from './scenery';
import {photoTextures, type PhotoSet} from './photoTextures';

// Base colours and relief. TrackScene applies the final textile finish in courseFelt.ts.

export function normalFromHeight(height: Float32Array, size: number, strength: number) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d')!;
  const img = g.createImageData(size, size);
  const at = (x: number, y: number) => height[((y + size) % size) * size + ((x + size) % size)];
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const dx = (at(x + 1, y) - at(x - 1, y)) * strength, dy = (at(x, y + 1) - at(x, y - 1)) * strength;
      const k = 1 / Math.hypot(dx, dy, 1);
      const i = (y * size + x) * 4;
      img.data[i] = (-dx * k * 0.5 + 0.5) * 255;
      // Canvas rows run downwards while v runs upwards.
      img.data[i + 1] = (dy * k * 0.5 + 0.5) * 255;
      img.data[i + 2] = (k * 0.5 + 0.5) * 255;
      img.data[i + 3] = 255;
    }
  g.putImageData(img, 0, 0);
  const tex = new T.CanvasTexture(c);
  tex.wrapS = tex.wrapT = T.RepeatWrapping;
  tex.anisotropy = 8;
  return tex;
}

/** Metres of turf covered by one repeat of the thatch normal map. */
export const TURF_TILE = 1.2;

let thatchBase: T.CanvasTexture | null = null;

/**
 * Normal map of the turf seen from above: the mat of short cut blades and thatch under the standing grass — thousands of
 * short strokes lying every which way, the mown ones mostly along the course (u), a few raised tufts. A copy per use (they
 * share the image), so each surface sets its own repeat.
 */
export function thatchNormalMap(repeatX: number, repeatY: number) {
  if (!thatchBase) {
    const size = 512, rand = seeded(71);
    const c = document.createElement('canvas');
    c.width = c.height = size;
    const g = c.getContext('2d')!;
    g.fillStyle = '#000';
    g.fillRect(0, 0, size, size);
    g.lineCap = 'round';
    // Strokes drawn three times shifted by a tile, so the pattern wraps without a seam.
    const stroke = (x: number, y: number, dx: number, dy: number, width: number, level: number) => {
      g.strokeStyle = `rgba(255,255,255,${level})`;
      g.lineWidth = width;
      for (const ox of [-size, 0, size])
        for (const oy of [-size, 0, size]) {
          g.beginPath();
          g.moveTo(x + ox, y + oy);
          g.lineTo(x + ox + dx, y + oy + dy);
          g.stroke();
        }
    };
    for (let i = 0; i < 14000; i++) {
      const along = rand() < 0.55;
      const angle = along ? (rand() - 0.5) * 0.9 + (rand() < 0.5 ? 0 : Math.PI) : rand() * Math.PI * 2;
      const length = 5 + 16 * rand();
      stroke(rand() * size, rand() * size, Math.cos(angle) * length, Math.sin(angle) * length, 1 + 1.6 * rand(), 0.12 + 0.3 * rand());
    }
    const pixels = g.getImageData(0, 0, size, size).data;
    const n = tileNoise(rand, 24);
    const height = new Float32Array(size * size);
    for (let y = 0; y < size; y++)
      for (let x = 0; x < size; x++) height[y * size + x] = pixels[(y * size + x) * 4] / 255 * 4 + 0.8 * n(x / size, y / size);
    thatchBase = normalFromHeight(height, size, 0.6);
  }
  const tex = thatchBase!.clone();
  tex.needsUpdate = true;
  tex.repeat.set(repeatX, repeatY);
  return tex;
}

/** Adds `change` to a material's own shader changes (onBeforeCompile), with `key` added to its program cache key. */
export function chainShader<M extends T.Material>(material: M, key: string, change: (shader: T.WebGLProgramParametersWithUniforms) => void) {
  const previous = material.onBeforeCompile.bind(material);
  const previousKey = material.customProgramCacheKey.bind(material);
  material.onBeforeCompile = (shader, renderer) => {
    previous(shader, renderer);
    change(shader);
  };
  material.customProgramCacheKey = () => `${previousKey()}|${key}`;
  return material;
}

/**
 * Copies of a scan's maps repeating once per `set.size` metres on a surface whose uv 0..1 spans `spanX` x `spanY` metres
 * (the images are shared, only the repeat differs).
 */
function scanMaps(set: PhotoSet, spanX: number, spanY: number) {
  const copy = (texture: T.Texture) => {
    const c = texture.clone();
    c.repeat.set(spanX / set.size, spanY / set.size);
    return c;
  };
  return {map: copy(set.map), roughnessMap: copy(set.roughnessMap), normalMap: copy(set.normalMap)};
}

/**
 * Lays a scan's colour over a material as detail: the material's own map keeps the colour over metres (mowing stripes,
 * damp patches), the scan adds what a photograph shows within a metre (blades and soil, grains and straw), divided by
 * its own mean so the colour stays the same on average and fades to it in the distance (mipmaps). `saturation` keeps
 * that much of the scan's own hue; `strength` 1 is the scan's full contrast. Read with the normal map's uv (same repeat).
 */
function scanDetail<M extends T.MeshStandardMaterial>(material: M, set: PhotoSet, detail: T.Texture, strength: number, saturation: number) {
  return chainShader(material, `scan-detail-${strength}-${saturation}`, shader => {
    Object.assign(shader.uniforms, {uDetail: {value: detail}, uDetailMean: {value: set.average}});
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform sampler2D uDetail;\nuniform vec3 uDetailMean;')
      .replace('#include <map_fragment>', `#include <map_fragment>
        {
          vec3 detail = texture2D(uDetail, vNormalMapUv).rgb / max(uDetailMean, vec3(1e-3));
          detail = mix(vec3(dot(detail, uDetailMean) / dot(uDetailMean, vec3(1.0))), detail, ${saturation.toFixed(2)});
          diffuseColor.rgb *= mix(vec3(1.0), detail, ${strength.toFixed(2)});
        }`);
  });
}

/**
 * The material of the turf ground under and beyond the standing blades: real grass seen from a few metres — dense green,
 * the colour and mowing stripes carried by `map` (uv 0..1 spans `spanX` x `spanY` metres), and the faint waxy sheen of
 * living leaves (roughness a little under 1), which rain turns to a wet gloss (app/raceWeather.ts). With the scanned
 * grass loaded, its blades and soil are the detail, normals and roughness; otherwise the procedural thatch.
 */
export function turfMaterial(map: T.Texture | null, spanX: number, spanY: number, lift = 0, color = '#ffffff') {
  const grass = photoTextures()?.grass;
  const scan = grass && scanMaps(grass, spanX, spanY);
  const material = new T.MeshStandardMaterial({
    color, map, metalness: 0,
    ...(scan
      ? {roughness: 0.95, roughnessMap: scan.roughnessMap, normalMap: scan.normalMap, normalScale: new T.Vector2(0.9, 0.9)}
      : {roughness: 0.86, normalMap: thatchNormalMap(spanX / TURF_TILE, spanY / TURF_TILE), normalScale: new T.Vector2(0.7, 0.7)}),
    side: T.DoubleSide,
    polygonOffset: lift !== 0, polygonOffsetFactor: -lift, polygonOffsetUnits: -lift,
  });
  material.userData.turf = true;
  return grass && scan ? scanDetail(material, grass, scan.map, 0.6, 0.3) : material;
}

/**
 * Shallow compressed pile under the world-space fibres added by feltCourse.
 */
export function sandFinish(material: T.MeshStandardMaterial, spanX: number, spanY: number, relief: T.Texture, reliefScale: number) {
  material.normalMap = relief;
  material.normalScale.setScalar(reliefScale * 0.28);
  material.roughnessMap = sandRoughnessMap();
  material.roughnessMap.repeat.set(spanX / 8, spanY / 8);
  return material;
}

/**
 * Roughness of sand: dry, loose patches rough (1), damp or packed ones a little smoother (about 0.7), at the scale of a hoof
 * print down to a grain. Three reads roughness from the green channel.
 */
export function sandRoughnessMap(size = 512) {
  const rand = seeded(97);
  const n = [6, 18, 60, 160].map(k => tileNoise(rand, k));
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d')!;
  const img = g.createImageData(size, size);
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const u = x / size, v = y / size;
      const t = 0.5 * n[0](u, v) + 0.3 * n[1](u, v) + 0.15 * n[2](u, v) + 0.1 * n[3](u, v) + 0.12 * (rand() - 0.5);
      const rough = T.MathUtils.clamp(0.86 + 0.16 * t, 0.62, 1);
      const i = (y * size + x) * 4;
      img.data[i] = img.data[i + 2] = 255;
      img.data[i + 1] = rough * 255;
      img.data[i + 3] = 255;
    }
  g.putImageData(img, 0, 0);
  const tex = new T.CanvasTexture(c);
  tex.wrapS = tex.wrapT = T.RepeatWrapping;
  tex.anisotropy = 8;
  return tex;
}

/**
 * A rail post with a small bevel at both ends and smooth sides (a lathe, not a faceted cylinder): 1 m tall, centred,
 * Padded cuffs at the foot and at the rail.
 */
export function postGeometry() {
  const profile = [[0, -0.5], [0.078, -0.5], [0.096, -0.47], [0.096, -0.38], [0.084, -0.36],
    [0.082, 0.34], [0.096, 0.36], [0.096, 0.47], [0.075, 0.5], [0, 0.5]]
    .map(([r, y]) => new T.Vector2(r, y));
  return new T.LatheGeometry(profile, 18);
}

/** Metres covered by one repeat of the concrete maps. */
export const CONCRETE_TILE = 12;

let concreteMaps: {roughness: T.CanvasTexture; normal: T.CanvasTexture} | null = null;

/**
 * Cast concrete: pores and a little grain in the normal map, roughness that wanders between 0.75 and 0.95 so wet-looking
 * and dry patches differ. Procedural, since no photo set ships with the project: swap in photo PBR maps here when there are some.
 */
function concreteDetail() {
  if (!concreteMaps) {
    const size = 256, rand = seeded(131);
    const n = [8, 28, 90, 200].map(k => tileNoise(rand, k));
    const height = new Float32Array(size * size);
    const rough = document.createElement('canvas');
    rough.width = rough.height = size;
    const g = rough.getContext('2d')!;
    const img = g.createImageData(size, size);
    for (let y = 0; y < size; y++)
      for (let x = 0; x < size; x++) {
        const u = x / size, v = y / size;
        height[y * size + x] = 0.4 * n[1](u, v) + 0.8 * n[2](u, v) + 0.8 * n[3](u, v) + 0.7 * (rand() - 0.5);
        const r = T.MathUtils.clamp(0.86 + 0.1 * n[0](u, v) + 0.06 * n[1](u, v), 0.7, 1);
        const i = (y * size + x) * 4;
        img.data[i] = img.data[i + 2] = 255;
        img.data[i + 1] = r * 255;
        img.data[i + 3] = 255;
      }
    g.putImageData(img, 0, 0);
    const roughness = new T.CanvasTexture(rough);
    roughness.wrapS = roughness.wrapT = T.RepeatWrapping;
    concreteMaps = {roughness, normal: normalFromHeight(height, size, 0.35)};
  }
  return concreteMaps;
}

/** Concrete for the stands and buildings; the colour map comes from the caller (it carries the stains). */
export function concreteMaterial(map: T.Texture, color = '#ffffff') {
  const {roughness, normal} = concreteDetail();
  return new T.MeshStandardMaterial({color, map, roughness: 1, roughnessMap: roughness, normalMap: normal, normalScale: new T.Vector2(0.5, 0.5), metalness: 0});
}

/**
 * A box with its edges rounded by `bevel` (nothing in the world has a perfect right angle) and uv in metres, so a tiling
 * map keeps its scale on a 100 m wall as on a 1 m step.
 */
export function bevelBox(w: number, h: number, d: number, bevel = 0.18, tile = CONCRETE_TILE) {
  const geometry = new RoundedBoxGeometry(w, h, d, 2, Math.min(bevel, Math.min(w, h, d) / 2.2));
  const p = geometry.attributes.position, n = geometry.attributes.normal, uv = geometry.attributes.uv;
  for (let i = 0; i < uv.count; i++) {
    const ax = Math.abs(n.getX(i)), ay = Math.abs(n.getY(i)), az = Math.abs(n.getZ(i));
    if (ax >= ay && ax >= az) uv.setXY(i, p.getZ(i) / tile, p.getY(i) / tile);
    else if (ay >= az) uv.setXY(i, p.getX(i) / tile, p.getZ(i) / tile);
    else uv.setXY(i, p.getX(i) / tile, p.getY(i) / tile);
  }
  return geometry;
}

export function standMaterials() {
  const concrete = cloth('#e8dbc6', 'hem', 'u', 1);
  const roof = cloth('#497371', 'hem', 'u', 1);
  concrete.userData.tile = 6;
  roof.userData.tile = 4;
  return {concrete, roof};
}

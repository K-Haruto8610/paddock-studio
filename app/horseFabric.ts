import * as T from 'three';
import {type Silks, drawSilks} from './silks';

// Fabrics and small sewn parts of the plush horse: pile cloths, the woven saddle cloth, eyes, embroidery and leather.

// Small repeatable fibers: generated locally, with no downloaded texture assets.
export type FabricKind = 'current' | 'minky' | 'boa' | 'felt' | 'velour' | 'terry' | 'knit' | 'leather';
export const FABRIC_LABELS: Record<FabricKind, string> = {
  current: 'いまの布', minky: 'ミンキー', boa: 'ボア', felt: 'フェルト',
  velour: 'ベロア', terry: 'タオル地', knit: 'ニット', leather: '革',
};
/** Which fabric each part of the plush is made of. Unset parts keep the current cloth. */
export type FabricChoice = {body?: FabricKind; mane?: FabricKind; menko?: FabricKind; bridle?: FabricKind};
/** The fabrics the user picked on the comparison page; used everywhere by default. */
export const SAVED_FABRIC: Required<FabricChoice> = {body: 'velour', mane: 'boa', menko: 'felt', bridle: 'leather'};

type FabricLook = {
  repeat: number; bump: number; roughness: number; sheen: number; sheenRoughness: number; sheenColor: string;
  clearcoat?: number;
  /** Length of the raised pile in body units; fabrics without it are flat cloth. */
  pile?: number;
};
export const FABRIC_LOOKS: Record<FabricKind, FabricLook> = {
  current: {repeat: 5, bump: 0.018, roughness: 1, sheen: 0.65, sheenRoughness: 1, sheenColor: '#d9d1c6', pile: 0.028},
  // Dense short pile: almost no visible grain, a soft bright glow at grazing angles.
  minky: {repeat: 4, bump: 0.01, roughness: 0.92, sheen: 1, sheenRoughness: 0.35, sheenColor: '#ffffff', pile: 0.04},
  // Curly long pile: deep bumpy curls.
  boa: {repeat: 2.4, bump: 0.05, roughness: 1, sheen: 0.8, sheenRoughness: 0.55, sheenColor: '#f2ece2', pile: 0.045},
  // Matted fibres, flat and dry.
  felt: {repeat: 2.4, bump: 0.012, roughness: 1, sheen: 0.15, sheenRoughness: 1, sheenColor: '#d9d1c6'},
  // Cut pile laid in one direction: smooth, with a strong shifting sheen.
  velour: {repeat: 3, bump: 0.014, roughness: 0.92, sheen: 1, sheenRoughness: 0.22, sheenColor: '#fff6ea', pile: 0.038},
  // Rows of small raised loops.
  terry: {repeat: 1.5, bump: 0.035, roughness: 1, sheen: 0.35, sheenRoughness: 0.8, sheenColor: '#e8e2d8'},
  // Columns of V stitches.
  knit: {repeat: 1.3, bump: 0.04, roughness: 1, sheen: 0.3, sheenRoughness: 0.8, sheenColor: '#e8e2d8'},
  // Fine pebble grain with a soft polish.
  leather: {repeat: 3, bump: 0.008, roughness: 0.66, sheen: 0, sheenRoughness: 1, sheenColor: '#000000', clearcoat: 0.06},
};

const fabricCanvases = new Map<FabricKind, HTMLCanvasElement>();
function fabricCanvas(kind: FabricKind) {
  const cached = fabricCanvases.get(kind);
  if (cached) return cached;
  const size = kind === 'current' ? 128 : 256;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  let seed = 831;
  const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
  const gray = (v: number, a = 1) => `rgba(${v | 0},${v | 0},${v | 0},${a})`;
  const fill = (v: number) => {ctx.fillStyle = gray(v); ctx.fillRect(0, 0, size, size);};
  // Draw a shape at x and its wrapped copies so the tile repeats without seams.
  const wrapped = (x: number, y: number, r: number, draw: (x: number, y: number) => void) => {
    for (const dx of [-size, 0, size]) for (const dy of [-size, 0, size]) {
      if (x + dx > -r && x + dx < size + r && y + dy > -r && y + dy < size + r) draw(x + dx, y + dy);
    }
  };
  if (kind === 'current') {
    ctx.fillStyle = '#eeeae5';
    ctx.fillRect(0, 0, size, size);
    for (let i = 0; i < 6500; i++) {
      const x = random() * size, y = random() * size;
      ctx.strokeStyle = gray(190 + random() * 65);
      ctx.lineWidth = 0.5;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + random() * 1.6 - 0.8, y + 1 + random() * 2);
      ctx.stroke();
    }
  } else if (kind === 'minky') {
    fill(244);
    for (let i = 0; i < 26000; i++) {
      ctx.fillStyle = gray(222 + random() * 33, 0.7);
      ctx.fillRect(random() * size, random() * size, 1, 1);
    }
  } else if (kind === 'boa') {
    fill(178);
    for (let i = 0; i < 1100; i++) {
      const x = random() * size, y = random() * size, r = 3 + random() * 5, start = random() * Math.PI * 2;
      const light = 215 + random() * 40;
      wrapped(x, y, r + 3, (cx, cy) => {
        ctx.lineCap = 'round';
        ctx.strokeStyle = gray(150, 0.5);
        ctx.lineWidth = 3.4;
        ctx.beginPath();
        ctx.arc(cx + 0.8, cy + 1, r, start, start + 4.2);
        ctx.stroke();
        ctx.strokeStyle = gray(light);
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.arc(cx, cy, r, start, start + 4.2);
        ctx.stroke();
      });
    }
  } else if (kind === 'felt') {
    fill(236);
    for (let i = 0; i < 380; i++) {
      const x = random() * size, y = random() * size, r = 6 + random() * 18, v = 205 + random() * 50;
      wrapped(x, y, r, (cx, cy) => {
        const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, r);
        g.addColorStop(0, gray(v, 0.28));
        g.addColorStop(1, gray(v, 0));
        ctx.fillStyle = g;
        ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
      });
    }
    ctx.lineWidth = 0.45;
    for (let i = 0; i < 12000; i++) {
      const x = random() * size, y = random() * size, a = random() * Math.PI * 2, l = 1 + random() * 3;
      ctx.strokeStyle = gray(200 + random() * 55, 0.8);
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l);
      ctx.stroke();
    }
  } else if (kind === 'velour') {
    fill(240);
    // Pile streaks in one direction, low contrast; columns wrap so the tile repeats.
    const phase = [random() * 6, random() * 6, random() * 6];
    for (let x = 0; x < size; x++) {
      const t = x / size * Math.PI * 2;
      const v = 238 + 2.5 * Math.sin(t * 3 + phase[0]) + 1.5 * Math.sin(t * 11 + phase[1]) + Math.sin(t * 29 + phase[2]);
      ctx.fillStyle = gray(v);
      ctx.fillRect(x, 0, 1, size);
    }
    for (let i = 0; i < 9000; i++) {
      ctx.fillStyle = gray(225 + random() * 30, 0.5);
      ctx.fillRect(random() * size, random() * size, 1, 2);
    }
  } else if (kind === 'terry') {
    fill(168);
    const n = 24, step = size / n;
    for (let row = 0; row < n; row++) for (let col = 0; col < n; col++) {
      const x = (col + (row % 2) * 0.5 + (random() - 0.5) * 0.25) * step;
      const y = (row + 0.5 + (random() - 0.5) * 0.25) * step;
      const r = step * (0.36 + random() * 0.08);
      wrapped(x, y, r + 3, (cx, cy) => {
        ctx.strokeStyle = gray(120, 0.6);
        ctx.lineWidth = 3.4;
        ctx.beginPath();
        ctx.arc(cx + 0.7, cy + 0.9, r, 0, Math.PI * 2);
        ctx.stroke();
        ctx.strokeStyle = gray(232 + random() * 23);
        ctx.lineWidth = 2.8;
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.stroke();
      });
    }
  } else if (kind === 'knit') {
    fill(140);
    const columns = 16, rows = 24, w = size / columns, h = size / rows;
    for (let row = 0; row < rows; row++) for (let col = 0; col < columns; col++) {
      for (const side of [-1, 1]) {
        const cx = (col + 0.5) * w + side * w * 0.22, cy = (row + 0.5) * h;
        const g = ctx.createRadialGradient(cx - side * 1.5, cy - 1.5, 0, cx, cy, w * 0.42);
        const v = 238 + random() * 17;
        g.addColorStop(0, gray(v));
        g.addColorStop(0.75, gray(v - 40));
        g.addColorStop(1, gray(150));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.ellipse(cx, cy, w * 0.24, h * 0.62, side * -0.55, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  } else {
    fill(232);
    for (let i = 0; i < 1700; i++) {
      const x = random() * size, y = random() * size, r = 1.5 + random() * 3.5, v = 196 + random() * 44;
      wrapped(x, y, r, (cx, cy) => {
        ctx.fillStyle = gray(v, 0.55);
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    for (let i = 0; i < 8000; i++) {
      ctx.fillStyle = gray(210 + random() * 45, 0.5);
      ctx.fillRect(random() * size, random() * size, 1, 1);
    }
  }
  fabricCanvases.set(kind, canvas);
  return canvas;
}

function fabricTexture(kind: FabricKind, repeat: [number, number]) {
  const texture = new T.CanvasTexture(fabricCanvas(kind));
  texture.wrapS = texture.wrapT = T.RepeatWrapping;
  texture.repeat.set(...repeat);
  texture.colorSpace = T.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

/** A cloth material of the given fabric. `stretch` scales the tile along u for long thin parts (straps). */
export function fabricMaterial(color: T.ColorRepresentation, kind: FabricKind, stretch: [number, number] = [1, 1]) {
  const look = FABRIC_LOOKS[kind];
  const repeat: [number, number] = kind === 'current'
    ? [5 * stretch[0], 4 * stretch[1]]
    : [look.repeat * stretch[0], look.repeat * stretch[1]];
  const map = fabricTexture(kind, repeat);
  return new T.MeshPhysicalMaterial({
    color, map, bumpMap: map, bumpScale: look.bump,
    roughness: look.roughness, sheen: look.sheen, sheenRoughness: look.sheenRoughness, sheenColor: look.sheenColor,
    clearcoat: look.clearcoat ?? 0, clearcoatRoughness: 0.5,
  });
}

let weaveCanvas: HTMLCanvasElement | undefined;
/** Cotton twill, as the saddle cloth is woven: diagonal ribs of slightly uneven yarn. Grey, for relief and a faint mottle. */
export function weaveTexture(repeat: number) {
  if (!weaveCanvas) {
    const size = 256, threads = 64, step = size / threads;
    weaveCanvas = document.createElement('canvas');
    weaveCanvas.width = weaveCanvas.height = size;
    const ctx = weaveCanvas.getContext('2d')!;
    let seed = 2957;
    const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
    const warp = Array.from({length: threads}, () => 0.9 + random() * 0.2), weft = Array.from({length: threads}, () => 0.9 + random() * 0.2);
    for (let row = 0; row < threads; row++) for (let col = 0; col < threads; col++) {
      // 2/1 twill: the warp floats over two wefts and under one, stepping one thread per row, so the ribs run diagonally.
      const up = (col - row + threads * 3) % 3 !== 0;
      const shade = (up ? 214 * warp[col] : 168 * weft[row]) * (0.95 + random() * 0.1);
      const g = up ? ctx.createLinearGradient(col * step, 0, (col + 1) * step, 0) : ctx.createLinearGradient(0, row * step, 0, (row + 1) * step);
      g.addColorStop(0, `rgb(${shade * 0.72 | 0},${shade * 0.72 | 0},${shade * 0.72 | 0})`);
      g.addColorStop(0.5, `rgb(${Math.min(255, shade) | 0},${Math.min(255, shade) | 0},${Math.min(255, shade) | 0})`);
      g.addColorStop(1, `rgb(${shade * 0.72 | 0},${shade * 0.72 | 0},${shade * 0.72 | 0})`);
      ctx.fillStyle = g;
      ctx.fillRect(col * step, row * step, step, step);
    }
  }
  const texture = new T.CanvasTexture(weaveCanvas);
  texture.wrapS = texture.wrapT = T.RepeatWrapping;
  texture.repeat.set(repeat, repeat);
  texture.anisotropy = 4;
  return texture;
}

/** Soft drape folds of the saddle cloth, by position on the body, shared by the cloth and the numbers printed on it. */
const CLOTH_FOLDS_GLSL = `
float clothFold(vec3 p) {
  // Mostly long folds hanging down the sides, wavering a little, and a few finer creases across them.
  return 0.011 * sin(p.x * 8.5 + 0.9 * sin(p.y * 3.1 + p.z * 2.3))
    + 0.004 * sin(p.x * 21.0 + p.y * 6.0 + 1.7)
    + 0.0022 * sin(p.y * 17.0 - p.x * 9.0 + 0.4);
}`;

/**
 * Folds on a cloth material with a bump map: the fold height, by the local position, tips the normal through three's own
 * bump code (perturbNormalArb), so the light runs across the folds. With `hem`, the geometry's `hem` attribute (metres to the
 * cloth's edge) also lays a stitched hem 2.5 cm in from the edge, with the turned-over edge a little raised.
 */
export function clothDrape<M extends T.MeshStandardMaterial>(material: M, hem: boolean): M {
  const previous = material.onBeforeCompile;
  const baseKey = material.customProgramCacheKey();
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
varying vec3 vClothAt;${hem ? `
attribute float hem;
varying float vHem;` : ''}`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vClothAt = position;${hem ? `
vHem = hem;` : ''}`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec3 vClothAt;${hem ? `
varying float vHem;` : ''}
${CLOTH_FOLDS_GLSL}`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
{
  float h = clothFold(vClothAt);${hem ? `
  // The turned-over edge stands a little proud of the cloth, ending at the hem's stitch line.
  h += 0.0016 * (1.0 - smoothstep(0.018, 0.026, vHem));` : ''}
  // Slope per unit of surface: the height's change across the pixel over the pixel's own size.
  vec2 slope = vec2(dFdx(h) / max(length(dFdx(vViewPosition)), 1e-6), dFdy(h) / max(length(dFdy(vViewPosition)), 1e-6));
  normal = perturbNormalArb(-vViewPosition, normal, slope, faceDirection);
}`);
    if (hem) shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
{
  float line = abs(vHem - 0.025);
  float onLine = 1.0 - smoothstep(0.0018, 0.0018 + fwidth(vHem) * 1.5, line);
  float along = (vClothAt.x + vClothAt.y + vClothAt.z) * 110.0;
  float dash = 1.0 - smoothstep(0.28, 0.28 + fwidth(along) * 1.5, abs(fract(along) - 0.5));
  diffuseColor.rgb *= 1.0 - 0.18 * (1.0 - smoothstep(0.0, 0.006, line)) * (1.0 - onLine * dash);
  diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 1.25 + 0.03, 0.7 * onLine * dash);
}`);
  };
  material.customProgramCacheKey = () => baseKey + (hem ? '|drape-hem' : '|drape');
  return material;
}

/** Metres from each vertex to the cloth's open edge (the edges only one triangle uses), as the `hem` attribute. */
export function addHem(geometry: T.BufferGeometry) {
  const position = geometry.attributes.position as T.BufferAttribute;
  const hem = new Float32Array(position.count).fill(1);
  const index = geometry.index;
  if (index) {
    const uses = new Map<string, [number, number, number]>();
    for (let t = 0; t < index.count; t += 3) for (let k = 0; k < 3; k++) {
      const a = index.getX(t + k), b = index.getX(t + (k + 1) % 3);
      const key = a < b ? a + ',' + b : b + ',' + a;
      const seen = uses.get(key);
      uses.set(key, seen ? [seen[0], seen[1], seen[2] + 1] : [a, b, 1]);
    }
    const edges = [...uses.values()].filter(e => e[2] === 1);
    const p = new T.Vector3(), a = new T.Vector3(), b = new T.Vector3(), line = new T.Line3(), closest = new T.Vector3();
    for (let i = 0; i < position.count; i++) {
      p.fromBufferAttribute(position, i);
      let best = 1;
      for (const [ia, ib] of edges) {
        line.set(a.fromBufferAttribute(position, ia), b.fromBufferAttribute(position, ib));
        best = Math.min(best, line.closestPointToPoint(p, true, closest).distanceTo(p));
      }
      hem[i] = best;
    }
  }
  geometry.setAttribute('hem', new T.BufferAttribute(hem, 1));
  return geometry;
}

/** Silks printed on the saddle cloth: one side's picture, and where the cloth lies (along the body, and round the barrel). */
type ClothSilks = {map: T.Texture; x: [number, number]; angle: number};

/**
 * The saddle cloth: dyed cotton twill, matte with a soft fibre sheen, the weave just showing in the colour; folds and a hem.
 * With `silks`, the cloth is dyed in the owner's silks instead: the picture is laid by the cloth's own position, from the
 * rear edge to the front edge and from the spine down to the hem, the same on both sides.
 */
export function saddleClothMaterial(color: T.ColorRepresentation, silks?: ClothSilks) {
  const weave = weaveTexture(14);
  const material = new T.MeshPhysicalMaterial({
    color: silks ? '#ffffff' : color, bumpMap: weave, bumpScale: 0.8, roughness: 0.94, sheen: 0.45, sheenRoughness: 0.6,
    // The fibre sheen was tinted for the blue cloth; silks of any colour take a neutral one.
    sheenColor: silks ? '#d4d4d4' : '#c9d4ee',
  });
  material.onBeforeCompile = shader => {
    if (silks) {
      shader.uniforms.silksMap = {value: silks.map};
      shader.uniforms.silksX = {value: new T.Vector2(...silks.x)};
      shader.uniforms.silksAngle = {value: silks.angle};
      shader.fragmentShader = shader.fragmentShader.replace('#include <common>', `#include <common>
uniform sampler2D silksMap;
uniform vec2 silksX;
uniform float silksAngle;`);
    }
    shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>${silks ? `
{
  // vClothAt (from clothDrape) is the body position; the angle about the back's axis runs from the spine down each side.
  float turn = atan(vClothAt.z, vClothAt.y - 1.22);
  vec2 at = vec2((vClothAt.x - silksX.x) / (silksX.y - silksX.x), 1.0 - abs(turn) / silksAngle);
  diffuseColor.rgb *= texture2D(silksMap, clamp(at, 0.0, 1.0)).rgb;
}` : ''}
#ifdef USE_BUMPMAP
// Filter fine twill in distant views so the number stays legible during a pan.
float thread = texture2D(bumpMap, vBumpMapUv).r;
float closeWeave = 1.0 - smoothstep(0.008, 0.05, length(fwidth(vBumpMapUv)));
diffuseColor.rgb *= mix(0.98, mix(0.84, 1.08, thread), closeWeave);
#endif`);
  };
  material.customProgramCacheKey = () => silks ? 'saddle-twill-silks' : 'saddle-twill';
  return clothDrape(material, true);
}

/** The silks picture for a saddle cloth of this shape: its reach along the body and round the barrel, and one side painted to match. */
export function clothSilks(silks: Silks, geometry: T.BufferGeometry): ClothSilks {
  const position = geometry.attributes.position as T.BufferAttribute;
  let x0 = Infinity, x1 = -Infinity, angle = 0, radius = 0;
  for (let i = 0; i < position.count; i++) {
    const x = position.getX(i), dy = position.getY(i) - 1.22, z = position.getZ(i);
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    angle = Math.max(angle, Math.abs(Math.atan2(z, dy)));
    radius += Math.hypot(dy, z);
  }
  radius /= position.count;
  // The canvas takes the side's proportions: its length against the drop from the spine to the hem.
  const width = 512, height = Math.round(T.MathUtils.clamp(width * angle * radius / (x1 - x0), 256, 1024));
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  drawSilks(canvas.getContext('2d')!, silks, width, height);
  const map = new T.CanvasTexture(canvas);
  map.colorSpace = T.SRGBColorSpace;
  map.anisotropy = 4;
  return {map, x: [x0, x1], angle};
}

/**
 * Plastic safety eye: a near-black dome polished to a mirror, so its highlight is the sky and the sun reflected in it. The sky
 * map holds the open sky far dimmer than a camera sees it beside the sun, so the reflection is raised to read as it does in
 * a photo of a toy outdoors.
 */
export function polishedEye() {
  const material = new T.MeshPhysicalMaterial({color: '#0e0a09', roughness: 0.1, clearcoat: 1, clearcoatRoughness: 0.03, specularIntensity: 1});
  material.onBeforeCompile = shader => {
    // What the dome mirrors: the sky above as a bright crescent, the dark grass, rails and stands below; the soft sky map
    // smears the horizon haze over both, which turned the whole eye grey.
    shader.fragmentShader = shader.fragmentShader.replace('#include <aomap_fragment>', `#include <aomap_fragment>
{
  vec3 mirrored = inverseTransformDirection(reflect(-normalize(vViewPosition), normal), viewMatrix);
  float skyward = 0.12 + 1.5 * smoothstep(0.08, 0.4, mirrored.y);
  reflectedLight.indirectSpecular *= skyward;
#ifdef USE_CLEARCOAT
  clearcoatSpecularIndirect *= skyward;
  // A narrow bright rail crossing the dark lower hemisphere of the glass eye.
  float rail = 1.0 - smoothstep(0.015, 0.04 + fwidth(mirrored.y), abs(mirrored.y + 0.13));
  clearcoatSpecularIndirect += vec3(0.13, 0.14, 0.15) * rail * (1.0 - smoothstep(0.12, 0.55, fwidth(mirrored.y)));
#endif
}`);
  };
  material.customProgramCacheKey = () => 'polished-eye';
  return material;
}

/**
 * Nostrils embroidered in satin stitch: close parallel threads of dark cotton, each catching a little light along its
 * length, instead of a smooth bead.
 */
export function embroideredMaterial(color: T.ColorRepresentation) {
  const material = new T.MeshPhysicalMaterial({color, roughness: 0.62, sheen: 0.7, sheenRoughness: 0.45, sheenColor: '#7a6a60'});
  material.onBeforeCompile = shader => {
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
varying vec3 vThreadAt;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vThreadAt = position;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec3 vThreadAt;`)
      .replace('#include <color_fragment>', `#include <color_fragment>
{
  // Threads about 3 mm apart, laid across the nostril; each is round, so it is brightest along its middle.
  float across = dot(vThreadAt, normalize(vec3(0.55, 1.0, 0.25))) / 0.0032;
  float w = fwidth(across);
  float thread = 0.5 + 0.5 * cos(fract(across) * 6.2832);
  thread = mix(thread, 0.5, clamp(w * 1.5, 0.0, 1.0));
  diffuseColor.rgb *= 0.55 + 0.75 * thread;
}`);
  };
  material.customProgramCacheKey = () => 'satin-stitch';
  return material;
}

/**
 * Strap edges stitched as on a real toy's faux-leather straps: a line of short stitches a little in from each edge, on the
 * face of the strap. Reads the strap's own UVs (u along it, v across it; the face is v 0.041..0.959).
 */
export function edgeStitched<M extends T.MeshPhysicalMaterial>(material: M): M {
  const previous = material.onBeforeCompile;
  const baseKey = material.customProgramCacheKey();
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
varying vec2 vStrapUv;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vStrapUv = uv;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec2 vStrapUv;`)
      .replace('#include <color_fragment>', `#include <color_fragment>
{
  float v = vStrapUv.y;
  float line = min(abs(v - 0.2), abs(v - 0.8));
  float lw = fwidth(v);
  float onLine = 1.0 - smoothstep(0.022, 0.022 + lw * 1.5, line);
  float along = vStrapUv.x * 110.0;
  float dash = 1.0 - smoothstep(0.26, 0.26 + fwidth(along) * 1.5, abs(fract(along) - 0.5));
  // Pressed groove either side of the thread, then the thread itself, a paler waxed cotton.
  diffuseColor.rgb *= 1.0 - 0.3 * (1.0 - smoothstep(0.0, 0.06, line)) * (1.0 - dash * onLine);
  diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 1.9 + vec3(0.04, 0.03, 0.02), 0.75 * onLine * dash);
}`);
  };
  material.customProgramCacheKey = () => baseKey + '|edge-stitch';
  return material;
}

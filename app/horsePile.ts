import * as T from 'three';
import {LEGS} from './horseGait';
import {FABRIC_LOOKS, type FabricKind} from './horseFabric';

// Shading of the pile: creases, rim light, seams, and the layers of fibres drawn over the shell.

/**
 * Applies the geometry's `occlusion` attribute: the light from around (environment and hemisphere) is cut where the shell
 * is closed in, and the direct light a little, for the soft contact shading that the coarse shadow map misses.
 */
export function creaseShading<M extends T.Material>(material: M): M {
  const previous = material.onBeforeCompile;
  const baseKey = material.customProgramCacheKey();
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
attribute float occlusion;
varying float vOcclusion;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vOcclusion = occlusion;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying float vOcclusion;`)
      .replace('#include <aomap_fragment>', `#include <aomap_fragment>
{
  float open = clamp(vOcclusion, 0.0, 1.0);
  float around = pow(open, 1.6);
  reflectedLight.indirectDiffuse *= around;
  reflectedLight.indirectSpecular *= around;
  reflectedLight.directDiffuse *= mix(1.0, around, 0.3);
  reflectedLight.directSpecular *= mix(1.0, around, 0.3);
}`);
  };
  material.customProgramCacheKey = () => baseKey + '|crease';
  return material;
}

/**
 * GLSL: distance from a rest position to the nearest of four rings sewn round the legs where they meet the body (a plush's
 * legs are sewn on), and how far round the ring it is (arc length / 0.3 m, for the stitches). Large away from the legs.
 */
const LEG_RING_GLSL = `
const vec2 LEG_AT[4] = vec2[4](vec2(${LEGS[0].x.toFixed(2)}, ${LEGS[0].z.toFixed(2)}), vec2(${LEGS[1].x.toFixed(2)}, ${LEGS[1].z.toFixed(2)}), vec2(${LEGS[2].x.toFixed(2)}, ${LEGS[2].z.toFixed(2)}), vec2(${LEGS[3].x.toFixed(2)}, ${LEGS[3].z.toFixed(2)}));
float legRingDistance(vec3 rest, out float along) {
  float best = 1e3;
  along = 0.0;
  for (int i = 0; i < 4; i++) {
    vec2 d = rest.xz - LEG_AT[i];
    float dist = abs(rest.y - 0.55) + 4.0 * max(length(d) - 0.31, 0.0);
    if (dist < best) { best = dist; along = atan(d.y, d.x) * 0.3; }
  }
  return best;
}`;

/**
 * The soft light that outlines a short pile against the light behind it: where the surface turns edge-on to the viewer and
 * the sun is behind it, fibres catch the light and the silhouette glows a little. Adds to the material's own patch.
 */
export function rimLight<M extends T.Material>(material: M, strength = 0.32): M {
  const previous = material.onBeforeCompile;
  const baseKey = material.customProgramCacheKey();
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
#if NUM_DIR_LIGHTS > 0
{
  vec3 toEye = normalize(vViewPosition);
  float edge = pow(1.0 - clamp(dot(normalize(normal), toEye), 0.0, 1.0), 2.6);
  float behind = clamp(-dot(toEye, directionalLights[0].direction), 0.0, 1.0);
  outgoingLight += diffuseColor.rgb * directionalLights[0].color * edge * behind * ${strength.toFixed(2)};
}
#endif
#include <opaque_fragment>`);
  };
  material.customProgramCacheKey = () => baseKey + '|rim' + strength;
  return material;
}

/**
 * GLSL for the seams modelled in Blender (blender/seams.py; `sewn` below): the geometry carries, per vertex, the nearest point
 * on a seam (`seamAt`, rest frame) and the arc length there (`seamAlong`). Interpolated across a triangle, the distance from
 * the rest position to `seamAt` is the distance to the seam, so the thread stays a few millimetres wide on an 8.5 cm mesh.
 */
const SEWN_VERTEX = `
attribute vec3 seamAt;
attribute float seamAlong;
varying vec3 vSeamAt;
varying float vSeamAlong;`;
const SEWN_PASS = `
vSeamAt = seamAt;
vSeamAlong = seamAlong;`;
const SEWN_FRAGMENT = `
varying vec3 vSeamAt;
varying float vSeamAlong;`;

/**
 * A sewn seam down the centre line, where the two halves of the plush meet: a groove, and short stitches of thread across it,
 * and rings round the tops of the legs. With `sewn`, also the seams modelled in Blender (the mouth). It reads the geometry's
 * `rest` positions (the shape before the rig moves it), so the stitches stay on the cloth as the legs swing. Pile is pinched
 * short along these lines, so the thread shows through it.
 */
export function stitchSeam<M extends T.Material>(material: M, sewn = false): M {
  material.onBeforeCompile = shader => {
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
attribute vec3 rest;
varying vec3 vSeamRest;${sewn ? SEWN_VERTEX : ''}`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
vSeamRest = rest;${sewn ? SEWN_PASS : ''}`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
varying vec3 vSeamRest;${sewn ? SEWN_FRAGMENT : ''}
${LEG_RING_GLSL}`)
      .replace('#include <color_fragment>', `#include <color_fragment>
{
  float across = abs(vSeamRest.z);
  // A shallow groove either side of the line, and the thread itself in the middle.
  float groove = 1.0 - smoothstep(0.0, 0.026, across);
  // The crease itself, where the cloth is pulled in by the thread: narrow and in its own shade.
  float crease = 1.0 - smoothstep(0.0, 0.013, across);
  float thread = 1.0 - smoothstep(0.0055, 0.0085, across);
  // Stitches: short dashes along the seam, which runs mostly along x on the back and up y on the face.
  float along = vSeamRest.x * 0.8 + vSeamRest.y * 0.6;
  float dash = 1.0 - smoothstep(0.55, 0.65, abs(fract(along * 38.0) - 0.5) * 2.0);
  float stitched = thread * dash;${sewn ? `
  // The Blender seams: the same groove, thread and dashes, measured to the modelled line.
  float lineAcross = length(vSeamRest - vSeamAt);
  groove = max(groove, 1.0 - smoothstep(0.0, 0.026, lineAcross));
  crease = max(crease, 1.0 - smoothstep(0.0, 0.013, lineAcross));
  float lineDash = 1.0 - smoothstep(0.55, 0.65, abs(fract(vSeamAlong * 38.0) - 0.5) * 2.0);
  stitched = max(stitched, (1.0 - smoothstep(0.0055, 0.0085, lineAcross)) * lineDash);` : ''}
  float light = dot(diffuseColor.rgb, vec3(0.3, 0.59, 0.11));
  vec3 cloth = diffuseColor.rgb;
  // Thread dyed to match the cloth, a shade off it, as on a real toy: it shows only where the parted pile lets it.
  vec3 stitch = light > 0.55 ? cloth * vec3(0.8, 0.78, 0.74) : min(cloth * 1.35 + vec3(0.035, 0.03, 0.025), vec3(1.0));
  float ringAlong;
  float ringDistance = legRingDistance(vSeamRest, ringAlong);
  float ring = 1.0 - smoothstep(0.0055, 0.0085, ringDistance);
  crease = max(crease, 1.0 - smoothstep(0.0, 0.013, ringDistance));
  float ringDash = 1.0 - smoothstep(0.55, 0.65, abs(fract(ringAlong * 38.0) - 0.5) * 2.0);
  vec3 sewn = mix(cloth * (1.0 - 0.08 * groove) * (1.0 - 0.38 * crease * crease), stitch, 0.7 * stitched);
  diffuseColor.rgb = mix(sewn, stitch, 0.7 * ring * ringDash);
}`);
  };
  material.customProgramCacheKey = () => sewn ? 'plush-seam-sewn' : 'plush-seam';
  return material;
}

export const PILE_LAYERS = 12;
/** Shade at the fibre roots and of the cloth backing under the pile; the fibres brighten from this toward their tips. */
export const PILE_ROOT_SHADE = 0.45;
let pileNoise: T.DataTexture | undefined;
/** R: one random height per fibre. G: smooth patches, for the marks left where the pile is brushed. B: tufts, high at their centres. */
function pileNoiseTexture() {
  if (pileNoise) return pileNoise;
  const size = 256, cells = 12;
  let seed = 4271;
  const random = () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296);
  const lattice = Float32Array.from({length: cells * cells}, random);
  const tufts = 32;
  const seeds = Array.from({length: tufts * tufts}, () => [random(), random()]);
  // Distance to the nearest tuft centre, wrapping at the tile edge so the pattern repeats seamlessly.
  const tuft = (x: number, y: number) => {
    const fx = x / size * tufts, fy = y / size * tufts, cx = Math.floor(fx), cy = Math.floor(fy);
    let nearest = 4;
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const [jx, jy] = seeds[((cx + dx + tufts) % tufts) + tufts * ((cy + dy + tufts) % tufts)];
      nearest = Math.min(nearest, Math.hypot(cx + dx + jx - fx, cy + dy + jy - fy));
    }
    return 1 - T.MathUtils.smoothstep(nearest, 0.1, 0.75);
  };
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const fx = x / size * cells, fy = y / size * cells;
    const x0 = Math.floor(fx), y0 = Math.floor(fy);
    const tx = T.MathUtils.smoothstep(fx - x0, 0, 1), ty = T.MathUtils.smoothstep(fy - y0, 0, 1);
    const at = (cx: number, cy: number) => lattice[(cx % cells) + cells * (cy % cells)];
    const smooth = T.MathUtils.lerp(T.MathUtils.lerp(at(x0, y0), at(x0 + 1, y0), tx), T.MathUtils.lerp(at(x0, y0 + 1), at(x0 + 1, y0 + 1), tx), ty);
    const i = (x + y * size) * 4;
    data[i] = random() * 256;
    data[i + 1] = smooth * 255;
    data[i + 2] = tuft(x + 0.5, y + 0.5) * 255;
    data[i + 3] = random() * 256;
  }
  pileNoise = new T.DataTexture(data, size, size, T.RGBAFormat);
  pileNoise.wrapS = pileNoise.wrapT = T.RepeatWrapping;
  pileNoise.magFilter = T.LinearFilter;
  pileNoise.minFilter = T.LinearMipmapLinearFilter;
  pileNoise.generateMipmaps = true;
  pileNoise.needsUpdate = true;
  return pileNoise;
}

/**
 * Raised pile: the same surface drawn several times, each copy pushed a little further out and keeping only
 * the fibres tall enough to reach it. This gives the cloth a soft fuzzy outline instead of a hard edge.
 */
export function pileMaterial(color: T.ColorRepresentation, kind: FabricKind, layers: number, options: {vertexColors?: boolean; seam?: boolean; sewn?: boolean; length?: number; crease?: boolean} = {}) {
  const look = FABRIC_LOOKS[kind];
  const material = new T.MeshPhysicalMaterial({
    color, vertexColors: !!options.vertexColors, roughness: 1,
    sheen: look.sheen * 0.3, sheenRoughness: Math.max(look.sheenRoughness, 0.3), sheenColor: look.sheenColor,
    alphaTest: 0.5,
  });
  const length = options.length ?? look.pile ?? 0.03;
  const seam = options.seam ? 1 : 0;
  const sewn = !!options.sewn;
  material.onBeforeCompile = shader => {
    shader.uniforms.pileMap = {value: pileNoiseTexture()};
    shader.uniforms.pileLength = {value: length};
    shader.uniforms.pileLayers = {value: layers};
    shader.uniforms.pileSeam = {value: seam};
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
attribute vec3 rest;
attribute vec3 restNormal;
attribute float pileScale;
uniform float pileLength;
uniform float pileLayers;
varying float vPileScale;
varying vec3 vRest;
varying vec3 vRestNormal;
varying float vPile;
varying vec3 vNap;
uniform float pileSeam;
${LEG_RING_GLSL}${sewn ? SEWN_VERTEX : ''}`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>${sewn ? SEWN_PASS : ''}
vPile = (float(gl_InstanceID) + 1.0) / pileLayers;
vRest = rest;
vRestNormal = restNormal;
vPileScale = pileScale;
// Fibres stand along the normal and lean a little down and back, as if stroked.
float pileHeight = pileLength * pileScale * vPile;
// The stroke direction drifts from patch to patch but stays downward and backward overall; smaller patches on top, where
// the nap was crushed one way or another as the toy was handled.
vec3 lean = vec3(-0.2, -0.45, 0.0) + 0.25 * vec3(sin(rest.y * 7.1 + rest.z * 5.3), sin(rest.x * 6.3 + rest.z * 4.1), sin(rest.x * 5.1 + rest.y * 3.7))
  + 0.22 * vec3(sin(rest.y * 23.0 + rest.z * 17.0 + 1.3), sin(rest.x * 19.0 + rest.z * 21.0 + 0.4), sin(rest.x * 18.0 + rest.y * 25.0 + 2.1));
// At a seam the pile parts: the fibres either side lean away from the line, as they do where two pieces of fur are sewn.
if (pileSeam > 0.5) {
  vec3 away = vec3(0.0, 0.0, rest.z < 0.0 ? -1.0 : 1.0) * (1.0 - smoothstep(0.0, 0.035, abs(rest.z)));
  float ringAlongV;
  float ringDist = legRingDistance(rest, ringAlongV);
  away += vec3(0.0, rest.y < 0.55 ? -1.0 : 1.0, 0.0) * (1.0 - smoothstep(0.0, 0.03, ringDist));${sewn ? `
  vec3 fromLine = rest - seamAt;
  away += fromLine / max(length(fromLine), 1e-4) * (1.0 - smoothstep(0.0, 0.035, length(fromLine)));` : ''}
  away -= restNormal * dot(away, restNormal);
  lean += away * 1.4;
}
// The forelock brushes toward the muzzle, the back toward the tail and the socks down.
float faceFlow = smoothstep(0.48, 1.06, rest.x) * smoothstep(1.22, 1.78, rest.y);
float backFlow = smoothstep(1.08, 1.74, rest.y) * (1.0 - faceFlow);
lean += vec3(0.52 * faceFlow - 0.36 * backFlow, -0.21 * faceFlow, 0.08 * rest.z);
vec3 napDir = lean - restNormal * dot(lean, restNormal);
vNap = normalize(mat3(modelViewMatrix) * (napDir + 1e-4 * restNormal));
transformed += objectNormal * pileHeight + lean * (pileHeight * vPile);`);
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
uniform sampler2D pileMap;
uniform float pileSeam;
${LEG_RING_GLSL}
varying float vPileScale;
varying vec3 vRest;
varying vec3 vRestNormal;
varying float vPile;
varying vec3 vNap;${sewn ? SEWN_FRAGMENT : ''}`)
      .replace('#include <color_fragment>', `#include <color_fragment>
{
  // Pile pressed flat under other cloth is not drawn.
  if (vPileScale < 0.08) discard;
  // Project the fibre pattern along the surface's main axis, so it never stretches into streaks.
  vec3 fp = vRest * 2.1;
  vec3 fdx = dFdx(fp) * 0.85, fdy = dFdy(fp) * 0.85;
  vec3 an = abs(vRestNormal);
  vec2 fuv, gx, gy;
  // Each fibre is drawn as a short stroke lying the way the pile is brushed: downward, and backward on top.
  vec2 lie;
  if (an.x > an.y && an.x > an.z) { fuv = fp.yz; gx = fdx.yz; gy = fdy.yz; lie = vec2(0.65, 1.0); }
  else if (an.y > an.z) { fuv = fp.zx; gx = fdx.zx; gy = fdy.zx; lie = vec2(1.0, 0.65); }
  else { fuv = fp.xy; gx = fdx.xy; gy = fdy.xy; lie = vec2(1.0, 0.65); }
  fuv *= lie; gx *= lie; gy *= lie;
  vec4 fibreAt = textureGrad(pileMap, fuv, gx, gy);
  float fibre = fibreAt.r;
  // Tufts: sampled coarser than the fibres, so each one spans several of them.
  float tuft = textureGrad(pileMap, fuv * 2.0, gx * 2.0, gy * 2.0).b;
  float brushed = texture2D(pileMap, vRest.xy * 0.21 + 0.13).g + texture2D(pileMap, vRest.zy * 0.21 + 0.57).g - 1.0;
  // The pile is pinched short along the centre seam where the two halves are sewn together.
  float ringAlong;
  float seam = pileSeam * max(1.0 - smoothstep(0.004, 0.034, abs(vRest.z)), 1.0 - smoothstep(0.004, 0.03, legRingDistance(vRest, ringAlong)));${sewn ? `
  seam = max(seam, pileSeam * (1.0 - smoothstep(0.004, 0.03, length(vRest - vSeamAt))));` : ''}
  float reach = (1.0 - 0.7 * seam) * (0.8 + 0.25 * brushed) * mix(0.6, 1.0, tuft);
  diffuseColor.a = fibre - 0.92 * pow(min(vPile / reach, 1.5), 1.2) + 0.5;
  diffuseColor.rgb *= mix(${PILE_ROOT_SHADE.toFixed(2)}, 1.05, pow(vPile, 1.5)) * (1.0 + 0.2 * brushed) * (1.0 - 0.25 * (1.0 - tuft)) * (1.0 - 0.15 * seam);
  // Dyed fibres are never quite the same shade, and the tips are a little paler where the dye thins.
  diffuseColor.rgb *= 0.88 + 0.24 * fibreAt.a;
  float frost = 0.22 * pow(vPile, 3.0);
  diffuseColor.rgb = mix(diffuseColor.rgb, vec3(dot(diffuseColor.rgb, vec3(0.3, 0.59, 0.11))) * 1.18 + 0.015, frost);
  // Nap: seen along the lie of the fibres the pile shows their sides and looks paler; against it, it shows the shaded
  // depths and looks deeper and richer. Patches lying different ways therefore shift as the view moves.
  float napView = dot(normalize(vNap), normalize(vViewPosition));
  diffuseColor.rgb *= 1.0 + 0.11 * napView;
}`)
      // The soft glow at grazing angles takes the colour of the fibres, so dark cloth stays dark.
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
#ifdef USE_SHEEN
material.sheenColor *= mix(diffuseColor.rgb, vec3(1.0), 0.08);
#if NUM_DIR_LIGHTS > 0
  // A broad, directional highlight across the brushed fibres. The physical lighting
  // stage applies the sun's shadow and intensity to the resulting sheen.
  vec3 halfNap = normalize(directionalLights[0].direction + normalize(vViewPosition));
  float alignment = dot(normalize(vNap), halfNap);
  float velvet = exp(-6.0 * alignment * alignment);
  material.sheenColor *= mix(0.76, 1.32, velvet) * mix(0.86, 1.1, vPile);
  material.sheenRoughness = clamp(material.sheenRoughness - velvet * 0.12, 0.25, 1.0);
#endif
#endif`);
  };
  material.customProgramCacheKey = () => sewn ? 'plush-pile-sewn' : 'plush-pile';
  const lit = rimLight(material);
  return options.crease ? creaseShading(lit) : lit;
}

/** The shape before any rig moves it, kept as an attribute for shaders that sew or brush by position. */
export function addRest(geometry: T.BufferGeometry) {
  if (geometry.attributes.rest) return geometry;
  geometry.setAttribute('rest', new T.BufferAttribute((geometry.attributes.position.array as Float32Array).slice(), 3));
  return geometry;
}

/** Cover a mesh with pile. The layers share its geometry, so they follow the legs as they swing. */
export function addPile(mesh: T.Mesh, material: T.Material, layers: number) {
  const geometry = mesh.geometry;
  if (!geometry.attributes.rest) {
    geometry.setAttribute('rest', new T.BufferAttribute((geometry.attributes.position.array as Float32Array).slice(), 3));
    geometry.setAttribute('restNormal', new T.BufferAttribute((geometry.attributes.normal.array as Float32Array).slice(), 3));
  }
  if (!geometry.attributes.pileScale) {
    geometry.setAttribute('pileScale', new T.BufferAttribute(new Float32Array(geometry.attributes.position.count).fill(1), 1));
  }
  const pile = new T.InstancedMesh(geometry, material, layers);
  pile.name = 'pile';
  pile.receiveShadow = true;
  pile.frustumCulled = false;
  pile.raycast = () => {};
  mesh.add(pile);
  return pile;
}

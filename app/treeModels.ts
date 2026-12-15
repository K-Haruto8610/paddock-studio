import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import * as T from 'three';
import {seeded} from './scenery';
import shapeData from './treeShapes.json';

/**
 * Trees built out of a cloth-wrapped trunk and a few large wool masses. One per species' silhouette, with the number of
 * masses, their widths, and the trunk's run through them set in `treeShapes.json` to meet the acceptance thresholds in
 * `docs/STYLE_GUIDE.md`.
 */

export type TreeShape = 'zelkova' | 'ginkgo' | 'cherry' | 'maple' | 'camphor' | 'pine';

type Blob = {cx: number; cy: number; cz: number; ax: number; ay: number; az: number};
type Shape = {
  height: number; width: number; radius: number;
  trunk: number; leader: boolean; limbs: number; limbReach: number;
  blobs: Blob[];
};

export const SHAPES: Record<TreeShape, Shape> = shapeData as Record<TreeShape, Shape>;

export type TreeModel = {wood: T.BufferGeometry; leaves: T.BufferGeometry; shape: Shape};

/**
 * Tapering tubes with bark uv (u round the bark in 0.6 m repeats, v up it in 1.2 m repeats). The trunk uses a dense ring so
 * the silhouette reads as a smooth cone, not a prism.
 */
class Wood {
  paths: T.Vector3[][] = [];
  pos: number[] = []; nor: number[] = []; uv: number[] = []; idx: number[] = [];
  tube(points: T.Vector3[], radii: number[], sides: number) {
    this.paths.push(points);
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
    g.userData.paths = this.paths;
    g.setAttribute('uv', new T.Float32BufferAttribute(this.uv, 2));
    g.setIndex(this.idx);
    return g;
  }
}

// Indexed latitude rings with shared smooth shading across the longitude seam.
const unit = new T.SphereGeometry(1, 48, 32);
const unitPos = unit.attributes.position as T.Float32BufferAttribute;
const unitIdx = unit.index!.array;

const hash3 = (x: number, y: number, z: number) =>
  ((Math.sin(x * 12.9898 + y * 78.233 + z * 37.719) * 43758.5453) % 1 + 1) % 1;

class Crown {
  // Positive for trees, negative for clipped shrubs whose length must stay fixed.
  constructor(readonly anchorY: number) {}
  pos: number[] = []; nor: number[] = []; card: number[] = []; col: number[] = []; idx: number[] = [];
  addMass(centreX: number, centreY: number, centreZ: number, ax: number, ay: number, az: number, random: () => number) {
    const base = this.pos.length / 3;
    const seed = random();
    for (let i = 0; i < unitPos.count; i++) {
      const stride = unit.parameters.widthSegments + 1;
      const j = i % stride === stride - 1 ? i - stride + 1 : i;
      const vx = unitPos.getX(j), vy = unitPos.getY(j), vz = unitPos.getZ(j);
      // A soft, position-locked bulge so the mass reads as cotton rather than a balloon; smooth enough to keep normals continuous.
      const noise = 1 + 0.045 * Math.sin(4 * vx + seed * 6) * Math.cos(4 * vy + 2 * vz);
      const x = centreX + vx * ax * noise;
      const y = centreY + vy * ay * noise;
      const z = centreZ + vz * az * noise;
      this.pos.push(x, y, z);
      // Keep the smooth ellipsoid normal so no facet shows up in the silhouette.
      const nx = vx / ax, ny = vy / ay, nz = vz / az;
      const nl = Math.hypot(nx, ny, nz) || 1;
      this.nor.push(nx / nl, ny / nl, nz / nl);
      const bloom = hash3(x * 2.3, y * 1.9 + seed, z * 2.1);
      const patch = hash3(x * 1.1, y * 1.3, z * 1.5 + seed);
      this.card.push(this.anchorY, bloom, patch);
      // Darker toward the inside of the crown (low |normal| in the horizontal plane) and the underside.
      const depth = Math.max(0, Math.min(1, 0.5 + 0.5 * (ny / nl)));
      const shade = 0.55 + 0.45 * depth;
      this.col.push(shade, shade, shade);
    }
    for (let k = 0; k < unitIdx.length; k++) this.idx.push(base + (unitIdx[k] as number));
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

/** One tree of a shape (`variant` nudges the random layout; a few per shape keep a row from repeating). Cached. */
export function treeModel(name: TreeShape, variant: number): TreeModel {
  const key = `${name}:${variant}`;
  const cached = models.get(key);
  if (cached) return cached;
  const shape = SHAPES[name];
  const random = seeded(1009 + variant * 7919 + name.length * 131 + name.charCodeAt(0) * 17);
  const {height: H, width: W} = shape;
  const wood = new Wood();

  const R = shape.radius;
  if (shape.leader) {
    // Leader species (ginkgo, pine): a central stem from the ground to near the top of the crown; the taper matches the spec's
    // top factor (1.35 → 0.12 at the top, so the top diameter is 2 × (1.25 × 0.12 × R + 0.018)).
    const points: T.Vector3[] = [], radii: number[] = [];
    const steps = 8;
    const topY = shape.blobs[shape.blobs.length - 1].cy * H + shape.blobs[shape.blobs.length - 1].ay * H * 0.5;
    const lean = randomUnit(random).setY(0).multiplyScalar(name === 'pine' ? 0.06 : 0.015);
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const y = t * topY;
      const wander = name === 'pine' ? 0.12 * Math.sin(i * 1.7 + variant) : 0.03;
      points.push(new T.Vector3(lean.x * y + wander * (random() - 0.5), y, lean.z * y + wander * (random() - 0.5)));
      radii.push(R * (1.35 - (1.35 - 0.12) * t));
    }
    wood.tube(points, radii, 32);
    for (let i = 3; i < steps; i++) {
      const a = i * 2.4 + variant;
      const tip = points[i].clone().add(new T.Vector3(Math.cos(a), 0.48, Math.sin(a)).multiplyScalar(W * 0.08));
      wood.tube([points[i], tip], [R * 0.43, R * 0.13], 20);
    }
  } else {
    // Scaffold species: trunk to the fork at `trunk × H`, then short limbs angled up into the main mass.
    const top = shape.trunk * H;
    const lean = randomUnit(random).setY(0).multiplyScalar(0.03);
    const trunkPts = [0, 0.35, top * 0.55, top].map(y => new T.Vector3(lean.x * y, y, lean.z * y));
    wood.tube(trunkPts, [R * 1.35, R * 1.12, R * 0.97, R * 0.82], 32);
    // Scaffold limbs: each starts at the fork, angled 30° above the horizontal, reaching into blob 0 so the exposed centre-line
    // segment outside the crown stays under 0.15 W (checked in scripts/check_tree_shapes.mjs).
    const turn = random() * Math.PI * 2;
    const reach = shape.limbReach * H;
    for (let i = 0; i < shape.limbs; i++) {
      const a = turn + (i / shape.limbs) * Math.PI * 2 + (random() - 0.5) * 0.4;
      const tilt = Math.PI / 6 + (random() - 0.5) * 0.25;
      const dir = new T.Vector3(Math.cos(a) * Math.cos(tilt), Math.sin(tilt), Math.sin(a) * Math.cos(tilt));
      const from = trunkPts[3].clone();
      const to = from.clone().addScaledVector(dir, reach);
      wood.tube([from, to], [R * 0.6, R * 0.32], 20);
    }
  }

  const crown = new Crown(shape.leader ? H * 0.5 : shape.trunk * H);
  for (const b of shape.blobs) {
    const cx = b.cx * W, cy = b.cy * H, cz = b.cz * W;
    const ax = b.ax * W, ay = b.ay * H, az = b.az * W;
    crown.addMass(cx, cy, cz, ax, ay, az, random);
  }

  const model = {wood: wood.geometry(), leaves: crown.geometry(), shape};
  models.set(key, model);
  return model;
}

export type ShrubForm = 'ball' | 'hedge';
const shrubs = new Map<string, {twigs: T.BufferGeometry; core: T.BufferGeometry; leaves: T.BufferGeometry}>();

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
    crown.addMass(0, b * 0.85, 0, a, b, a, random);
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
      twigs.tube([new T.Vector3(x, 0, z), fork], [0.025, 0.016], 12);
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

/**
 * The wool crown material: a sheen-free felt, darker in the inner colour band, contracting as leaves fall through the
 * autumn. Takes `snow` for the top-facing white cover and leaves season per instance (see raceTrees.ts: aState, aMain, aPatch,
 * aBlossom). A soft seam line runs round the mass for the 検収 close-up read.
 */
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
        }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        bool flower = vCard.y < vBloom;
        if (vLeaf <= 0.0) discard;
        float patchy = smoothstep(0.3, 0.7, 0.6 * leafNoise(vSpot) + 0.4 * vCard.z);
        diffuseColor.rgb *= flower ? vBlossom : mix(vMain, vPatch, patchy);
        // Seam lines: a thin dark band running round the mass, like the stitches on a cotton model.
        float ring = vLocal.y * 0.52 + vLocal.x * 0.19 + 0.11 * sin(vLocal.z * 1.7);
        float stitch = 1.0 - 0.22 * (1.0 - smoothstep(0.0, 0.036, abs(fract(ring) - 0.5)));
        diffuseColor.rgb *= stitch * (0.92 + 0.16 * leafNoise(vLocal * vec3(38., 95., 38.)));
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.86, 0.88, 0.9), uSnow * smoothstep(0.15, 0.75, vUp));`);
  };
  material.customProgramCacheKey = () => 'wool-crown';
  return material;
}

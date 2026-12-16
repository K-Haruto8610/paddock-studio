import * as T from 'three';
import type {TrackModel} from './trackGeometry';
import {seeded} from './scenery';
import {foliage, type Foliage, type Species} from './raceSeason';
import {chainShader} from './surfaceFinish';
import {AVENUE_LINES, avenueRuns, walkRuns, type AvenueSite} from './raceAvenue';
import {foliageMaterial, SHAPES, TREE_TYPES, treeModel, type Fabric, type TreeShape} from './treeModels';
import {chooseTypes, SHAPE_SEED} from './treeTypes';

/**
 * One planted tree. `id` is its planting ID (row or wood block, and its place there); `line` the line its type is chosen
 * on, `along` its place in course order on that line; `variant` its type (0, 1, 2 = A, B, C; app/treeTypes.ts).
 */
export type Tree = {id: string; line: string; along: number; position: T.Vector3; height: number; width: number;
  species: Species; shape: TreeShape; variant: number; jitter: number; tilt: number};

/** Types per shape (separate silhouettes, app/treeShapes.json). */
export const VARIANTS = TREE_TYPES;

const WOOD_MIX: [Species, number][] = [['evergreen', 0.45], ['zelkova', 0.22], ['maple', 0.12], ['cherry', 0.13], ['ginkgo', 0.08]];

/** Bark colour of each shape (multiplies the procedural bark texture): grey zelkova, dark cherry, red-brown pine. */
export const BARK: Record<TreeShape, string> = {
  zelkova: '#9a8f80', ginkgo: '#7d7264', cherry: '#5a4639', maple: '#8a8272', camphor: '#6e6253', pine: '#8c6650',
};
function pick(r: number): Species {
  for (const [species, share] of WOOD_MIX) if ((r -= share) < 0) return species;
  return 'evergreen';
}

/** Evergreens are camphor (クスノキ) or, one in three, pine (マツ); the others are their own shape. */
const shapeOf = (species: Species, r: number): TreeShape =>
  species === 'evergreen' ? (r < 0.67 ? 'camphor' : 'pine') : species;

/**
 * Where the trees stand. Two kinds of planting, as round a real course:
 * - avenues (並木): two even rows along a promenade just outside the outermost rail (app/raceAvenue.ts), the first row
 *   2 m from it, one species to a stretch, every 8.5 m along the ground (so the rows stay even round the turns). One tree
 *   in sixteen is a younger replacement, smaller than its neighbours;
 * - woods: mixed groves further out, mostly evergreen, three deep, leaning a little more.
 * Neither stands on ground the site keeps clear (the main stand and its apron).
 */
export function plantTrees(site: AvenueSite, track: TrackModel, ground: (p: T.Vector3) => T.Vector3, shapeSeed: number) {
  const trees: Tree[] = [];
  for (const [row, offset] of [AVENUE_LINES.front, AVENUE_LINES.back].entries()) {
    const random = seeded(9011 + row * 31);
    for (const {at, species, index} of walkRuns(avenueRuns(site, offset), 8.5, row ? 8.5 : 4.25)) {
      const shape = shapeOf(species, 0);
      const {height, width} = SHAPES[shape];
      const young = random() < 1 / 16 ? 0.62 + 0.15 * random() : 1;
      random();   // the old variant draw: kept so every later value is unchanged (the type is chosen below)
      trees.push({id: `row${row}:${index}`, line: `row${row}`, along: index, position: ground(at), species, shape, variant: -1,
        jitter: (random() - 0.5) * 8, tilt: 0.035 * random(),
        height: height * young * (0.92 + 0.16 * random()), width: width * young * (0.92 + 0.16 * random())});
    }
  }
  const clear = (p: T.Vector3) => !site.keepOut.some(out => out(p));
  for (let segment = 0; segment < 96; segment++) {
    const random = seeded(7283 + segment * 457);
    const distance = track.lap * segment / 96;
    for (const lane of [track.width + 168, track.width + 186, track.width + 204]) {
      for (let i = 0; i < 2; i++) {
        const species = pick(random());
        const shape = shapeOf(species, random());
        const {height, width} = SHAPES[shape];
        const size = 0.75 + 0.5 * random();
        const along = distance + (random() - 0.5) * 22;
        const at = track.sample(along, lane + random() * 16).point;
        random();   // the old variant draw (see above)
        const tree = {id: `wood${segment}:${lane - track.width}:${i}`, line: `wood${segment}`, along, position: ground(at),
          species, shape, variant: -1, jitter: (random() - 0.5) * 14, tilt: 0.07 * random(),
          height: height * size, width: width * size * (0.85 + 0.3 * random())};
        if (clear(at)) trees.push(tree);
      }
    }
  }
  assignTypes(trees, site, shapeSeed);
  return trees;
}

/** The site's key for the shape choice: the laps of the courses drawn, the same for every race at a venue. */
const siteKey = (site: AvenueSite) => site.tracks.map(t => t.lap.toFixed(1)).sort().join('+');

/**
 * Types for every tree (app/treeTypes.ts): per line (avenue row, wood block) and shape, in course order. An avenue row
 * counts as a ring when its last tree stands within 1.5 places of its first. In the back row, the nearest front-row tree
 * of the same shape's type is tried last.
 */
function assignTypes(trees: Tree[], site: AvenueSite, seed: number) {
  const lines = new Map<string, Tree[]>();
  for (const tree of trees) lines.set(tree.line, [...(lines.get(tree.line) ?? []), tree]);
  const front = lines.get('row0') ?? [];
  for (const [line, members] of [...lines].sort(([a], [b]) => a.localeCompare(b))) {
    const ordered = [...members].sort((a, b) => a.along - b.along || a.id.localeCompare(b.id));
    const ring = line.startsWith('row') && ordered.length > 2 &&
      ordered[0].position.distanceTo(ordered[ordered.length - 1].position) < 1.5 * 8.5;
    for (const shape of new Set(ordered.map(t => t.shape))) {
      const lifted = ordered.filter(t => t.shape === shape);
      const avoid = lifted.map(t => {
        if (line !== 'row1') return undefined;
        let best: Tree | undefined, bd = Infinity;
        for (const f of front) {
          const d = f.position.distanceToSquared(t.position);
          if (f.shape === shape && d < bd) { bd = d; best = f; }
        }
        return best?.variant;
      });
      const types = chooseTypes(`${siteKey(site)}|${line}|${shape}`, lifted.map(t => t.id), ring, seed, avoid);
      lifted.forEach((t, k) => { t.variant = types[k]; });
    }
  }
}

/**
 * The last layout planted, on `globalThis.paddockTreeLayout`, with the planting function, for the layout checks
 * (scripts/check_tree_layout.mjs). Read only by the checks.
 */
export type TreeLayoutRecord = {site: AvenueSite; track: TrackModel; ground: (p: T.Vector3) => T.Vector3; trees: Tree[];
  plant: typeof plantTrees};

/**
 * What the camera looks at, for the trees to step aside: the avenue stands 2 m from the rail, between the course and a
 * camera outside it. Each frame the scene sets `from` (the camera) and `to` (the field's centre); `reach` is how far
 * the view of the field widens toward it (its half spread).
 */
export type TreeSight = {from: T.Vector3; to: T.Vector3; reach: number};

/**
 * Fades out (by dithering, so it stays in the opaque pass) a tree that stands between the camera and the field and is tall
 * enough to cut the view of it, or that the camera is inside: as broadcast pictures leave out what stands in front of
 * the lens. Its shadow stays. `size` is the shape's nominal height and width; each instance's own comes from its scale.
 */
function sightFade<M extends T.Material>(material: M, sight: TreeSight, size: {height: number; width: number}) {
  return chainShader(material, 'tree-sight', shader => {
    shader.uniforms.uSightFrom = {value: sight.from};
    shader.uniforms.uSightTo = {value: sight.to};
    shader.uniforms.uSightReach = {get value() { return sight.reach; }};
    shader.uniforms.uTreeSize = {value: new T.Vector2(size.height, size.width)};
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>
        uniform vec3 uSightFrom;
        uniform vec3 uSightTo;
        uniform float uSightReach;
        uniform vec2 uTreeSize;
        varying float vSightHide;`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        vSightHide = 0.0;
        #ifdef USE_INSTANCING
          vec3 treeBase = (modelMatrix * instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
          float treeTop = treeBase.y + uTreeSize.x * length(instanceMatrix[1].xyz);
          float crown = 0.5 * uTreeSize.y * length(instanceMatrix[0].xyz);
          vec2 view = uSightTo.xz - uSightFrom.xz;
          float along = dot(treeBase.xz - uSightFrom.xz, view) / max(dot(view, view), 1.0);
          float off = length(uSightFrom.xz + view * clamp(along, 0.0, 1.0) - treeBase.xz);
          float reach = crown + 1.5 + uSightReach * clamp(along, 0.0, 1.0);
          // The lowest line of sight, to the horses' feet: hidden only if the tree reaches up into it.
          float lineY = mix(uSightFrom.y, uSightTo.y - 2.0, clamp(along, 0.0, 1.0));
          float between = step(0.0, along) * (1.0 - smoothstep(0.97, 1.03, along));
          float across = 1.0 - smoothstep(reach, reach + 2.0, off);
          float under = 1.0 - smoothstep(treeTop, treeTop + 1.5, lineY);
          float inside = 1.0 - smoothstep(crown + 2.0, crown + 4.0, length(treeBase.xz - uSightFrom.xz));
          vSightHide = max(between * across * under, inside * step(uSightFrom.y, treeTop + 2.0));
        #endif`)
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
        varying float vSightHide;`)
      .replace('void main() {', `void main() {
        if (vSightHide > 0.001 && fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) < vSightHide) discard;`);
  });
}

/**
 * Tufts share their geometry, with seasonal colours and bloom per instance. `noise` gives each instance two values in
 * [0, 1) (its light and its spot pattern): a seed for a stream in instance order, or a function of the instance.
 */
export function leafInstances(cards: T.BufferGeometry, snow: number, looks: Foliage[], matrices: T.Matrix4[],
  noise: number | ((k: number) => [number, number]), fabric: Fabric) {
  const geometry = cards.clone();
  const n = looks.length;
  const state = new Float32Array(n * 4);
  const main = new Float32Array(n * 3), patch = new Float32Array(n * 3), blossom = new Float32Array(n * 3);
  const random = typeof noise === 'number' ? seeded(noise) : null;
  looks.forEach((look, i) => {
    const [light, spot] = random ? [random(), random()] : (noise as (k: number) => [number, number])(i);
    // A little more or less light and saturation from plant to plant.
    const vary = 0.9 + 0.2 * light;
    state.set([look.leaf, look.twig, look.bloom, spot], i * 4);
    main.set([look.main.r * vary, look.main.g * vary, look.main.b * vary], i * 3);
    patch.set([look.patch.r * vary, look.patch.g * vary, look.patch.b * vary], i * 3);
    blossom.set([look.blossom.r, look.blossom.g, look.blossom.b], i * 3);
  });
  geometry.setAttribute('aState', new T.InstancedBufferAttribute(state, 4));
  geometry.setAttribute('aMain', new T.InstancedBufferAttribute(main, 3));
  geometry.setAttribute('aPatch', new T.InstancedBufferAttribute(patch, 3));
  geometry.setAttribute('aBlossom', new T.InstancedBufferAttribute(blossom, 3));
  const mesh = new T.InstancedMesh(geometry, foliageMaterial(snow, fabric), n);
  matrices.forEach((m, i) => mesh.setMatrixAt(i, m));
  mesh.computeBoundingSphere();
  return mesh;
}

export function barkMaterial() {
  const material = new T.MeshStandardMaterial({roughness: 1});
  chainShader(material, 'wrapped-trunks', shader => {
    shader.vertexShader = 'varying vec2 vWrap;\n' + shader.vertexShader.replace(
      '#include <begin_vertex>', '#include <begin_vertex>\n vWrap = uv;');
    shader.fragmentShader = 'varying vec2 vWrap;\n' + shader.fragmentShader.replace(
      '#include <color_fragment>', `#include <color_fragment>
      float band = vWrap.y * 5.0 - vWrap.x;
      float edge = max(fwidth(band), 0.02);
      diffuseColor.rgb *= 1.0 - 0.16 * (1.0 - smoothstep(0.0, edge + 0.05, abs(fract(band) - 0.5)))
        * (1.0 - smoothstep(0.1, 0.5, edge));`);
  });
  return material;
}

/**
 * The trees round the course, dressed for the race day (`day` of the year) and the weather's snow cover: for each shape and
 * layout, one instanced skeleton of bark and one of wool tufts (seasonal leaves or blossom).
 */
export function addTrees(scene: T.Scene, site: AvenueSite, track: TrackModel, ground: (p: T.Vector3) => T.Vector3,
  day: number, snow: number) {
  const trees = plantTrees(site, track, ground, SHAPE_SEED);
  (globalThis as {paddockTreeLayout?: TreeLayoutRecord}).paddockTreeLayout = {site, track, ground, trees, plant: plantTrees};
  const wind = {value: 0};
  const sight: TreeSight = {from: new T.Vector3(0, 1e4, 0), to: new T.Vector3(), reach: 14};
  const groups = new Map<string, number[]>();
  trees.forEach((tree, i) => {
    const key = `${tree.shape}:${tree.variant}`;
    groups.set(key, [...(groups.get(key) ?? []), i]);
  });
  // Per-tree values from the tree's own index, so they never depend on how the trees are grouped by type.
  const own = (i: number, k: number) => seeded(2203 + i * 7 + k)();
  const instance = new T.Object3D();
  const matrices = trees.map(({position, height, width, shape, tilt}, i) => {
    const nominal = SHAPES[shape];
    instance.position.copy(position);
    instance.rotation.set(0, 0, 0);
    // Turned any way round, leaning a little toward a random side.
    instance.rotateY(i * 2.39996);
    instance.rotateX(tilt * Math.cos(i * 1.3));
    instance.rotateZ(tilt * Math.sin(i * 1.3));
    instance.scale.set(width / nominal.width, height / nominal.height, width / nominal.width);
    instance.updateMatrix();
    return instance.matrix.clone();
  });
  const woods = new Map<TreeShape, T.MeshStandardMaterial>();
  for (const [key, members] of groups) {
    const [shape, variant] = key.split(':') as [TreeShape, string];
    const model = treeModel(shape, Number(variant));
    if (!woods.has(shape)) woods.set(shape, sightFade(barkMaterial(), sight, SHAPES[shape]));
    const bark = new T.InstancedMesh(model.wood, woods.get(shape)!, members.length);
    const tint = new T.Color();
    members.forEach((tree, k) => {
      bark.setMatrixAt(k, matrices[tree]);
      tint.set(BARK[shape]).multiplyScalar(0.88 + 0.24 * own(tree, 0));
      bark.setColorAt(k, tint);
    });
    bark.computeBoundingSphere();
    bark.name = `tree-bark-${key}`;
    const looks = members.map(tree => foliage(trees[tree].species, day, trees[tree].jitter));
    // A bare deciduous tree draws no crown at all (STYLE_GUIDE「季節と枝」): its instance is scaled to nothing.
    const bare = new T.Matrix4().makeScale(0, 0, 0);
    const leaves = leafInstances(model.leaves, snow, looks,
      members.map((tree, k) => looks[k].leaf <= 0 && looks[k].bloom <= 0 ? bare : matrices[tree]),
      k => [own(members[k], 1), own(members[k], 2)], SHAPES[shape].form === 'dome' ? 'leaf' : 'boa');
    leaves.name = `tree-leaves-${key}`;
    sightFade(leaves.material as T.Material, sight, SHAPES[shape]);
    chainShader(leaves.material as T.Material, 'leaf-breeze', shader => {
      shader.uniforms.uBreezeTime = wind;
      shader.vertexShader = 'uniform float uBreezeTime;\n' + shader.vertexShader.replace(
        '#include <begin_vertex>', `#include <begin_vertex>
        float breezePhase = dot(instanceMatrix[3].xz, vec2(0.054,0.039));
        float gust = sin(uBreezeTime * 1.45 + breezePhase + position.y * 0.27);
        float tremor = sin(uBreezeTime * 4.3 + breezePhase + dot(position.xz,vec2(1.6,1.3)));
        transformed.xz += vec2(0.07,0.04) * (gust + 0.26 * tremor) * smoothstep(0., 4., position.y);`);
    });
    scene.add(bark, leaves);
  }
  return {count: trees.length, sight, wind};
}

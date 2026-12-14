import * as T from 'three';
import type {Ground, GroundHit} from './courseGround';
import type {RaceRoute} from './raceRoutes';
import type {TrackModel, TrackPoint} from './trackGeometry';
import {hoofCount, hoofSpot, stridePhase} from './plushHorse';
import {HORSE_SCALE} from './raceLayout';
import {STRIDE_LENGTH, type Kick} from './closingKick';
import {seeded} from './scenery';
import {type BladeField, bladeMaterial, bladeMesh, emptyBladeField, grassUniforms, mowBand, scatterBlade} from './surfaceDetail';
import {feltReflection} from './courseFelt';
import {wetMaterial} from './raceWeather';
import {NO_WEAR, wearAt, type TurfWear} from './turfWear';

/**
 * Blades on worn turf (app/turfWear.ts): none where the soil is bare, short, flattened and darker where it is trampled.
 * Blade `i` of `field`, standing at world (x, z) `lane` metres off the inside rail.
 */
function wearBlade(field: BladeField, i: number, x: number, z: number, lane: number, wear: TurfWear) {
  if (wear.amount <= 0) return;
  const {trampled, bare} = wearAt(x, z, lane, wear);
  field.blade[i * 4 + 1] *= bare > 0.4 ? 0 : (1 - bare) * (1 - 0.7 * trampled);
  field.blade[i * 4 + 2] += 0.6 * trampled;
  field.blade[i * 4 + 3] -= 0.16 * trampled + 0.2 * bare;
}

// Standing grass on the course a race is run on. A whole course would take tens of millions of
// blades, so they stand only around the field: the course is cut into short stretches along the
// race's route, and the stretches near the horses are grown as the field reaches them.

/** Metres of route covered by one stretch of blades. */
const STRETCH = 10;
/** Blades per square metre. */
const DENSITY = 130;
/** Blades reach this far ahead of the leader and behind the last horse (fading in over the last metres). */
const MARGIN = 32;
/** Longest run of course that carries blades; a field strung out further loses them at the back. */
const MAX_SPAN = 150;
/** The route is sampled on a grid this fine and each blade placed between the samples (for where it stands, not how high). */
const GRID_ALONG = 5;
const GRID_ACROSS = 4;
/** Stretches are grown this many metres before the blades' range reaches them. */
const PREPARE = 40;
/** Blades prepared at each 60 Hz tick, ahead of the visible range. */
const BLADES_PER_TICK = 3200;

/** Fibre colours: the mean of the turf under them (app/scenery.ts turfTexture, groundTexture), so the pile reads as one cloth. */
const COURSE_PILE = '#638a42', LAWN_PILE = '#6b8345';

/**
 * Felt pile: short fibres dyed like the cloth they stand on. Long grass takes its looks from blades that differ in hue,
 * in light and from root to tip; on fibres this short the same differences leave only the bright tips showing, as specks.
 * Near-field meshes stream in after the scene traversals, so all three grass passes get their felt and wet finish here.
 */
function pileMaterial(uniforms: Parameters<typeof bladeMaterial>[0], colour: string, wet: number) {
  const material = bladeMaterial(uniforms);
  material.color.set(colour);
  material.roughness = 1;
  material.envMapIntensity = feltReflection(wet);
  material.userData.turf = material.userData.finished = true;
  wetMaterial(material, wet);
  const base = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    base.call(material, shader, renderer);
    const swap = (source: string, from: string, to: string) => {
      if (!source.includes(from)) throw Error('Felt pile: the blade shader no longer contains ' + from);
      return source.replace(from, to);
    };
    let vertex = shader.vertexShader;
    // Nearly the cloth's own normal: a low sun would otherwise light one fibre fully and leave the next one dark.
    vertex = swap(vertex, '(fract(aLay.w * 7.31) - 0.5) * 1.1;', '(fract(aLay.w * 7.31) - 0.5) * 0.16;');
    vertex = swap(vertex, 'vec3(bendN.x * 0.7 + faceN.x, 1.0, bendN.y * 0.7 + faceN.y)', 'vec3(bendN.x * 0.12 + faceN.x, 1.0, bendN.y * 0.12 + faceN.y)');
    vertex = swap(vertex, 'mix(vec3(0.3, 0.38, 0.26), vec3(1.1, 1.16, 0.92), sqrt(t)) * hue * tipHue', 'mix(0.92, 1.03, t) * mix(vec3(1.0), hue, 0.12)');
    vertex = swap(vertex, 'position.x * 0.0340', 'position.x * 0.0180');
    shader.vertexShader = vertex;
    // Wool lets far less light through than a leaf.
    const fragment = swap(shader.fragmentShader, '(0.05 + 0.16 * vTip)', '(0.01 + 0.02 * vTip)');
    // The warm tint and edge light app/courseFelt.ts gives the cloth, seen at the cloth's angle.
    shader.fragmentShader = swap(fragment, '#include <opaque_fragment>', `
        float rim = 1.0 - abs(dot((viewMatrix * vec4(0.0, 1.0, 0.0, 0.0)).xyz, geometryViewDir));
        outgoingLight *= vec3(1.06, 1.01, 0.93);
        outgoingLight += (0.15 * outgoingLight + vec3(0.036, 0.028, 0.019)) * rim * rim;
        #include <opaque_fragment>`);
  };
  return material;
}

/** Scatters fibre `i`, with a slight shade of its own on top of the mowing stripe of the cloth (turfTexture's 9%). */
function scatterFibre(field: BladeField, i: number, rand: () => number, band: number) {
  scatterBlade(field, i, rand);
  field.blade[i * 4 + 3] = 0.3 * field.blade[i * 4 + 3] + 0.09 * band;
}

export type RaceGrass = ReturnType<typeof addRaceGrass>;

/** Sparse blades continue over the visible lap beyond the dense stand around the horses. */
export function addDistantGrass(scene: T.Scene, track: TrackModel, ground: Ground, uniforms: ReturnType<typeof grassUniforms>,
  wear: TurfWear = NO_WEAR) {
  const material = pileMaterial({...uniforms, uFrom: {value: -1e6}, uTo: {value: 1e6}}, COURSE_PILE, wear.wet);
  const group = new T.Group();
  scene.add(group);
  const bounds = new T.Box3();
  const hit: GroundHit = {y: 0, normal: new T.Vector3(), dirt: false};
  const segmentLength = 30;
  for (let start = 0, segment = 0; start < track.lap; start += segmentLength, segment++) {
    const length = Math.min(segmentLength, track.lap - start);
    const random = seeded(5689 + segment * 7919);
    const field = emptyBladeField(Math.ceil(length * track.width * 6));
    bounds.makeEmpty();
    for (let i = 0; i < field.count; i++) {
      const at = start + length * random();
      const lane = track.width * random();
      const {point, tangent} = track.sample(at, lane);
      const found = ground(point.x, point.z, hit, point.y);
      if (found) point.y = hit.y;
      bounds.expandByPoint(point);
      field.root.set(point.toArray(), i * 3);
      if (found) field.up.set([hit.normal.x, hit.normal.z], i * 2);
      const band = mowBand(lane);
      field.lay.set([tangent.x * band, tangent.z * band, at, 0], i * 4);
      scatterFibre(field, i, random, band);
      wearBlade(field, i, point.x, point.z, lane, wear);
    }
    const mesh = bladeMesh(field, material);
    mesh.geometry.boundingSphere = bounds.getBoundingSphere(new T.Sphere());
    mesh.geometry.boundingSphere.radius += 1;
    mesh.frustumCulled = true;
    mesh.renderOrder = segment + 500;
    group.add(mesh);
  }
  return () => {
    group.traverse(object => { if (object instanceof T.Mesh) object.geometry.dispose(); });
    group.removeFromParent();
    material.dispose();
  };
}

/**
 * Grass over lanes 0..width of `route`, grown around the field by `update`. Each blade takes its
 * height and lean from `ground`, the surface as drawn, so it stands on the course even on a slope.
 */
export function addRaceGrass(scene: T.Scene, route: RaceRoute, width: number, ground: Ground, wear: TurfWear = NO_WEAR) {
  const uniforms = grassUniforms();
  uniforms.uHeight.value = 0.055;
  uniforms.uWind.value = 0.08;
  const material = pileMaterial(uniforms, COURSE_PILE, wear.wet);
  const pressure = turfPressure(material);
  const group = new T.Group();
  scene.add(group);
  const stretches = new Map<number, T.Mesh>();

  /** A stretch being grown: its blades are placed a part at a time. */
  type Growing = {k: number; field: BladeField; rand: () => number; grid: TrackPoint[][]; done: number};
  const p = new T.Vector3(),
    q = new T.Vector3(),
    t = new T.Vector3(),
    hit: GroundHit = {y: 0, normal: new T.Vector3(0, 1, 0), dirt: false};

  const begin = (k: number): Growing => ({
    k,
    field: emptyBladeField(Math.round(DENSITY * STRETCH * width)),
    // Seeded by the stretch, so seeking back or recording twice grows the same grass.
    rand: seeded(9001 + k * 7919),
    grid: Array.from({length: GRID_ALONG + 1}, (_, i) =>
      Array.from({length: GRID_ACROSS + 1}, (_, j) =>
        route.sample(k * STRETCH + (i / GRID_ALONG) * STRETCH, (j / GRID_ACROSS) * width),
      ),
    ),
    done: 0,
  });

  /** Places the next `count` blades of a stretch. */
  const place = (g: Growing, count: number) => {
    const {field, rand, grid} = g,
      from = g.k * STRETCH,
      end = Math.min(field.count, g.done + count);
    for (let n = g.done; n < end; n++) {
      const a = rand(),
        l = rand(),
        fi = a * GRID_ALONG,
        fj = l * GRID_ACROSS,
        i = Math.min(GRID_ALONG - 1, Math.floor(fi)),
        j = Math.min(GRID_ACROSS - 1, Math.floor(fj));
      p.lerpVectors(grid[i][j].point, grid[i][j + 1].point, fj - j);
      q.lerpVectors(grid[i + 1][j].point, grid[i + 1][j + 1].point, fj - j);
      p.lerp(q, fi - i);
      t.lerpVectors(grid[i][j].tangent, grid[i + 1][j].tangent, fi - i).setY(0).normalize();
      // The same bands as the mowing stripes painted on the turf texture.
      const band = mowBand(l * width);
      // The route is curved and sampled on its own grid, the ribbon is straight between its own
      // samples: the height comes from the ribbon, and the route's only says which one is meant.
      // A blade the ribbon does not reach (none should be) keeps the route's height.
      const found = ground(p.x, p.z, hit, p.y + 0.02);
      field.root[n * 3] = p.x;
      field.root[n * 3 + 1] = found ? hit.y : p.y + 0.02;
      field.root[n * 3 + 2] = p.z;
      if (found) {
        field.up[n * 2] = hit.normal.x;
        field.up[n * 2 + 1] = hit.normal.z;
      }
      field.lay[n * 4] = t.x * band;
      field.lay[n * 4 + 1] = t.z * band;
      field.lay[n * 4 + 2] = from + a * STRETCH;
      scatterFibre(field, n, rand, band);
      wearBlade(field, n, p.x, p.z, l * width, wear);
    }
    g.done = end;
  };

  const stand = (g: Growing) => {
    const mesh = bladeMesh(g.field, material);
    mesh.renderOrder = g.k + 1;
    stretches.set(g.k, mesh);
    group.add(mesh);
  };
  /** The stretch being grown ahead of the field, a little each frame. */
  let ahead: Growing | null = null;

  return {
    uniforms, pressure,
    /**
     * Keeps blades standing from behind the last horse (`rear`) to ahead of the leader (`front`),
     * both distances along the route. `show` false hides them (the camera is too far to see blades).
     */
    update(rear: number, front: number, show: boolean, ticks: number) {
      group.visible = show;
      if (!show) return;
      const to = front + MARGIN,
        from = Math.max(rear - MARGIN, to - MAX_SPAN);
      uniforms.uFrom.value = from;
      uniforms.uTo.value = to;
      const first = Math.max(0, Math.floor(from / STRETCH)),
        last = Math.floor(to / STRETCH),
        // Placing a stretch's blades takes tens of milliseconds, a visible hitch if done in one
        // frame. The stretches the field is running towards are grown before they are needed,
        // a part of them each frame; blades there have no height yet, so nothing shows.
        prepared = Math.floor((to + PREPARE) / STRETCH);
      for (const [k, mesh] of stretches)
        if (k < first || k > last) {
          group.remove(mesh);
          mesh.geometry.dispose();
          stretches.delete(k);
        }
      if (ahead && (ahead.k < first || ahead.k > prepared)) ahead = null;
      // Anything missing where blades already stand (the start, a seek) cannot wait.
      for (let k = first; k <= last; k++)
        if (!stretches.has(k)) {
          const g = ahead?.k === k ? ahead : begin(k);
          if (g === ahead) ahead = null;
          place(g, g.field.count);
          stand(g);
        }
      if (!ahead && last < prepared && ticks > 0) ahead = begin(last + 1);
      if (ahead) place(ahead, ticks * BLADES_PER_TICK);
    },
    dispose() {
      pressure.map.dispose();
      for (const mesh of stretches.values()) mesh.geometry.dispose();
      stretches.clear();
      group.clear();
      material.dispose();
    },
  };
}

/** Metres per side of one tile of verge grass. */
const VERGE_TILE = 16;
/** Verge blades per square metre: thinner than the course, which is looked at from close by. */
const VERGE_DENSITY = 24;
/** Verge grass stands this far around the camera's focus (the field). */
const VERGE_RADIUS = 64;

/**
 * Grass on all the ground that is not a course surface: the infield, the banks and the land outside the rails.
 * Tiles around `update`'s centre are grown (seeded by the tile, so a seek or a second recording grows the same
 * grass) and dropped once the field has moved on. Course turf stands blades too, except the lanes of the race's own turf (`ownTurf`),
 * which carry denser ones; dirt stays bare.
 */
export function addVergeGrass(scene: T.Scene, heightAt: (x: number, z: number) => number, ground: Ground, ownTurf: boolean, wet: number,
  /** Ground that is paved or built on (the main stand and its apron): no blades there. */
  paved: (x: number, z: number) => boolean = () => false) {
  const uniforms = grassUniforms();
  uniforms.uHeight.value = 0.055;
  uniforms.uWind.value = 0.08;
  const material = pileMaterial(uniforms, LAWN_PILE, wet);
  const group = new T.Group();
  scene.add(group);
  const tiles = new Map<string, T.Mesh>();
  const hit: GroundHit = {y: 0, normal: new T.Vector3(0, 1, 0), dirt: false};

  const grow = (i: number, j: number) => {
    const rand = seeded(31337 + i * 7919 + j * 104729),
      field = emptyBladeField(Math.round(VERGE_DENSITY * VERGE_TILE * VERGE_TILE));
    let n = 0;
    for (let k = 0; k < field.count; k++) {
      const x = (i + rand()) * VERGE_TILE,
        z = (j + rand()) * VERGE_TILE;
      scatterFibre(field, n, rand, 0);
      // Turf of the courses the race is not run on (every course, when it is run on dirt) is grass too.
      const found = ground(x, z, hit);
      if (found && (ownTurf || hit.dirt)) continue;
      if (!found && paved(x, z)) continue;
      field.root[n * 3] = x;
      field.root[n * 3 + 1] = found ? hit.y : heightAt(x, z) + 0.03;
      field.root[n * 3 + 2] = z;
      if (found) {
        field.up[n * 2] = hit.normal.x;
        field.up[n * 2 + 1] = hit.normal.z;
      }
      // Unmown: no lean along a course.
      field.lay[n * 4] = 0;
      field.lay[n * 4 + 1] = 0;
      field.lay[n * 4 + 2] = 0;
      n++;
    }
    field.count = n;
    const mesh = bladeMesh(field, material);
    mesh.frustumCulled = true;
    mesh.geometry.boundingSphere = new T.Sphere(
      new T.Vector3((i + 0.5) * VERGE_TILE, heightAt((i + 0.5) * VERGE_TILE, (j + 0.5) * VERGE_TILE), (j + 0.5) * VERGE_TILE),
      VERGE_TILE * 0.75 + 10,
    );
    mesh.renderOrder = 300;
    return mesh;
  };

  return {
    uniforms,
    update(centre: T.Vector3, show: boolean) {
      group.visible = show;
      if (!show) return;
      const r = Math.ceil(VERGE_RADIUS / VERGE_TILE),
        ci = Math.floor(centre.x / VERGE_TILE),
        cj = Math.floor(centre.z / VERGE_TILE);
      const wanted = new Set<string>();
      for (let i = ci - r; i <= ci + r; i++)
        for (let j = cj - r; j <= cj + r; j++) {
          if (Math.hypot((i + 0.5) * VERGE_TILE - centre.x, (j + 0.5) * VERGE_TILE - centre.z) > VERGE_RADIUS) continue;
          const key = `${i},${j}`;
          wanted.add(key);
          if (!tiles.has(key)) {
            const mesh = grow(i, j);
            tiles.set(key, mesh);
            group.add(mesh);
          }
        }
      for (const [key, mesh] of tiles)
        if (!wanted.has(key)) {
          group.remove(mesh);
          mesh.geometry.dispose();
          tiles.delete(key);
        }
    },
    dispose() {
      for (const mesh of tiles.values()) mesh.geometry.dispose();
      tiles.clear();
      group.removeFromParent();
      material.dispose();
    },
  };
}

/** Rebuild the most recent hoof impressions analytically so pauses and reverse seeks need no simulation history. */
function turfPressure(material: T.MeshStandardMaterial) {
  const side = 512, pixelsPerMetre = 8;
  const cells = new Uint8Array(side * side);
  const map = new T.DataTexture(cells, side, side, T.RedFormat);
  map.magFilter = map.minFilter = T.LinearFilter;
  map.needsUpdate = true;
  const origin = new T.Vector2();
  const world = new T.Vector3(), spot = {x: 0, z: 0};
  const base = material.onBeforeCompile;
  material.customProgramCacheKey = () => 'turf-pressure';
  material.onBeforeCompile = (shader, renderer) => {
    base.call(material, shader, renderer);
    shader.uniforms.hoofPressure = {value: map};
    shader.uniforms.printOrigin = {value: origin};
    shader.vertexShader = 'uniform sampler2D hoofPressure; uniform vec2 printOrigin;\n' + shader.vertexShader
      .replace('float len = uHeight * aBlade.y * grown;', `
        vec2 stamp = (aRoot.xz - printOrigin) / ${(side / pixelsPerMetre).toFixed(1)};
        float loadAtRoot = all(lessThan(abs(stamp), vec2(0.49))) ? texture2D(hoofPressure, stamp + 0.5).r : 0.;
        float len = uHeight * aBlade.y * grown * (1.0 - 0.8 * loadAtRoot);`)
      .replace(' * patchTone;', ' * patchTone * (1.0 - 0.21 * loadAtRoot);');
  };
  function stamp(strength: number) {
    const x = (world.x - origin.x) * pixelsPerMetre + side / 2 - 0.5;
    const y = (world.z - origin.y) * pixelsPerMetre + side / 2 - 0.5;
    for (let j = Math.max(0, Math.floor(y)-3); j <= Math.min(side-1, y+3); j++)
      for (let i = Math.max(0, Math.floor(x)-3); i <= Math.min(side-1, x+3); i++) {
        const r2 = (i-x)**2 + (j-y)**2;
        const k = j * side + i;
        cells[k] = Math.max(cells[k], 255 * strength * (1 - T.MathUtils.smoothstep(r2, 1, 9)));
      }
  }
  return {map, update(center: T.Vector3, horses: T.Group[], at: number[], kicks: Kick[], reduced: boolean) {
    origin.set(Math.round(center.x), Math.round(center.z));
    cells.fill(0);
    horses.forEach((horse, i) => {
      horse.updateMatrix();
      const phase = stridePhase(at[i], reduced, kicks[i]);
      (horse.userData.hooves as T.Vector3[]).forEach((foot, n) => {
        world.copy(foot).applyMatrix4(horse.matrix);
        stamp(1 - T.MathUtils.smoothstep(foot.y, 0.02, 0.2));
        if (reduced) return;
        const count = hoofCount(n, phase, 'down');
        const age = count - Math.floor(count);
        const back = age * STRIDE_LENGTH;
        if (back > at[i]) return;
        hoofSpot(n, phase - age, kicks[i].level, spot);
        world.set(spot.x - back / HORSE_SCALE, 0, spot.z).applyMatrix4(horse.matrix);
        stamp(1 - T.MathUtils.smoothstep(age, 0.08, 0.96));
      });
    });
    map.needsUpdate = true;
  }};
}

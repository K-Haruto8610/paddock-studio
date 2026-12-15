import * as T from 'three';
import type {HorseModel} from './blenderHorse';
import {HEAD_ORIGIN} from './horseRig';
import type {FabricKind} from './horseFabric';
import {addPile, pileMaterial} from './horsePile';
import {type HeadSettings, bodyDistance, hoodDistance} from './horseShape';

// The ears, the pillow, the parts taken from the Blender model, and the bridle.

/** A stuffed, slightly squared sphere avoids the old stack-of-balls silhouette. */
export function pillowGeometry() {
  const geometry = new T.SphereGeometry(1, 24, 16);
  const p = geometry.attributes.position;
  const soften = (v: number) => Math.sign(v) * Math.pow(Math.abs(v), 0.82);
  for (let i = 0; i < p.count; i++) {
    p.setXYZ(i, soften(p.getX(i)), soften(p.getY(i)), soften(p.getZ(i)));
  }
  geometry.computeVertexNormals();
  return geometry;
}

/** Two thin cloth faces enclose a little padding; the hollow is geometry, not a patch. */
export function earGeometry() {
  const positions: number[] = [], uv: number[] = [], indices: number[] = [];
  const rows = 20, columns = 16;
  for (let side = 0; side < 2; side++) for (let row = 0; row <= rows; row++) {
    const t = row / rows;
    const width = 0.18 * Math.pow(Math.sin(Math.PI * t), 0.8) * (1 - t * 0.35);
    for (let col = 0; col <= columns; col++) {
      const u = col / columns * 2 - 1;
      const bowl = Math.sin(Math.PI * t) * (0.08 * u * u - 0.065 * (1 - u * u));
      const thickness = 0.018 + 0.02 * Math.sin(Math.PI * t) * (1 - u * u);
      positions.push(bowl + (side === 0 ? thickness : -thickness), t * 0.66, u * width);
      uv.push(col / columns, t);
    }
  }
  const stride = columns + 1, layer = (rows + 1) * stride;
  for (let side = 0; side < 2; side++) for (let row = 0; row < rows; row++) for (let col = 0; col < columns; col++) {
    const a = side * layer + row * stride + col, b = a + 1, c = a + stride, d = c + 1;
    if (side === 0) indices.push(a, c, b, b, c, d);
    else indices.push(a, b, c, b, d, c);
  }
  for (let row = 0; row < rows; row++) for (const col of [0, columns]) {
    const a = row * stride + col, b = a + stride;
    indices.push(a, a + layer, b, b, a + layer, b + layer);
  }
  for (const row of [0, rows]) for (let col = 0; col < columns; col++) {
    const a = row * stride + col;
    indices.push(a, a + 1, a + layer, a + 1, a + layer + 1, a + layer);
  }
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('position', new T.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

/** Planar uv, the way the shell and hood have always been mapped (the Blender parts carry none, except the straps). */
function planarUv(geometry: T.BufferGeometry) {
  const position = geometry.attributes.position;
  const uv = new Float32Array(position.count * 2);
  for (let i = 0; i < position.count; i++) {
    uv[i * 2] = position.getX(i) * 0.45 + position.getZ(i) * 0.2;
    uv[i * 2 + 1] = position.getY(i) * 0.45;
  }
  geometry.setAttribute('uv', new T.BufferAttribute(uv, 2));
  return geometry;
}

/** A copy of a Blender part, in the horse frame, with planar uv unless it has its own. */
export function modelPart(geometry: T.BufferGeometry) {
  const copy = geometry.clone();
  return copy.attributes.uv ? copy : planarUv(copy);
}

/** A Blender part moved into the head group's frame (the group sits at HEAD_ORIGIN, unscaled for Blender parts). */
function headFrame(geometry: T.BufferGeometry) {
  const copy = modelPart(geometry);
  copy.translate(-HEAD_ORIGIN[0], -HEAD_ORIGIN[1], 0);
  return copy;
}

/** Where the head's own centre is, in the horse frame: straps are lifted away from it over fur. */
const HEAD_CENTER = new T.Vector3(1.26, 1.85, 0);
/** How far the Blender straps already stand off the surface (STRAP_LIFT in blender/menko.py). */
const MODEL_STRAP_LIFT = 0.01;

/**
 * Ears, eyes and nostrils from the Blender model, on the head group. Eyes and nostrils stand on the fur's tips (`raise`),
 * as the code-built ones do; the ears carry their own short pile.
 */
export function addModelHead(
  head: T.Group, model: HorseModel, mats: {hood: T.Material; brown: T.Material & {color: T.Color}; eye: T.Material; dark: T.Material},
  piled: boolean, blinker: boolean, bodyFabric: FabricKind, layers: number, raise: number,
) {
  for (const [name, source] of Object.entries(model.head)) {
    const geometry = headFrame(source);
    geometry.computeBoundingBox();
    const center = geometry.boundingBox!.getCenter(new T.Vector3());
    const side = Math.sign(center.z) || 1;
    if (name.startsWith('horse_ear_')) {
      const ear = new T.Mesh(geometry, mats.hood);
      ear.name = 'cupped-cloth-ear';
      ear.castShadow = ear.receiveShadow = true;
      head.add(ear);
      if (piled && !blinker) addPile(ear, pileMaterial(mats.brown.color, bodyFabric, layers, {length: 0.016}), layers);
      continue;
    }
    geometry.translate(0, 0, side * raise);
    const isEye = name.startsWith('horse_eye_');
    const part = new T.Mesh(geometry, isEye ? mats.eye : mats.dark);
    part.name = isEye ? 'bead-eye' : 'nostril';
    part.castShadow = part.receiveShadow = true;
    head.add(part);
  }
}

/**
 * Saddle cloth or number panel from the Blender model, lifted radially (about the back's axis, y = 1.22) so it clears
 * the fur: the model stands 25 mm off the trunk, the code wants pile length + 12 mm.
 */
export function modelCloth(source: T.BufferGeometry, pileLength: number) {
  const geometry = source.clone();
  const lift = Math.max(0.025, pileLength + 0.012) - 0.025;
  const position = geometry.attributes.position as T.BufferAttribute;
  const radial = new T.Vector2();
  for (let i = 0; i < position.count; i++) {
    radial.set(position.getY(i) - 1.22, position.getZ(i)).normalize().multiplyScalar(lift);
    position.setY(i, position.getY(i) + radial.x);
    position.setZ(i, position.getZ(i) + radial.y);
  }
  geometry.computeVertexNormals();
  // The cloth comes without UVs (only the number panels have them): lay the weave along the back and round the barrel.
  if (!geometry.attributes.uv) {
    const uv = new Float32Array(position.count * 2);
    for (let i = 0; i < position.count; i++) {
      uv[i * 2] = position.getX(i);
      uv[i * 2 + 1] = Math.atan2(position.getZ(i), position.getY(i) - 1.22) * 0.85;
    }
    geometry.setAttribute('uv', new T.BufferAttribute(uv, 2));
  }
  return geometry;
}

/** The bridle straps and joints from the Blender model, lifted onto the fur where they lie on bare coat. */
export function addModelBridle(head: T.Group, model: HorseModel, leather: T.Material, pileLength: number) {
  const onCoat = Math.max(STRAP_LIFT * 1.18, pileLength + STRAP_THICKNESS / 2 * 1.18 + 0.0035);
  const onHood = STRAP_LIFT * 1.18;
  const toward = new T.Vector3();
  for (const [name, source] of Object.entries(model.bridle)) {
    const geometry = modelPart(source);
    const position = geometry.attributes.position as T.BufferAttribute;
    const cover = geometry.attributes._cover as T.BufferAttribute | undefined;
    for (let i = 0; i < position.count; i++) {
      const lift = T.MathUtils.lerp(onCoat, onHood, cover ? cover.getX(i) : 0) - MODEL_STRAP_LIFT;
      toward.set(position.getX(i), position.getY(i), position.getZ(i)).sub(HEAD_CENTER).normalize().multiplyScalar(lift);
      position.setXYZ(i, position.getX(i) + toward.x, position.getY(i) + toward.y, position.getZ(i) + toward.z);
    }
    geometry.translate(-HEAD_ORIGIN[0], -HEAD_ORIGIN[1], 0);
    geometry.computeVertexNormals();
    const mesh = new T.Mesh(geometry, leather);
    mesh.name = name.startsWith('horse_bridle_joint') ? 'bridle-joint' : 'bridle-' + name.slice('horse_bridle_'.length);
    mesh.castShadow = mesh.receiveShadow = true;
    head.add(mesh);
  }
}

const STRAP_WIDTH = 0.062;
const STRAP_THICKNESS = 0.009;
const STRAP_LIFT = 0.022; // Clearance for the leather backing over flat cloth; over pile the strap rides on the fibre tips.

/**
 * Leather head straps built only from plane sections ("rings") and straight runs, so they read as clean
 * loops and lines. Every open end finishes exactly on another strap's centre line under a flat leather joint,
 * so there are no cut ends or gaps. All coordinates are in the head group's frame.
 */
export function addBridle(head: T.Group, leather: T.Material, settings: HeadSettings, menko: boolean, pileLength = 0) {
  const distance = (v: T.Vector3) => {
    const px = 0.67 + v.x * 1.18, py = 1.91 + v.y * 1.18, pz = v.z * 1.18;
    const shell = bodyDistance(px, py, pz, settings);
    return (menko ? Math.min(shell, hoodDistance(px, py, pz, settings)) : shell) / 1.18;
  };
  // The straps sit on top of the coat: with their underside at the fibre tips, the pile cannot swallow them.
  // The hood presses the pile flat, so over it the plain clearance is enough.
  const pileLift = Math.max(STRAP_LIFT, pileLength / 1.18 + STRAP_THICKNESS / 2 + 0.003);
  const liftAt = (v: T.Vector3) => {
    if (!menko) return pileLift;
    const px = 0.67 + v.x * 1.18, py = 1.91 + v.y * 1.18, pz = v.z * 1.18;
    const over = hoodDistance(px, py, pz, settings) - bodyDistance(px, py, pz, settings);
    return T.MathUtils.lerp(STRAP_LIFT, pileLift, T.MathUtils.smoothstep(over, 0, 0.04));
  };
  const normalAt = (v: T.Vector3) => {
    const e = 0.002, n = new T.Vector3(
      distance(new T.Vector3(v.x + e, v.y, v.z)) - distance(new T.Vector3(v.x - e, v.y, v.z)),
      distance(new T.Vector3(v.x, v.y + e, v.z)) - distance(new T.Vector3(v.x, v.y - e, v.z)),
      distance(new T.Vector3(v.x, v.y, v.z + e)) - distance(new T.Vector3(v.x, v.y, v.z - e)),
    );
    return n.lengthSq() > 0 ? n.normalize() : new T.Vector3(0, 1, 0);
  };
  // Surface point on the line origin + s * dir (origin inside or near the shell).
  const surfaceAlong = (origin: T.Vector3, dir: T.Vector3, from: number, to: number) => {
    let lo = from, hi = to;
    for (let i = 0; i < 24; i++) {
      const s = (lo + hi) / 2;
      if (distance(origin.clone().addScaledVector(dir, s)) < 0) lo = s; else hi = s;
    }
    return origin.clone().addScaledVector(dir, (lo + hi) / 2);
  };
  const lifted = (surface: T.Vector3) => surface.clone().addScaledVector(normalAt(surface), liftAt(surface));
  // Plane section around a centre inside the head: the plane holds `up` and the z axis.
  const ring = (center: T.Vector3, up: T.Vector3, from: number, to: number, steps: number) => {
    const side = new T.Vector3(0, 0, 1);
    const points: T.Vector3[] = [];
    for (let i = 0; i <= steps; i++) {
      const phi = T.MathUtils.lerp(from, to, i / steps);
      const dir = up.clone().multiplyScalar(Math.cos(phi)).addScaledVector(side, Math.sin(phi));
      points.push(lifted(surfaceAlong(center, dir, 0, 1)));
    }
    return points;
  };
  // Straight run: points on the chord a-b pushed onto the shell along one shared normal,
  // so the strap lies in a single plane and reads as a straight line.
  const straight = (a: T.Vector3, b: T.Vector3, steps: number) => {
    const n = normalAt(a).add(normalAt(b)).normalize();
    const points = [a.clone()];
    for (let i = 1; i < steps; i++) {
      const chord = a.clone().lerp(b, i / steps);
      points.push(lifted(surfaceAlong(chord, n, -0.5, 0.3)));
    }
    points.push(b.clone());
    return points;
  };
  // Remove small wobble, then make sure no point sinks below the strap's clearance.
  const fair = (points: T.Vector3[], closed: boolean, pinned: number[] = []) => {
    for (let pass = 0; pass < 6; pass++) {
      const copy = points.map(p => p.clone());
      for (let i = 0; i < points.length; i++) {
        if (!closed && (i === 0 || i === points.length - 1)) continue;
        if (pinned.includes(i)) continue;
        const prev = copy[(i - 1 + points.length) % points.length], next = copy[(i + 1) % points.length];
        points[i].lerp(prev.clone().add(next).multiplyScalar(0.5), 0.5);
      }
      for (const p of points) {
        const gap = distance(p) - liftAt(p);
        if (gap < 0) p.addScaledVector(normalAt(p), -gap);
      }
    }
    return points;
  };
  const strap = (name: string, points: T.Vector3[], closed: boolean) => {
    const curve = new T.CatmullRomCurve3(points, closed, 'centripetal');
    const steps = points.length * 3;
    const w = STRAP_WIDTH / 2, h = STRAP_THICKNESS / 2, bevel = 0.002;
    // A broad flat face, a thin edge, and tiny bevels that catch the light.
    // Frame the section against the head, so the leather lies flat around the nose and poll.
    const section = [
      [-w + bevel, h], [w - bevel, h], [w, h - bevel], [w, -h + bevel],
      [w - bevel, -h], [-w + bevel, -h], [-w, -h + bevel], [-w, h - bevel],
    ];
    const positions: number[] = [], uvs: number[] = [], indices: number[] = [];
    for (let i = 0; i <= steps; i++) {
      const t = i / steps, center = curve.getPointAt(t), tangent = curve.getTangentAt(t).normalize();
      const outward = normalAt(center);
      outward.addScaledVector(tangent, -outward.dot(tangent)).normalize();
      const across = new T.Vector3().crossVectors(tangent, outward).normalize();
      // Duplicate section corners per face to preserve the flat leather faces.
      for (let edge = 0; edge < section.length; edge++) {
        for (const corner of [edge, (edge + 1) % section.length]) {
          const [x, y] = section[corner];
          const vertex = center.clone().addScaledVector(across, x).addScaledVector(outward, y);
          positions.push(vertex.x, vertex.y, vertex.z);
          uvs.push(t, (x / STRAP_WIDTH + 0.5));
        }
        if (i < steps) {
          const a = i * 16 + edge * 2, b = a + 1, c = a + 16, d = c + 1;
          indices.push(a, b, c, b, d, c);
        }
      }
    }
    // Close the cut ends; the closed noseband already shares its first and last section.
    if (!closed) for (const end of [0, steps]) {
      const start = positions.length / 3;
      for (let corner = 0; corner < section.length; corner++) {
        const source = (end * 16 + corner * 2) * 3;
        positions.push(...positions.slice(source, source + 3));
        uvs.push(section[corner][0] / STRAP_WIDTH + 0.5, section[corner][1] / STRAP_THICKNESS + 0.5);
      }
      for (let j = 1; j < section.length - 1; j++) {
        if (end === 0) indices.push(start, start + j + 1, start + j);
        else indices.push(start, start + j, start + j + 1);
      }
    }
    const geometry = new T.BufferGeometry();
    geometry.setAttribute('position', new T.Float32BufferAttribute(positions, 3));
    geometry.setAttribute('uv', new T.Float32BufferAttribute(uvs, 2));
    geometry.setIndex(indices);
    geometry.computeVertexNormals();
    const mesh = new T.Mesh(geometry, leather);
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.name = name;
    head.add(mesh);
  };
  // Flatten the joining patches too, keeping the old spherical knots out of the silhouette.
  const joint = (at: T.Vector3) => {
    const patch = new T.Mesh(new T.SphereGeometry(1, 16, 8), leather);
    const normal = normalAt(at);
    patch.scale.set(STRAP_WIDTH * 0.54, STRAP_WIDTH * 0.54, STRAP_THICKNESS * 0.65);
    patch.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal);
    patch.position.copy(at).addScaledVector(normal, STRAP_THICKNESS * 0.2);
    patch.castShadow = patch.receiveShadow = true;
    patch.name = 'bridle-joint';
    head.add(patch);
  };

  // Noseband: one ring around the muzzle, tilted to follow the user's trace of the head/nose seam.
  const noseUp = new T.Vector3(0.34, 1, 0).normalize();
  const nose = fair(ring(new T.Vector3(0.778, -0.15, 0), noseUp, 0, Math.PI * 2, 96).slice(0, -1), true);
  strap('bridle-noseband', nose, true);
  const nearest = (points: T.Vector3[], target: T.Vector3) => points.reduce((best, p) => p.distanceTo(target) < best.distanceTo(target) ? p : best);
  const noseRight = nearest(nose, new T.Vector3(0.74, -0.2, 0.6)).clone();
  const noseLeft = nearest(nose, new T.Vector3(0.74, -0.2, -0.6)).clone();

  // Headstall: straight cheekpiece -> ring over the poll behind the ears -> straight cheekpiece.
  const crown = ring(new T.Vector3(-0.2, 0.05, 0), new T.Vector3(-0.25, 1, 0).normalize(), -1.75, 1.75, 48);
  const pollLeft = crown[0], pollRight = crown[crown.length - 1];
  const cheekLeft = straight(noseLeft, pollLeft, 24);
  const cheekRight = straight(pollRight, noseRight, 24);
  const headstall = [...cheekLeft, ...crown.slice(1, -1), ...cheekRight];
  const corners = [cheekLeft.length - 1, cheekLeft.length + crown.length - 2];
  fair(headstall, false, corners);
  strap('bridle-headstall', headstall, false);

  // Browband: a ring from one poll corner, up in front of the ears, over the top, to the other corner.
  const corner = headstall[corners[1]];
  const top = lifted(surfaceAlong(new T.Vector3(0.08, 0.3, 0), new T.Vector3(0, 1, 0), 0, 1));
  const center = new T.Vector3((corner.x + top.x) / 2, (corner.y + top.y) / 2, 0);
  const up = top.clone().sub(center).normalize();
  const offset = corner.clone().sub(center);
  const reach = Math.atan2(offset.z, offset.dot(up));
  const brow = ring(center, up, -reach, reach, 56);
  brow[0] = headstall[corners[0]].clone();
  brow[brow.length - 1] = corner.clone();
  strap('bridle-browband', fair(brow, false), false);

  for (const p of [noseLeft, noseRight, headstall[corners[0]], headstall[corners[1]]]) joint(p);
}

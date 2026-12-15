import * as T from 'three';
import {type Kick, NO_KICK} from './closingKick';
import type {HairUniforms} from './horseHair';
import {
  KICK_HEAD_DOWN, KICK_HOP, KICK_LEAN, KICK_NOD, KICK_NOD_BEAT, KICK_REACH, KICK_ROCK, KICK_STREAM, LEGS, LEG_PIVOT_Y,
  NOD, STRIDE_HOP, STRIDE_REACH, gallopAmount, legAngle, stridePhase,
} from './horseGait';

// Posing a built horse: legs, neck and head, and hair, from the distance run.

type LegRig = {mesh: T.Mesh; base: Float32Array; baseNormals: Float32Array; index: Uint32Array; leg: Uint8Array; weight: Float32Array; last: string};
type HairRig = {uniforms: HairUniforms; mesh: T.Mesh};
type HeadRig = {parts: {mesh: T.Mesh; base: Float32Array; baseNormals: Float32Array; index: Uint32Array; weight: Float32Array}[]; last: number};
export type PlushRig = {ears: T.Group[]; body: T.Group; head: T.Group; tail: T.Group; legs?: LegRig; neck?: HeadRig; hair?: {mane: HairRig; tail: HairRig}};

/**
 * The head is part of the one seamless shell, so nodding has to bend the cloth itself: every vertex past the neck
 * turns about HEAD_PIVOT, fading out across the neck. Eyes, ears and bridle ride the head group, which poseHead
 * carries through the same turn, so they stay on the surface instead of sliding over it and sinking in.
 */
export const HEAD_ORIGIN = [0.67, 1.91]; // the head group's place at rest
export const HEAD_PIVOT = [0.55, 1.6]; // inside the neck
export const HEAD_AXIS = [Math.SQRT1_2, Math.SQRT1_2]; // from the pivot toward the head
export const HEAD_BLEND = [0, 0.25]; // distance along the axis over which the turn fades in
const headWeight = (x: number, y: number) =>
  T.MathUtils.smoothstep((x - HEAD_PIVOT[0]) * HEAD_AXIS[0] + (y - HEAD_PIVOT[1]) * HEAD_AXIS[1], HEAD_BLEND[0], HEAD_BLEND[1])
  // The legs are posed separately: keep the two sets of vertices apart.
  * T.MathUtils.smoothstep(y, LEG_PIVOT_Y, LEG_PIVOT_Y + 0.2);
export function headRig(meshes: T.Mesh[]): HeadRig {
  return {last: 0, parts: meshes.map(mesh => {
    const position = mesh.geometry.attributes.position as T.BufferAttribute, normal = mesh.geometry.attributes.normal as T.BufferAttribute;
    const index: number[] = [], weight: number[] = [];
    for (let i = 0; i < position.count; i++) {
      const w = headWeight(position.getX(i), position.getY(i));
      if (w > 0.001) {index.push(i); weight.push(w);}
    }
    return {mesh, base: (position.array as Float32Array).slice(), baseNormals: (normal.array as Float32Array).slice(), index: Uint32Array.from(index), weight: Float32Array.from(weight)};
  })};
}
function poseHead(rig: HeadRig, head: T.Group, angle: number) {
  const c = Math.cos(angle), s = Math.sin(angle);
  const ox = HEAD_ORIGIN[0] - HEAD_PIVOT[0], oy = HEAD_ORIGIN[1] - HEAD_PIVOT[1];
  head.position.set(HEAD_PIVOT[0] + ox * c - oy * s, HEAD_PIVOT[1] + ox * s + oy * c, 0);
  head.rotation.z = angle;
  if (Math.abs(angle - rig.last) < 1e-4) return;
  rig.last = angle;
  for (const part of rig.parts) {
    const position = part.mesh.geometry.attributes.position as T.BufferAttribute, normal = part.mesh.geometry.attributes.normal as T.BufferAttribute;
    const p = position.array as Float32Array, n = normal.array as Float32Array;
    for (let k = 0; k < part.index.length; k++) {
      const i = part.index[k] * 3, a = angle * part.weight[k];
      const ca = Math.cos(a), sa = Math.sin(a);
      const dx = part.base[i] - HEAD_PIVOT[0], dy = part.base[i + 1] - HEAD_PIVOT[1];
      p[i] = HEAD_PIVOT[0] + dx * ca - dy * sa;
      p[i + 1] = HEAD_PIVOT[1] + dx * sa + dy * ca;
      const nx = part.baseNormals[i], ny = part.baseNormals[i + 1];
      n[i] = nx * ca - ny * sa;
      n[i + 1] = nx * sa + ny * ca;
    }
    position.needsUpdate = normal.needsUpdate = true;
  }
}

/** Weights each low shell vertex to the nearest leg, so a leg can swing without splitting the seamless body. */
export function legRig(mesh: T.Mesh): LegRig {
  const position = mesh.geometry.attributes.position as T.BufferAttribute;
  const index: number[] = [], leg: number[] = [], weight: number[] = [];
  for (let i = 0; i < position.count; i++) {
    const x = position.getX(i), y = position.getY(i), z = position.getZ(i);
    const vertical = 1 - T.MathUtils.smoothstep(y, 0.3, LEG_PIVOT_Y);
    if (vertical <= 0) continue;
    let best = 0, bestLeg = 0;
    LEGS.forEach((l, n) => {
      const w = 1 - T.MathUtils.smoothstep(Math.hypot(x - l.x, z - l.z), 0.3, 0.42);
      if (w > best) {best = w; bestLeg = n;}
    });
    if (best * vertical < 0.001) continue;
    index.push(i); leg.push(bestLeg); weight.push(best * vertical);
  }
  const normal = mesh.geometry.attributes.normal as T.BufferAttribute;
  return {
    mesh, base: (position.array as Float32Array).slice(), baseNormals: (normal.array as Float32Array).slice(),
    index: Uint32Array.from(index), leg: Uint8Array.from(leg), weight: Float32Array.from(weight), last: '',
  };
}

/** Swing each leg about its hip (rotation around z), bending softly where it meets the belly. */
function poseLegs(rig: LegRig, angles: number[]) {
  const key = angles.map(a => a.toFixed(4)).join();
  if (key === rig.last) return;
  rig.last = key;
  const position = rig.mesh.geometry.attributes.position as T.BufferAttribute;
  const normal = rig.mesh.geometry.attributes.normal as T.BufferAttribute;
  const p = position.array as Float32Array, n = normal.array as Float32Array;
  for (let k = 0; k < rig.index.length; k++) {
    const i = rig.index[k] * 3;
    const a = angles[rig.leg[k]] * rig.weight[k];
    const c = Math.cos(a), s = Math.sin(a);
    const l = LEGS[rig.leg[k]];
    const dx = rig.base[i] - l.x, dy = rig.base[i + 1] - LEG_PIVOT_Y;
    p[i] = l.x + dx * c - dy * s;
    p[i + 1] = LEG_PIVOT_Y + dx * s + dy * c;
    const nx = rig.baseNormals[i], ny = rig.baseNormals[i + 1];
    n[i] = nx * c - ny * s;
    n[i + 1] = nx * s + ny * c;
  }
  position.needsUpdate = normal.needsUpdate = true;
}

/**
 * Distance-based posing: pausing and seeking the replay always reproduce the same pose. `kick` is the closing-kick
 * state at this distance (see closingKick.ts): its level blends in the sprinting form, and its stride count keeps
 * the faster cadence continuous in distance.
 */
export function posePlush(g: T.Group, distance: number, reducedMotion = false, kick: Kick = NO_KICK) {
  const rig = g.userData.plushRig as PlushRig | undefined;
  if (!rig) return;
  const amount = gallopAmount(distance, reducedMotion);
  const k = reducedMotion ? 0 : T.MathUtils.clamp(kick.level, 0, 1);
  // Every motion below is a smooth periodic function of the stride phase, so strides join with no seam.
  const phase = stridePhase(distance, reducedMotion, kick);
  const wave = (offset: number) => Math.cos(2 * Math.PI * (phase - offset));
  const reach = T.MathUtils.lerp(STRIDE_REACH, KICK_REACH, k);
  const angles = LEGS.map(l => legAngle(l, phase, reach) * amount);
  if (rig.legs) poseLegs(rig.legs, angles);
  // Rocking: nose up while the hinds carry the body, nose down while the fores do.
  const pitch = 0.06 * (1 + (KICK_ROCK - 1) * k) * wave(0.2);
  // Keep the lowest foot on the ground (a soft minimum, so the body never jerks between feet),
  // then add the hop of the suspension phase after the leading fore pushes off. The kick's forward lean is part of
  // the body angle here, so the hooves neither float nor sink when it changes.
  const angle = (pitch - KICK_LEAN * k) * amount;
  const sinP = Math.sin(angle), cosP = Math.cos(angle);
  // Stuffing yields under the two landing beats and rebounds during suspension.
  const load = Math.max(0, wave(0.15)) ** 8 + Math.max(0, wave(0.5)) ** 8;
  const height = 1 + amount * (0.009 * wave(0.86) - (0.022 + 0.009 * k) * load);
  const width = 1 / Math.sqrt(height);
  rig.body.scale.set(width, height, width);
  const softness = 30;
  let sum = 0;
  LEGS.forEach((l, n) => {
    const footX = (l.x + LEG_PIVOT_Y * Math.sin(angles[n])) * width;
    const footY = LEG_PIVOT_Y * (1 - Math.cos(angles[n])) * height;
    const foot: T.Vector3 = g.userData.hooves[n];
    foot.set(footX * cosP - footY * sinP, footX * sinP + footY * cosP, l.z * width);
    sum += Math.exp(-softness * (footX * sinP + footY * cosP));
  });
  const lowest = -Math.log(sum / LEGS.length) / softness;
  const hop = T.MathUtils.lerp(STRIDE_HOP, KICK_HOP, k) * Math.max(0, wave(0.88)) ** 2;
  rig.body.position.y = -lowest + hop * amount;
  rig.body.rotation.z = angle;
  for (const foot of g.userData.hooves as T.Vector3[]) foot.y += rig.body.position.y;
  // The head counter-rotates the rocking; in the kick it nods harder, bottoming out as the forelegs land, on a lower base.
  const nod = -NOD * (1 + (KICK_NOD - 1) * k) * Math.cos(2 * Math.PI * (phase - T.MathUtils.lerp(0.2, KICK_NOD_BEAT, k)));
  const headAngle = (nod - KICK_HEAD_DOWN * k) * amount;
  if (rig.neck) poseHead(rig.neck, rig.head, headAngle); else rig.head.rotation.z = headAngle;
  for (const ear of rig.ears) {
    const side = Math.sign(ear.position.z);
    ear.rotation.z = amount * (0.046 * wave(0.24 + side * 0.026) + 0.026 * wave(0.54) + k * 0.075);
    ear.rotation.x = side * amount * 0.032 * wave(0.37 + side * 0.06);
  }
  rig.tail.rotation.z = -amount * (0.3 + 0.08 * wave(0.3));
  rig.tail.rotation.x = amount * 0.05 * Math.sin(2 * Math.PI * phase);
  if (rig.hair) poseHair(rig, phase, amount, k);
}

/** Per-frame inputs of the hair shaders: a handful of numbers, and the tail's matrix to and from body coordinates. */
function poseHair(rig: PlushRig, phase: number, amount: number, kick: number) {
  const {mane, tail} = rig.hair!;
  // The air streams the hair back in proportion to how hard the horse is running.
  const wind = amount * (1 + (KICK_STREAM - 1) * kick);
  for (const u of [mane.uniforms, tail.uniforms]) {
    u.hairPhase.value = phase;
    u.hairAmount.value = amount;
    u.hairKick.value = kick * amount;
    u.hairWind.value = wind;
    u.hairHead.value = rig.head.rotation.z;
  }
  // The mane hangs straight from the body, so its matrices stay identity; the tail turns about its dock.
  rig.tail.updateMatrix();
  tail.uniforms.hairToBody.value.copy(rig.tail.matrix).multiply(tail.mesh.matrix);
  tail.uniforms.hairFromBody.value.copy(tail.uniforms.hairToBody.value).invert();
}

import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import type {TrackPoint} from './trackGeometry';
import {createShotTransition, fitRaceShot, type CameraMode, type RaceShot} from './raceCamera';
import {HORSE_LENGTH, HORSE_SCALE} from './raceLayout';

/** Where the leading horse sits by default: this fraction of the way from the screen centre to the edge. */
const LEADER_AT_EDGE = 0.52;
const MIN_ZOOM = 0.25;
const MAX_ZOOM = 3;
/** Camera distances are in horse sizes: smaller horses are followed from closer. */
const K = HORSE_SCALE;
/** The drawn horse's nose, metres ahead of its position (the galloping model reaches 2.3–2.4 units). */
const LEADER_NOSE = 2.4 * HORSE_SCALE;
/** Seconds over which the final straight's leader pin eases in. */
const PIN_BLEND = 1.5;
/**
 * Metres outside the outermost rail the camera may stand (negative: inside it). The avenue's first row stands 2 m
 * outside the rail, so a camera further out would look through the trees.
 */
const CAMERA_RAIL = -1;
/** Steepest look down (rise over run, about 30°) a camera brought in from beyond the rail climbs to. */
const MAX_LOOK_DOWN = 0.58;

/**
 * Brings a camera standing `offset` from `target` back inside the rail: it comes in toward the field and rises as it
 * does, keeping its distance from the target so the frame still holds the field. `outward` points away from the field.
 */
function insideRail(target: T.Vector3, offset: T.Vector3, outward: T.Vector3, beyondRail: (p: T.Vector3) => number) {
  const distance = offset.length(), height = offset.y;
  for (let pass = 0; pass < 3; pass++) {
    const over = beyondRail(target.clone().add(offset)) - CAMERA_RAIL;
    if (!(over > 0.05)) break;
    const flat = offset.clone().setY(0);
    const length = flat.length();
    const facing = length > 1e-3 ? flat.dot(outward) / length : 0;
    if (facing > 0.35) flat.setLength(Math.max(4, length - over / facing));
    // Seen from behind or ahead, step it sideways onto the course (a little at a time: the rail may bend away).
    else flat.addScaledVector(outward.clone().setY(0).normalize(), -Math.min(over, 12));
    // Rise no steeper than a camera high in the stands looks down: past that it simply comes closer.
    const rise = Math.min(Math.sqrt(Math.max(0, distance ** 2 - flat.lengthSq())), flat.length() * MAX_LOOK_DOWN);
    offset.set(flat.x, Math.max(height, rise), flat.z);
  }
  return offset;
}

/**
 * Metres to move the camera (and its target) along `tangent` so that the horse furthest towards the
 * edge of the screen the field is running to has one horse length clear in front of its nose before
 * that edge. Seen at an angle, a horse level with the leader but nearer the camera can be that horse.
 * Null when the camera looks too nearly along the course for the field to run across the screen.
 */
function leaderPinShift(camera: T.PerspectiveCamera, position: T.Vector3, target: T.Vector3,
  tangent: T.Vector3, horses: T.Vector3[]) {
  const forward = target.clone().sub(position).normalize();
  const right = forward.clone().cross(new T.Vector3(0, 1, 0)).normalize();
  const across = tangent.dot(right);
  if (Math.abs(across) < 0.3) return null;
  const edge = Math.sign(across) * Math.tan(T.MathUtils.degToRad(camera.fov / 2)) * camera.aspect;
  let shift = -Infinity;
  for (const horse of horses) {
    const rel = horse.clone().addScaledVector(tangent, LEADER_NOSE + HORSE_LENGTH).sub(position),
      x = rel.dot(right),
      z = rel.dot(forward);
    if (z <= 0) continue;
    // Moving the camera by t·tangent moves the point by -t·tangent in view: solve (x - t·a) / (z - t·b) = edge.
    // The horse needing the camera furthest along is the one furthest towards that edge.
    shift = Math.max(shift, (edge * z - x) / (edge * tangent.dot(forward) - across));
  }
  return Number.isFinite(shift) ? shift : null;
}

/**
 * The camera follows the race so the leader is always on screen: a compact field is centred,
 * a strung-out field is framed from the leader backwards with the leader near the screen edge.
 * The wheel zooms towards the cursor while following. Dragging takes manual control until the
 * "follow the pack" button bumps followKey (which also resets zoom and the cursor offset).
 */
export function createPackCamera(
  camera: T.PerspectiveCamera,
  controls: OrbitControls,
  canvas?: HTMLCanvasElement,
  /** Metres a point lies outside the outermost rail (see beyondRailOf): the camera keeps inside it. */
  beyondRail?: (p: T.Vector3) => number,
) {
  let following = true;
  let lastFollowKey = -1;
  let first = true;
  let zoom = 1;
  let adjusted = false;
  let dragging = false;
  let lastProgress = Number.NaN;
  let lastMode: CameraMode = 'pack';
  // Seconds the final straight's leader pin has been on (eases it in).
  let pinTime = 0;
  // Cursor-zoom offset of the target from the automatic frame, along the course (tangent, outward).
  const offset = new T.Vector2();
  // Last automatic frame and target, used to turn a wheel step into an offset.
  let frame: TrackPoint | null = null;
  const desired = new T.Vector3();
  const ray = new T.Raycaster();
  const transition = createShotTransition();
  // The leader's course point in the previous frame: the broadcast camera travels along with it.
  const lastLeader = new T.Vector3();

  const onControlStart = () => {
    if (dragging) following = false;
  };
  const onDown = () => {
    dragging = true;
  };
  const onUp = () => {
    dragging = false;
  };
  const onWheel = (e: WheelEvent) => {
    if (!canvas || !following || !frame) return;
    e.preventDefault();
    adjusted = true;
    const next = T.MathUtils.clamp(zoom * Math.exp(e.deltaY * 0.001), MIN_ZOOM, MAX_ZOOM);
    const r = next / zoom;
    zoom = next;
    // Scaling the whole view about the point under the cursor keeps that point still on screen.
    const b = canvas.getBoundingClientRect();
    ray.setFromCamera(
      new T.Vector2(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1),
      camera,
    );
    const ground = new T.Plane(new T.Vector3(0, 1, 0), -desired.y);
    const cursor = ray.ray.intersectPlane(ground, new T.Vector3());
    if (!cursor) return;
    const moved = cursor.clone().add(desired.clone().sub(cursor).multiplyScalar(r));
    const auto = desired.clone().sub(fromOffset(frame));
    const shift = moved.sub(auto);
    offset.set(shift.dot(frame.tangent), shift.dot(frame.outward));
  };
  const fromOffset = (f: TrackPoint) =>
    f.tangent.clone().multiplyScalar(offset.x).addScaledVector(f.outward, offset.y);
  if (canvas) {
    controls.addEventListener('start', onControlStart);
    canvas.addEventListener('pointerdown', onDown);
    window.addEventListener('pointerup', onUp);
    canvas.addEventListener('wheel', onWheel, {passive: false});
  }
  controls.zoomToCursor = true;

  return {
    get automatic() {
      return following && !adjusted;
    },
    /** Moves the camera towards its frame for this frame (or leaves it alone when dragged away). */
    update(opts: {
      dt: number;
      progress: number;
      followKey: number;
      mode: CameraMode;
      shot: RaceShot;
      /** Horse positions ordered by current distance, leader first. */
      horses: T.Vector3[];
      leader: TrackPoint;
      /** Length of the field from leader to last horse, in metres. */
      spread: number;
      /** Metres from the leader to the finish line (negative once it is past). */
      toFinish: number;
      /** A course point this many metres behind the leader, on the field's mean lane. */
      behindLeader: (metres: number) => TrackPoint;
    }) {
      const {dt, progress, followKey, spread, behindLeader, mode, shot, horses, leader, toFinish} = opts;
      if (followKey !== lastFollowKey || mode !== lastMode) {
        following = true;
        lastMode = mode;
        lastFollowKey = followKey;
        zoom = 1;
        adjusted = false;
        offset.set(0, 0);
      }
      if (Number.isNaN(lastProgress)) lastProgress = progress;
      controls.enableZoom = !following;
      const aspect = Math.max(camera.aspect, 0.7);
      // Fit the field, but never pull back so far that the horses become specks.
      // A field spread more across the course than along it (the start, the first bend) hides its
      // horses behind one another when seen from the side: it is then seen from behind instead.
      let across = 0;
      if (horses.length) {
        let low = Infinity,
          high = -Infinity;
        for (const h of horses) {
          const y = h.dot(leader.outward);
          low = Math.min(low, y);
          high = Math.max(high, y);
        }
        across = high - low;
      }
      const behind = T.MathUtils.smoothstep(across - spread, 2 * K, 14 * K);
      const fitted = T.MathUtils.clamp((Math.max(spread, behind * across) + 12 * K) / (aspect * 0.8), 30 * K, 76 * K);
      const distance = fitted * zoom * (1 - 0.25 * behind);
      // The frame is measured unzoomed, so zooming only scales the view about the cursor.
      const halfWidth = fitted * Math.tan(T.MathUtils.degToRad(camera.fov / 2)) * aspect;
      const back = Math.min(spread / 2, halfWidth * LEADER_AT_EDGE);
      frame = behindLeader(back);
      // Back at full width, let a cursor offset drift home so the leader cannot be lost.
      if (zoom >= 0.999) offset.multiplyScalar(Math.exp(-dt * 1.5));
      const maxOffset = halfWidth * 1.2;
      if (offset.length() > maxOffset) offset.setLength(maxOffset);
      desired.copy(frame.point).add(fromOffset(frame));
      let packOffset = frame.outward
        .clone()
        .multiplyScalar(distance)
        .multiplyScalar(1 - 0.85 * behind)
        .addScaledVector(frame.tangent, distance * T.MathUtils.lerp(0.12, -1, behind));
      packOffset.y = distance * T.MathUtils.lerp(0.19, 0.34, 1 - T.MathUtils.smoothstep(progress, 0.001, 0.08)) * (1 + 0.2 * behind);
      controls.maxPolarAngle = mode === 'broadcast' ? Math.PI * 0.55 : Math.PI * 0.49;
      controls.maxDistance = mode === 'broadcast' ? 5000 : 900;
      if (mode === 'broadcast' && horses.length) {
        frame = leader;
        if (shot === 'corner') {
          desired.copy(horses[0]).add(new T.Vector3(0, 3.2 * K, 0));
          packOffset = leader.outward.clone().multiplyScalar(18 * K)
            .addScaledVector(leader.tangent, 9 * K).setY(-1.8 * K);
        } else {
          const fittedShot = fitRaceShot(shot === 'finish' ? horses.slice(0, 6) : horses,
            leader.outward, shot, camera.fov, camera.aspect);
          desired.copy(fittedShot.target);
          packOffset = fittedShot.offset;
        }
        desired.add(fromOffset(frame));
        packOffset.multiplyScalar(zoom);
      }
      if (beyondRail) insideRail(desired, packOffset, frame.outward, beyondRail);
      if (following) {
        const snap = first || Math.abs(progress - lastProgress) > 0.03;
        // Move with the race first, so that the smoothing below only smooths changes of the shot. Smoothing the
        // travel itself leaves the camera metres behind, and a shot change would add that lag a second time: the
        // field then slides out of the picture. Only the way along the course counts, as a new leader may be in
        // another lane. A still frame (dt 0) moves nothing.
        if (mode === 'broadcast' && !snap && dt > 0) {
          const along = leader.tangent.clone().setY(0).normalize();
          along.multiplyScalar(leader.point.clone().sub(lastLeader).dot(along));
          controls.target.add(along);
          camera.position.add(along);
        }
        const blended = transition(`${mode}:${mode === 'broadcast' ? shot : 'pack'}:${followKey}`,
          dt, snap, leader, controls.target, camera.position, desired, desired.clone().add(packOffset));
        if (blended.active) controls.maxPolarAngle = Math.PI * 0.55;
        const alpha = snap ? 1 : 1 - Math.exp(-dt * 6);
        first = false;
        controls.target.lerp(blended.target, alpha);
        camera.position.lerp(blended.position, alpha);
        // Up the final straight the camera keeps up with the leader instead of trailing it: the leader
        // stays one horse length in from the edge it runs towards, until its nose is past the post.
        const pinned = !adjusted && shot === 'finish' && toFinish > LEADER_NOSE;
        // Past the post the broadcast camera lets go as gently as it took hold: let go at once, the picture jerks back.
        const releasing = mode === 'broadcast' && !adjusted && !snap && shot === 'finish' && !pinned && pinTime > 0;
        pinTime = releasing ? Math.max(0, pinTime - dt) : !pinned ? 0 : snap ? PIN_BLEND : Math.min(PIN_BLEND, pinTime + dt);
        const tangent = leader.tangent.clone().setY(0).normalize();
        const shift = pinned || releasing ? leaderPinShift(camera, camera.position, controls.target, tangent, horses) : null;
        if (shift !== null) {
          const t = pinTime / PIN_BLEND,
            along = tangent.multiplyScalar(shift * t * t * (3 - 2 * t));
          controls.target.add(along);
          camera.position.add(along);
        }
      }
      lastProgress = progress;
      lastLeader.copy(leader.point);
    },
    dispose() {
      controls.removeEventListener('start', onControlStart);
      if (canvas) {
        canvas.removeEventListener('pointerdown', onDown);
        window.removeEventListener('pointerup', onUp);
        canvas.removeEventListener('wheel', onWheel);
      }
    },
  };
}

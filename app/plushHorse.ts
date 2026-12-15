import * as T from 'three';
import type {Horse} from './types';
import {horseModel} from './blenderHorse';
import {silksFor, dyeLuminance} from './silks';
import {seededPick} from './seededPick';
import {
  type HeadSettings, MENKO_COLORS, type Point, type SewnLines, bodyDistance, hoodDistance, hoodGeometry, normalizeHead,
  shellGeometry, stuffedBodyGeometry,
} from './horseShape';
import {
  FABRIC_LOOKS, type FabricChoice, SAVED_FABRIC, addHem, clothDrape, clothSilks, edgeStitched, embroideredMaterial,
  fabricMaterial, polishedEye, saddleClothMaterial, weaveTexture,
} from './horseFabric';
import {PILE_LAYERS, PILE_ROOT_SHADE, addPile, addRest, creaseShading, pileMaterial, rimLight, stitchSeam} from './horsePile';
import {addBridle, addModelBridle, addModelHead, earGeometry, modelCloth, modelPart, pillowGeometry} from './horseParts';
import {type PlushRig, headRig, legRig} from './horseRig';
import {LEGS} from './horseGait';
import {TAIL_ROOT, hairMaterials, maneGeometry, tailGeometry} from './horseHair';

const coat: Record<string, string> = {
  '01': '#b8773c',
  '02': '#845330',
  '03': '#926039',
  '04': '#45332c',
  '05': '#292b2c',
  '06': '#202126',
  '07': '#c7c9c4',
  '08': '#b69a7f',
  '09': '#958475',
  '10': '#767b81',
  '11': '#f1e8d9',
};
export function label(text: string, width = 512) {
  const c = document.createElement('canvas');
  c.width = width;
  c.height = 128;
  const x = c.getContext('2d')!;
  x.fillStyle = '#fffaf0';
  x.beginPath();
  x.roundRect(4, 12, width - 8, 100, 22);
  x.fill();
  x.fillStyle = '#263b34';
  x.font = width === 128 ? 'bold 82px sans-serif' : 'bold 36px sans-serif';
  x.textAlign = 'center';
  x.textBaseline = 'middle';
  x.fillText(text, width / 2, 64, width - 25);
  const map = new T.CanvasTexture(c);
  map.colorSpace = T.SRGBColorSpace;
  const s = new T.Sprite(new T.SpriteMaterial({map, depthTest: false}));
  s.scale.set((width / 128) * 1.8, 1.8, 1);
  s.renderOrder = 5;
  return s;
}
export type PlushOptions = Partial<HeadSettings> & {
  bridle?: boolean; fabric?: FabricChoice; labels?: boolean; pileLayers?: number;
  /**
   * 'blender' takes the body, hood, ears, eyes, nostrils, bridle, saddle cloth and the mane and tail guides from the Blender
   * model (`loadHorseModel`/`ensureHorseModel` first; it throws if the model is not loaded); 'code' builds them here.
   * Unset: the Blender model when it is loaded, otherwise the code-built horse.
   */
  model?: 'code' | 'blender';
};

export function plush(h: Horse, options: PlushOptions = {}) {
  const layers = options.pileLayers ?? PILE_LAYERS;
  const settings = normalizeHead(options);
  const {headWidth} = settings;
  const model = options.model === 'code' ? null : horseModel();
  if (options.model === 'blender' && !model) throw new Error("plush: the Blender model is not loaded; await loadHorseModel() first");
  const g = new T.Group();
  const body = new T.Group();
  body.name = 'plush-body';
  g.add(body);
  const fabrics = options.fabric ?? SAVED_FABRIC;
  const brown = fabricMaterial(coat[h.coatCode] || '#999999', fabrics.body ?? 'current');
  const dark = embroideredMaterial('#2a1f1c');
  const hair = fabricMaterial('#29272a', fabrics.mane ?? 'current');
  const bodyFabric = fabrics.body ?? 'current';
  const piled = !!FABRIC_LOOKS[bodyFabric].pile;
  const silks = silksFor(h.name, h.ownerCode, h.silkLabel);
  const hood = h.blinker ? fabricMaterial(seededPick(h.name, MENKO_COLORS), fabrics.menko ?? 'current') : brown;
  // Plastic safety eyes: a near-black dome polished to a mirror, so the highlight is the sky and the sun reflected in it.
  const eye = polishedEye();
  const sphere = new T.SphereGeometry(1, 16, 12);
  const pillow = pillowGeometry();
  const ball = (parent: T.Object3D, mat: T.Material, p: Point, s: Point, stuffed = true) => {
    const m = new T.Mesh(stuffed ? pillow : sphere, mat);
    m.position.set(...p);
    m.scale.set(...s);
    m.castShadow = m.receiveShadow = true;
    parent.add(m);
    return m;
  };

  const seamAt = model?.body.attributes._seam_at, seamAlong = model?.body.attributes._seam_along;
  const sewnLines: SewnLines | undefined = seamAt && seamAlong
    ? {at: (seamAt.array as Float32Array).slice(), along: (seamAlong.array as Float32Array).slice()}
    : undefined;
  const shellMaterial = creaseShading(rimLight(stitchSeam(fabricMaterial('#ffffff', fabrics.body ?? 'current'), !!sewnLines)));
  shellMaterial.vertexColors = true;
  const shell = new T.Mesh(model
    ? shellGeometry((model.body.attributes.position.array as Float32Array).slice(), (model.body.attributes.normal.array as Float32Array).slice(), brown.color, settings, model.body.index?.array, sewnLines, model.body.attributes.position.array)
    : stuffedBodyGeometry(brown.color, settings), shellMaterial);
  shell.name = 'seamless-body-and-feet';
  shell.castShadow = shell.receiveShadow = true;
  body.add(shell);
  addRest(shell.geometry);
  const pileLength = FABRIC_LOOKS[bodyFabric].pile ?? 0;
  if (piled) {
    shellMaterial.color.setScalar(PILE_ROOT_SHADE);
    // The hoof socks are a different cloth, a short dense nap like suede; and the hood presses the pile flat wherever it
    // covers the head.
    const at = shell.geometry.attributes.position.array as Float32Array;
    const scale = new Float32Array(at.length / 3);
    for (let i = 0; i < scale.length; i++) {
      const y = at[i * 3 + 1];
      scale[i] = T.MathUtils.lerp(0.32, 1, T.MathUtils.smoothstep(y, 0.235, 0.265));
      if (h.blinker && y >= 1.2) scale[i] *= T.MathUtils.smoothstep(hoodDistance(at[i * 3], y, at[i * 3 + 2], settings), -0.012, 0.03);
    }
    shell.geometry.setAttribute('pileScale', new T.BufferAttribute(scale, 1));
    addPile(shell, pileMaterial('#ffffff', bodyFabric, layers, {vertexColors: true, seam: true, sewn: !!sewnLines, crease: true}), layers);
  }
  // Eyes, nostrils and the saddlecloth sit on top of the pile rather than sinking into it.
  const raise = Math.max(0, pileLength - 0.02);
  const legs = legRig(shell);
  g.userData.hooves = LEGS.map(() => new T.Vector3());

  const nodding = [shell];
  if (h.blinker) {
    // The hood has its own centre seam; the ears share the plain hood cloth (they have no rest positions to sew by).
    const menkoGeometry = model ? modelPart(model.menko) : hoodGeometry(settings);
    addRest(menkoGeometry);
    const menko = new T.Mesh(menkoGeometry, rimLight(stitchSeam(hood.clone())));
    nodding.push(menko);
    menko.name = 'felt-menko';
    menko.castShadow = menko.receiveShadow = true;
    body.add(menko);
  }

  const head = new T.Group();
  head.position.set(0.67, 1.91, 0);
  head.scale.setScalar(model ? 1 : 1.18);                 // the Blender parts are modelled in metres
  body.add(head);
  head.name = h.blinker ? 'menko-head' : 'bare-head';
  const surfaceZ = (x: number, y: number) => {
    let lo = 0, hi = 1;
    for (let i = 0; i < 20; i++) {
      const z = (lo + hi) / 2;
      if (bodyDistance(0.67 + x * 1.18, 1.91 + y * 1.18, z * 1.18, settings) < 0) lo = z;
      else hi = z;
    }
    return (lo + hi) / 2;
  };
  if (model) addModelHead(head, model, {hood, brown, eye, dark}, piled, !!h.blinker, bodyFabric, layers, raise);
  else for (const side of [-1, 1]) {
    const ear = new T.Mesh(earGeometry(), hood);
    ear.position.set(-0.06, 0.58, side * 0.3 * headWidth);
    ear.rotation.x = side * 0.2;
    ear.name = 'cupped-cloth-ear';
    ear.castShadow = ear.receiveShadow = true;
    head.add(ear);
    if (piled && !h.blinker) addPile(ear, pileMaterial(brown.color, bodyFabric, layers, {length: 0.016}), layers);
    const eyeX = T.MathUtils.lerp(0.47, 0.36, settings.eyeScale);
    const eyeY = T.MathUtils.lerp(0.26, 0.25, settings.eyeScale);
    const eyeZ = surfaceZ(eyeX, eyeY);
    const eyeSize = T.MathUtils.lerp(1.24, 1, settings.eyeScale);
    ball(head, eye, [eyeX, eyeY, side * (eyeZ + 0.012 + raise / 1.18)], [0.085 * eyeSize, 0.105 * eyeSize, 0.035], false);
    const noseZ = surfaceZ(1.1, -0.13);
    ball(head, dark, [1.1, -0.13, side * (noseZ + 0.006 + raise / 1.18)], [0.027, 0.039, 0.02], false);
  }
  // Tube UVs run 0..1 along each strap, so the grain is tiled many times along its length.
  if (options.bridle) {
    const leather = edgeStitched(fabricMaterial('#5b3826', fabrics.bridle ?? 'current', [12, 0.3]));
    if (model) addModelBridle(head, model, leather, pileLength);
    else addBridle(head, leather, settings, !!h.blinker, pileLength);
  }

  // Mane and tail are real hairs that sway in the vertex shader. The mane is grown in body coordinates and hangs from
  // the body: it rides the neck, and the shader turns only the hair at the poll with the head, which now nods far more.
  const maneHair = hairMaterials('mane'), tailHair = hairMaterials('tail');
  const mane = new T.Mesh(maneGeometry(settings, !!h.blinker, model), maneHair.material);
  mane.name = 'hair-mane';
  mane.castShadow = mane.receiveShadow = true;
  mane.customDepthMaterial = maneHair.depth;
  // The sway reaches outside the resting bounds, so the box must not cull it.
  mane.frustumCulled = false;
  body.add(mane);
  const tail = new T.Group();
  tail.position.set(...TAIL_ROOT);
  body.add(tail);
  // A small stuffed dock closes the root, where the hairs are sewn in.
  ball(tail, hair, [-0.12, 0, 0], [0.12, 0.1, 0.1]).name = 'tail-dock';
  const tailMesh = new T.Mesh(tailGeometry(settings, model), tailHair.material);
  tailMesh.name = 'hair-tail';
  tailMesh.castShadow = tailMesh.receiveShadow = true;
  tailMesh.customDepthMaterial = tailHair.depth;
  tailMesh.frustumCulled = false;
  tail.add(tailMesh);

  // Saddlecloth drapes over the back. Numbers are printed on both physical sides.
  const clothPoint = (x: number, t: number, lift = 0): Point => {
    // Follow the actual blended shell, including where the feet meet the belly.
    let low = 0;
    let high = 1.6;
    for (let i = 0; i < 16; i++) {
      const r = (low + high) / 2;
      if (bodyDistance(x, 1.22 + r * Math.cos(t), r * Math.sin(t), settings, false) < 0) low = r;
      else high = r;
    }
    const r = (low + high) / 2 + Math.max(0.025, pileLength + 0.012) + lift;
    return [x, 1.22 + r * Math.cos(t), r * Math.sin(t)];
  };
  const clothGeometry = model ? modelCloth(model.saddle.cloth, pileLength) : new T.PlaneGeometry(1.08, 2.8, 10, 24);
  if (!model) {
    const pos = clothGeometry.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const t = pos.getY(i) / 1.4 * 1.72;
      pos.setXYZ(i, ...clothPoint(pos.getX(i) - 0.65, t));
    }
    clothGeometry.computeVertexNormals();
  }
  // The owner's silks where they are known, else the plain blue cloth.
  const clothMaterial = saddleClothMaterial('#234b98', silks && clothSilks(silks, clothGeometry));
  clothMaterial.side = T.DoubleSide;
  addHem(clothGeometry);
  const saddle = new T.Mesh(clothGeometry, clothMaterial);
  saddle.castShadow = saddle.receiveShadow = true;
  body.add(saddle);
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 192;
  const ctx = canvas.getContext('2d')!;
  ctx.clearRect(0, 0, 256, 192);
  ctx.textAlign = 'center';
  // On silks the print takes the ink that stands off the body colour, edged in the other, so it reads over any pattern.
  const ink = silks ? (dyeLuminance(silks.body) > 0.35 ? ['#1b1b1e', '#fff8e9'] : ['#fff8e9', '#1b1b1e']) : ['#fff8e9'];
  const printText = (c: CanvasRenderingContext2D, text: string, x: number, y: number, edge: number, maxWidth?: number) => {
    if (ink[1]) {
      c.strokeStyle = ink[1];
      c.lineWidth = edge;
      c.lineJoin = 'round';
      c.strokeText(text, x, y, maxWidth);
    }
    c.fillStyle = ink[0];
    c.fillText(text, x, y, maxWidth);
  };
  ctx.font = 'bold 146px sans-serif';
  printText(ctx, String(h.number), 128, 132, 12);
  ctx.font = 'bold 22px sans-serif';
  printText(ctx, h.name, 128, 176, 5, 230);
  const printMap = new T.CanvasTexture(canvas);
  printMap.colorSpace = T.SRGBColorSpace;
  // The number is printed into the weave: the same cotton relief shows through it.
  const printMaterial = clothDrape(new T.MeshStandardMaterial({map: printMap, bumpMap: weaveTexture(6), bumpScale: 0.6, roughness: 0.95, transparent: true, depthWrite: false}), false);
  for (const side of [-1, 1]) {
    const geometry = model ? modelCloth(model.saddle[side < 0 ? 'printL' : 'printR'], pileLength) : new T.PlaneGeometry(1, 1, 12, 12);
    if (!model) {
      const vertices = geometry.attributes.position;
      for (let i = 0; i < vertices.count; i++) {
        const x = -0.65 + vertices.getX(i) * 0.9 * side;
        const t = side * (1.25 - vertices.getY(i) * 0.85);
        vertices.setXYZ(i, ...clothPoint(x, t, 0.008));
      }
      geometry.computeVertexNormals();
    }
    const print = new T.Mesh(geometry, printMaterial);
    body.add(print);
  }
  // The number is printed on the cloth's top as well, for the view from above (the sides are hidden there).
  {
    const top = document.createElement('canvas');
    top.width = top.height = 128;
    const tctx = top.getContext('2d')!;
    tctx.textAlign = 'center';
    tctx.textBaseline = 'middle';
    tctx.font = 'bold 104px sans-serif';
    printText(tctx, String(h.number), 64, 70, 9, 112);
    const topMap = new T.CanvasTexture(top);
    topMap.colorSpace = T.SRGBColorSpace;
    const geometry = new T.PlaneGeometry(1, 1, 8, 8);
    const vertices = geometry.attributes.position;
    for (let i = 0; i < vertices.count; i++)
      vertices.setXYZ(i, ...clothPoint(-0.65 + vertices.getX(i) * 0.8, -vertices.getY(i) * 0.7, 0.03));
    geometry.computeVertexNormals();
    const topPrint = new T.Mesh(geometry, clothDrape(new T.MeshStandardMaterial({map: topMap, bumpMap: weaveTexture(5), bumpScale: 0.6, roughness: 0.95, transparent: true, depthWrite: false}), false));
    topPrint.name = 'saddlecloth-top-number';
    body.add(topPrint);
  }
  if (options.labels !== false) {
    const plate = label(`${h.number}  ${h.name}`);
    plate.position.set(0, 8, 0);
    plate.scale.set(18, 4.5, 1);
    plate.name = 'nameplate';
    g.add(plate);
    const num = label(String(h.number), 128);
    num.name = 'numberplate';
    num.position.set(0, 4.4, 0);
    num.scale.set(2.2, 2.2, 1);
    g.add(num);
  }
  // Both modelled and procedural ears rotate at the seam where they enter the skull.
  const ears = head.children.filter(child => child.name === 'cupped-cloth-ear').map(child => {
    const ear = child as T.Mesh;
    ear.geometry.computeBoundingBox();
    const bounds = ear.geometry.boundingBox!;
    const joint = new T.Group();
    bounds.getCenter(joint.position);
    joint.position.y = bounds.min.y + 0.04;
    ear.updateMatrix();
    joint.position.applyMatrix4(ear.matrix);
    ear.position.sub(joint.position);
    joint.add(ear);
    head.add(joint);
    return joint;
  });
  g.userData.plushRig = {ears, body, head, tail, legs, neck: headRig(nodding), hair: {mane: {uniforms: maneHair.uniforms, mesh: mane}, tail: {uniforms: tailHair.uniforms, mesh: tailMesh}}} satisfies PlushRig;
  return g;
}

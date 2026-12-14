import * as T from 'three';
import {seeded} from './scenery';
import {photoTextures, type PhotoSet} from './photoTextures';
import {CONCRETE_TILE, concreteMaterial} from './surfaceFinish';
import {apronTexture} from './scenery';

// UVs use metres divided by the material tile size.
const canvas = (w: number, h: number) => {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  return c;
};

function texture(c: HTMLCanvasElement, colour = true) {
  const t = new T.CanvasTexture(c);
  if (colour) t.colorSpace = T.SRGBColorSpace;
  t.wrapS = t.wrapT = T.RepeatWrapping;
  t.anisotropy = 8;
  return t;
}

/** Copies of a scan's maps for uv in metres / `tile` (the images are shared; only the repeat differs). */
function scan(set: PhotoSet, tile: number) {
  const copy = (t: T.Texture) => {
    const c = t.clone();
    c.repeat.setScalar(tile / set.size);
    c.needsUpdate = true;
    return c;
  };
  return {map: copy(set.map), roughnessMap: copy(set.roughnessMap), normalMap: copy(set.normalMap)};
}

function stitchedCloth() {
  const c = canvas(512, 512), g = c.getContext('2d')!;
  g.fillStyle = '#fffaf2';
  g.fillRect(0, 0, 512, 512);
  const random = seeded(77);
  g.strokeStyle = 'rgba(97,67,48,.08)';
  for (let i = 0; i < 2600; i++) {
    const x = random() * 512, y = random() * 512;
    g.beginPath();
    g.moveTo(x, y);
    g.lineTo(x + 9, y + random() * 6 - 3);
    g.stroke();
  }
  g.lineWidth = 3;
  g.lineCap = 'round';
  g.strokeStyle = 'rgba(86,66,51,.42)';
  g.setLineDash([10, 6]);
  g.strokeRect(6, 6, 500, 500);
  return texture(c);
}

/** A ceiling of square panels `tile` metres a side with one recessed downlight each (lit in the emissive map). */
function ceilingMaps(base: string, lamps: number, tile: number) {
  const size = 256, px = size / tile;
  const c = canvas(size, size), g = c.getContext('2d')!;
  const e = canvas(size, size), ge = e.getContext('2d')!;
  g.fillStyle = base;
  g.fillRect(0, 0, size, size);
  ge.fillStyle = '#000';
  ge.fillRect(0, 0, size, size);
  g.strokeStyle = 'rgba(0,0,0,0.25)';
  g.lineWidth = 2;
  const step = tile / lamps;
  for (let i = 0; i <= lamps; i++) {
    g.beginPath(); g.moveTo(i * step * px, 0); g.lineTo(i * step * px, size); g.stroke();
    g.beginPath(); g.moveTo(0, i * step * px); g.lineTo(size, i * step * px); g.stroke();
  }
  for (let i = 0; i < lamps; i++)
    for (let j = 0; j < lamps; j++) {
      const x = (i + 0.5) * step * px, y = (j + 0.5) * step * px;
      g.fillStyle = '#fffbea';
      ge.fillStyle = '#fff4dc';
      for (const ctx of [g, ge]) { ctx.beginPath(); ctx.arc(x, y, 3.2, 0, Math.PI * 2); ctx.fill(); }
    }
  return {map: texture(c), emissiveMap: texture(e)};
}

/** White PTFE membrane panels between roof ribs: bright where the sun comes through, seams every `seam` metres. */
function membraneMap(seam: number, tile: number) {
  const size = 256, px = size / tile;
  const c = canvas(size, size), g = c.getContext('2d')!;
  const grad = g.createLinearGradient(0, 0, size, 0);
  grad.addColorStop(0, '#d9d6cf');
  grad.addColorStop(0.5, '#f7f5f0');
  grad.addColorStop(1, '#d9d6cf');
  g.fillStyle = grad;
  g.fillRect(0, 0, size, size);
  g.strokeStyle = 'rgba(120,115,105,0.35)';
  g.lineWidth = 1.5;
  for (let y = 0; y <= tile; y += seam) { g.beginPath(); g.moveTo(0, y * px); g.lineTo(size, y * px); g.stroke(); }
  return texture(c);
}

export type StandLook = {
  /** Concrete of the terraces and structure, the cladding and its panel size, the trim (fascia edges, ledges). */
  concrete: string; cladding: string; panel: [number, number]; metallic: number;
  trim: string;
  /** The room seen through the glass, and the glass's own tint. */
  room: string; glass: string;
  /** Deck and roof soffits: colour, downlights per 6 m. */
  ceiling: string; lamps: number;
  /** The roof's underside: panels, timber (Kyoto), or membrane between ribs (Chukyo); the ribs' paint. */
  under: 'panel' | 'timber' | 'membrane'; underColour: string; ribs: string;
  /** Paving of the apron. */
  paving: string;
};

export type StandMaterials = Record<'concrete' | 'cladding' | 'trim' | 'glass' | 'coveredGlass' | 'mullion' | 'ceiling' | 'roofTop' | 'under' |
  'ribs' | 'membrane' | 'paving' | 'steel' | 'dark', T.MeshStandardMaterial>;

/**
 * The stand's materials for a venue's look. Vertex colours carry the shade of each piece (1 in the open, darker under a
 * deck or the roof: the sun's shadow map only reaches round the field, so the deep overhangs keep their shade baked).
 */
export function standFinish(look: StandLook, snow: number, wet = 0): StandMaterials {
  const photos = photoTextures();
  const shaded = <M extends T.MeshStandardMaterial>(m: M, tile: number) => {
    m.vertexColors = true;
    m.userData.tile = tile;
    return m;
  };
  const concrete = photos
    ? new T.MeshStandardMaterial({color: look.concrete, ...scan(photos.concrete, 9), roughness: 1,
      normalScale: new T.Vector2(0.7, 0.7)})
    : concreteMaterial(apronTexture(), look.concrete);
  // The concrete scan is dark: lift it toward the look's colour.
  if (photos) concrete.color.multiplyScalar(1.5);
  const cladTile = look.panel[0] * 4;
  const cloth = stitchedCloth();
  const fabric = (color: T.ColorRepresentation) => new T.MeshStandardMaterial({color, map: cloth, roughness: 1});
  const cladding = fabric(look.cladding);
  const trim = fabric(look.trim);
  const glass = fabric(new T.Color(look.glass).lerp(new T.Color('#a4bfca'), 0.68));
  const coveredGlass = glass.clone();
  coveredGlass.color.multiplyScalar(0.8);
  const mullion = fabric('#d5cfbd');
  const lights = ceilingMaps(look.ceiling, look.lamps, 6);
  const ceiling = new T.MeshStandardMaterial({color: '#ffffff', map: lights.map, emissive: '#ffffff',
    emissiveMap: lights.emissiveMap, emissiveIntensity: 0.9, roughness: 0.85});
  const roofTop = fabric('#c7c4be');
  concrete.color.multiplyScalar(1 - 0.12 * wet);
  roofTop.color.multiplyScalar(1 - 0.17 * wet);
  roofTop.color.lerp(new T.Color(2.2, 2.2, 2.3), snow * 0.8);
  const under = fabric(look.underColour);
  const ribs = fabric(look.ribs);
  const membrane = new T.MeshStandardMaterial({color: '#e9e6df', map: membraneMap(1.5, 6), emissive: '#fff8ec',
    emissiveIntensity: look.under === 'membrane' ? 0.22 : 0.08, roughness: 0.7, side: T.DoubleSide});
  const paving = photos
    ? new T.MeshStandardMaterial({color: look.paving, ...scan(photos.paving, 3.6), roughness: 1, normalScale: new T.Vector2(0.8, 0.8)})
    : new T.MeshStandardMaterial({color: look.paving, map: apronTexture(), roughness: 0.9});
  // The paver scan is warm and dark: grey it toward the look's colour and lift it.
  if (photos) paving.color.multiplyScalar(1.5).multiply(new T.Color(0.92, 0.98, 1.08));
  paving.userData.wetGloss = 0.12;
  paving.polygonOffset = true;
  paving.polygonOffsetFactor = -2;
  paving.polygonOffsetUnits = -2;
  const steel = fabric('#c9ccce');
  const dark = new T.MeshStandardMaterial({color: '#2a2d30', roughness: 0.7});
  return {
    concrete: shaded(concrete, 9), cladding: shaded(cladding, cladTile), trim: shaded(trim, CONCRETE_TILE),
    glass: shaded(glass, 4), coveredGlass: shaded(coveredGlass, 4), mullion: shaded(mullion, 4), ceiling: shaded(ceiling, 6), roofTop: shaded(roofTop, 3),
    under: shaded(under, look.under === 'timber' ? 4 : 6), ribs: shaded(ribs, 4), membrane: shaded(membrane, 6),
    paving: shaded(paving, 3.6), steel: shaded(steel, 4), dark: shaded(dark, 4),
  };
}

import * as T from 'three';

// Local UVs keep the stitches attached to each piece, including the curved rails.
type Finish = 'wrap' | 'hem';
const patterns = new Map<Finish, HTMLCanvasElement>();

function pattern(finish: Finish) {
  const cached = patterns.get(finish);
  if (cached) return cached;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 512;
  const g = canvas.getContext('2d')!;
  g.fillStyle = '#fffcf6';
  g.fillRect(0, 0, 512, 512);
  g.lineCap = 'round';
  for (let i = 0; i < 512; i += 4) {
    g.fillStyle = 'rgba(110,75,48,.055)';
    g.fillRect(i, 0, 1, 512);
    g.fillRect(0, i, 512, 1);
  }
  g.beginPath();
  if (finish === 'wrap') {
    // Four turns per repeat. Duplicate the crossing at both tile boundaries.
    for (let x = -128; x <= 512; x += 128) {
      g.moveTo(x, 0);
      g.lineTo(x + 128, 512);
    }
  } else {
    g.roundRect(20, 20, 472, 472, 24);
  }
  g.lineWidth = 13;
  g.strokeStyle = 'rgba(91,60,35,.22)';
  g.stroke();
  g.lineWidth = 7;
  g.strokeStyle = 'rgba(255,255,250,.9)';
  g.setLineDash(finish === 'wrap' ? [22, Math.hypot(128, 512) / 16 - 22] : [16, 13]);
  g.stroke();
  patterns.set(finish, canvas);
  return canvas;
}

export function cloth(color: string, finish: Finish, along: 'u' | 'v', repeats: number) {
  const map = new T.CanvasTexture(pattern(finish));
  map.colorSpace = T.SRGBColorSpace;
  map.wrapS = map.wrapT = T.RepeatWrapping;
  map.anisotropy = 8;
  if (along === 'v') map.rotation = Math.PI / 2;
  map.repeat.x = repeats;
  return new T.MeshStandardMaterial({color, map, roughness: 1});
}

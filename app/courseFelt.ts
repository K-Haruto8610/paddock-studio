import * as T from 'three';
import {seeded} from './scenery';

// A seamless swatch of overlapping, randomly curled threads. Mipmaps blend
// individual fibres into the base dye as the camera pulls away.
function feltSwatch() {
  const canvas = document.createElement('canvas');
  const size = 512;
  canvas.width = canvas.height = size;
  const c = canvas.getContext('2d')!;
  const random = seeded(1214);
  c.fillStyle = '#808080';
  c.fillRect(0, 0, size, size);
  c.lineCap = 'round';
  c.globalAlpha = 0.34;
  for (let i = 0; i < 32000; i++) {
    const x = random() * size, y = random() * size;
    const angle = random() * 2 * Math.PI, length = 3 + random() * 14;
    const dx = Math.cos(angle) * length, dy = Math.sin(angle) * length;
    const curl = random() - 0.5;
    c.lineWidth = 0.8 + random() * 1.7;
    c.strokeStyle = random() < 0.5 ? '#fff' : '#000';
    c.beginPath();
    for (const u of [x, x < size / 2 ? x + size : x - size]) {
      for (const v of [y, y < size / 2 ? y + size : y - size]) {
        c.moveTo(u, v);
        c.quadraticCurveTo(u + dx / 2 - dy * curl, v + dy / 2 + dx * curl, u + dx, v + dy);
      }
    }
    c.stroke();
  }
  const map = new T.CanvasTexture(canvas);
  map.wrapS = map.wrapT = T.RepeatWrapping;
  map.anisotropy = 4;
  return map;
}

/** Share of the sky's reflection felt keeps: little when dry, more as a film of water covers the fibres. */
export const feltReflection = (wet: number) => T.MathUtils.lerp(0.24, 0.8, wet);

// Run before weather tinting (which takes the roughness set here down in the rain) and before horses, shadows and HUD
// are added. The standing grass (`userData.finished`) makes its own finish, so every stretch of it looks the same.
export function feltCourse(scene: T.Scene, wet: number) {
  const swatch = feltSwatch();
  const seen = new Set<T.Material>();
  scene.traverse(object => {
    if (!(object instanceof T.Mesh)) return;
    for (const m of Array.isArray(object.material) ? object.material : [object.material]) {
      if (seen.has(m) || m.userData.finished) continue;
      seen.add(m);
      if (m instanceof T.MeshStandardMaterial) {
        m.metalness = 0;
        m.roughness = 1;
        m.roughnessMap = null;
        m.normalScale.multiplyScalar(0.12);
        m.envMapIntensity *= feltReflection(wet);
        if (m instanceof T.MeshPhysicalMaterial) m.clearcoat *= wet;
      } else if (!(m instanceof T.MeshBasicMaterial)) continue;

      const compile = m.onBeforeCompile.bind(m);
      const key = m.customProgramCacheKey();
      m.customProgramCacheKey = () => key + '|course-felt';
      m.onBeforeCompile = (shader, renderer) => {
        compile(shader, renderer);
        shader.uniforms.courseFelt = {value: swatch};
        // mvPosition includes instancing and the animated turf deformation.
        shader.vertexShader = 'varying vec3 feltPoint;\n' + shader.vertexShader.replace(
          '#include <project_vertex>', `#include <project_vertex>
          feltPoint = (vec4(mvPosition.xyz, 0.0) * viewMatrix).xyz + cameraPosition;`);
        shader.fragmentShader = 'uniform sampler2D courseFelt; varying vec3 feltPoint;\n' +
          shader.fragmentShader.replace('#include <opaque_fragment>', `
          vec3 fp = feltPoint * 0.52;
          vec3 fn = cross(dFdx(fp), dFdy(fp));
          vec3 weights = fn * fn;
          weights /= max(dot(weights, vec3(1.0)), 1e-24);
          float nap = dot(weights, vec3(texture2D(courseFelt, fp.yz).r,
            texture2D(courseFelt, fp.zx).r, texture2D(courseFelt, fp.xy).r));
          float rim = 1.0 - abs(dot(normalize(fn + vec3(1e-20)), normalize(cameraPosition - feltPoint)));
          outgoingLight *= vec3(1.04, 0.99, 0.91) * (0.52 + nap);
          outgoingLight += (0.15 * outgoingLight + vec3(0.036,0.028,0.019)) * rim * rim;
          #include <opaque_fragment>`);
      };
    }
  });
  return () => swatch.dispose();
}

import * as T from 'three';
import {GTAOShader, generateMagicSquareNoise} from 'three/addons/shaders/GTAOShader.js';
import {FullScreenQuad} from 'three/addons/postprocessing/Pass.js';

/** Use the race depth buffer so animated hooves, grass and alpha-tested hair need no second geometry pass. */
export function raceOcclusion(renderer: T.WebGLRenderer, camera: T.PerspectiveCamera, offline: boolean) {
  const picture = new T.WebGLRenderTarget(1, 1, {
    depthTexture: new T.DepthTexture(1, 1), samples: offline ? 0 : 4,
    colorSpace: T.SRGBColorSpace, internalFormat: 'RGBA8',
  });
  // Match the display conversion used by TrackScene's frame readback.
  Object.assign(picture, {isXRRenderTarget: true});
  const shade = new T.WebGLRenderTarget(1, 1, {depthBuffer: false});
  const noise = generateMagicSquareNoise();
  const u = T.UniformsUtils.clone(GTAOShader.uniforms);
  u.tDepth.value = picture.depthTexture;
  u.tNoise.value = noise;
  u.cameraProjectionMatrix.value = camera.projectionMatrix;
  u.cameraProjectionMatrixInverse.value = camera.projectionMatrixInverse;
  u.radius.value = 0.85;
  u.thickness.value = 0.55;
  const gtao = new T.ShaderMaterial({
    ...GTAOShader, uniforms: u, depthTest: false, depthWrite: false,
    defines: {...GTAOShader.defines, NORMAL_VECTOR_TYPE: 0, SAMPLES: offline ? 16 : 8},
    fragmentShader: GTAOShader.fragmentShader.replace('discard;', 'gl_FragColor = vec4(1.); return;'),
  });
  const composite = new T.ShaderMaterial({
    depthTest: false, depthWrite: false, toneMapped: false,
    uniforms: {picture: {value: picture.texture}, shade: {value: shade.texture}, depth: {value: picture.depthTexture},
      nearPlane: u.cameraNear, farPlane: u.cameraFar},
    vertexShader: GTAOShader.vertexShader,
    fragmentShader: `
      varying vec2 vUv;
      uniform sampler2D picture, shade;
      uniform highp sampler2D depth;
      uniform float nearPlane, farPlane;
      float distanceAt(vec2 p) {
        return nearPlane * farPlane / (farPlane - texture2D(depth, p).r * (farPlane - nearPlane));
      }
      void main() {
        float z = distanceAt(vUv);
        vec3 rgb = texture2D(picture, vUv).rgb;
        float darkness = 0., weight = 0.;
        if (z < 100.) {
          vec2 size = vec2(textureSize(shade, 0));
          vec2 base = floor(vUv * size) + .5;
          for (int y=-1; y<=1; y++) for (int x=-1; x<=1; x++) {
            vec2 p = (base + vec2(x,y)) / size;
            vec2 d = (p-vUv)*size;
            float w = exp(-dot(d,d) - abs(distanceAt(p)-z) / (.14 + .005*z));
            darkness += w * (1. - texture2D(shade,p).r);
            weight += w;
          }
        }
        gl_FragColor = vec4(rgb * (1. - .32 * (1.-smoothstep(45.,100.,z)) * darkness / max(.01,weight)), 1.);
      }`,
  });
  const quad = new FullScreenQuad(gtao);
  const size = new T.Vector2();
  return {
    depth: picture.depthTexture,
    render(scene: T.Scene) {
      const output = renderer.getRenderTarget();
      if (output) size.set(output.width, output.height);
      else renderer.getDrawingBufferSize(size);
      picture.setSize(size.x, size.y);
      shade.setSize(Math.ceil(size.x / 2), Math.ceil(size.y / 2));
      u.resolution.value.set(shade.width, shade.height);
      u.cameraNear.value = camera.near;
      u.cameraFar.value = camera.far;
      try {
        renderer.setRenderTarget(picture);
        renderer.render(scene, camera);
        renderer.setRenderTarget(shade);
        quad.material = gtao;
        quad.render(renderer);
      } finally {
        renderer.setRenderTarget(output);
      }
      quad.material = composite;
      quad.render(renderer);
    },
    dispose() {
      quad.dispose();
      gtao.dispose();
      composite.dispose();
      noise.dispose();
      shade.dispose();
      picture.dispose();
    },
  };
}

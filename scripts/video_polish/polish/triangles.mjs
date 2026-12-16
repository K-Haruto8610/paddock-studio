import fs from 'node:fs';
import assert from 'node:assert/strict';
import path from 'node:path';
const root = process.argv[2];
const buf = fs.readFileSync(path.join(root, 'work/scene/prototypes.glb'));
const gltf = JSON.parse(buf.toString('utf8', 20, 20 + buf.readUInt32LE(12)));
const rows = fs.readFileSync(path.join(root, 'logs/sprverify.txt'), 'utf8').trim().split(/\r?\n/);
assert.equal(rows.at(-1), 'PASS');
const results = gltf.nodes.filter(n => n.mesh != null).map(node => {
  const name = node.name.replaceAll(':', '_');
  const parts = rows.find(r => r.startsWith(name + ' ')).split(' ');
  assert.equal(parts.length, 7);
  const triangles = gltf.meshes[node.mesh].primitives.reduce((sum, p) => {
    assert.equal(p.mode, 4);
    return sum + gltf.accessors[p.indices ?? p.attributes.POSITION].count / 3;
  }, 0);
  const nonzero = gltf.meshes[node.mesh].primitives.reduce((s, p) => s + countFaces(p), 0);
  return {name, triangles, nonzero, lod0: Number(parts[3]), nanite: Number(parts[5]), valid: parts[6] === 'True'};
});
assert.equal(results.length, 75);
fs.writeFileSync(path.join(root, 'logs/triangles.json'), JSON.stringify(results, null, 2));
for (const mode of ['lod0','nanite']) {
  const diff = results.filter(r => r[mode] !== r.triangles);
  console.log(mode, diff.length, diff.filter(r=>/tree-|shrub-/.test(r.name)).length);
}
console.log(results.filter(r=>r.nonzero !== r.nanite));

function countFaces(primitive) {
  function view(index) {
    const a = gltf.accessors[index], v = gltf.bufferViews[a.bufferView];
    const Type = {5121:Uint8Array,5123:Uint16Array,5125:Uint32Array,5126:Float32Array}[a.componentType];
    const size = a.type === 'VEC3' ? 3 : 1;
    assert(!v.byteStride || v.byteStride === size * Type.BYTES_PER_ELEMENT);
    return new Type(buf.buffer, buf.byteOffset + 28 + buf.readUInt32LE(12) + (v.byteOffset ?? 0) + (a.byteOffset ?? 0), a.count * size);
  }
  const xyz = view(primitive.attributes.POSITION);
  const idx = primitive.indices == null ? null : view(primitive.indices);
  let nonzero = 0;
  for (let i = 0; i < (idx ? idx.length : xyz.length/3); i += 3) {
    const a = 3*(idx ? idx[i] : i), b = 3*(idx ? idx[i+1] : i+1), c = 3*(idx ? idx[i+2] : i+2);
    for (let j=0; j<3; j++) {
      const k = (j+1)%3;
      if ((xyz[b+j]-xyz[a+j])*(xyz[c+k]-xyz[a+k]) !== (xyz[b+k]-xyz[a+k])*(xyz[c+j]-xyz[a+j])) {
        nonzero++;
        break;
      }
    }
  }
  return nonzero;
}
assert(results.every(r => r.valid && r.nonzero === r.nanite), "GLB / Nanite triangle counts differ");

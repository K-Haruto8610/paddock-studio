// node scripts/check_tree_shapes.mjs — measure actual unscaled geometry, including seeded bends and bulges.
import {createServer} from 'vite';
import * as T from 'three';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const server = await createServer({configFile:false,server:{middlewareMode:true,watch:null,hmr:false},optimizeDeps:{noDiscovery:true}});
const {treeModel,shrubModel,SHAPES,foliageMaterial} = await server.ssrLoadModule('/app/treeModels.ts');
const {VARIANTS,barkMaterial} = await server.ssrLoadModule('/app/raceTrees.ts');
await server.close();
for (const m of [foliageMaterial(0), barkMaterial()]) {
  assert.equal(m.roughness,1);
  assert.equal(m.flatShading,false);
}
function normals(g) {
  const n=g.attributes.normal, p=g.attributes.position, seen=new Map();
  const at=i=>new T.Vector3().fromBufferAttribute(n,i);
  for(let i=0;i<n.count;i++){
    const key=new T.Vector3().fromBufferAttribute(p,i).toArray().map(x=>Math.round(x*1e6)).join(',');
    const v=at(i);
    assert(Math.abs(v.length()-1)<1e-5);
    if(seen.has(key)) assert(v.distanceTo(seen.get(key))<1e-5,'split normal '+key);
    seen.set(key,v);
  }
  const id=i=>g.index ? g.index.getX(i) : i;
  for(let i=0;i<(g.index?.count??p.count);i+=3){
    const a=at(id(i)), b=at(id(i+1)), c=at(id(i+2));
    if(a.equals(b)&&a.equals(c)) {
      const face=new T.Triangle(...[i,i+1,i+2].map(j=>new T.Vector3().fromBufferAttribute(p,id(j))));
      // A planar middle panel on the clipped hedge is intentional.
      assert(g.type==='RoundedBoxGeometry'||!g.attributes.uv && Math.max(...a.toArray().map(Math.abs))===1 || face.getArea()===0);
    }
  }
}
// Exact diameter of the horizontal projection, via its convex hull.
function width(points){
  const sorted=points.slice().sort((a,b)=>a.x-b.x||a.z-b.z);
  function half(ps){
    const h=[];
    for(const p of ps){
      while(h.length>1){
        const b=h.at(-1),a=h.at(-2);
        if((b.x-a.x)*(p.z-a.z)>(b.z-a.z)*(p.x-a.x))break;
        h.pop();
      }
      h.push(p);
    }
    return h;
  }
  const h=half(sorted).concat(half(sorted.reverse()));
  return Math.max(...h.map(a=>Math.max(...h.map(b=>Math.hypot(a.x-b.x,a.z-b.z)))));
}
// Split every centreline segment at the mesh intersections. A front face enters a mass.
function measure(path,mesh){
  let longest=0,run=0,outside=0;
  for(let i=1;i<path.length;i++){
    const a=path[i-1],delta=path[i].clone().sub(a),len=delta.length(),dir=delta.normalize();
    const hits=new T.Raycaster(a,dir).intersectObject(mesh,false);
    let depth=0;
    const events=[];
    for(const hit of hits){
      const sign=hit.face.normal.dot(dir)<0?1:-1;
      if(events.some(e=>Math.abs(e.d-hit.distance)<1e-7&&e.sign===sign))continue;
      events.push({d:hit.distance,sign});
      depth-=sign;
    }
    let start=0;
    for(const {d,sign} of [...events,{d:len,sign:0}]){
      const part=Math.min(d,len)-start;
      if(depth>0){run+=part;longest=Math.max(longest,run);}
      else {outside+=part;run=0;}
      if(d>=len)break;
      depth+=sign;start=d;
    }
  }
  return {longest,outside};
}
const rows=[];
for(const [name,s] of Object.entries(SHAPES))for(let v=0;v<VARIANTS;v++){
  const {wood,leaves}=treeModel(name,v);
  normals(wood);normals(leaves);
  const p=leaves.attributes.position,n=s.blobs.length;
  const points=Array.from({length:p.count},(_,i)=>new T.Vector3().fromBufferAttribute(p,i));
  const W=width(points),H=new T.Box3().setFromPoints(points).getSize(new T.Vector3()).y;
  const widths=s.blobs.map((_,i)=>width(points.slice(i*p.count/n,(i+1)*p.count/n))/W);
  const mesh=new T.Mesh(leaves,new T.MeshBasicMaterial({side:T.DoubleSide}));
  const [stem,...branches]=wood.userData.paths;
  const inside=measure(stem,mesh).longest/H;
  const exposed=Math.max(...branches.map(b=>measure(b,mesh).outside))/W;
  const diam=i=>2*stem[i].distanceTo(new T.Vector3().fromBufferAttribute(wood.attributes.position,i*33));
  const root=diam(0),top=diam(stem.length-1);
  assert(Math.abs(root-2*(1.25*1.35*s.radius+0.018))<1e-5);
  assert(Math.abs(top-2*(1.25*(s.leader?0.12:0.82)*s.radius+0.018))<1e-5);
  rows.push({name,v,n,W,H,root,top,widths,inside,exposed,ok:n>=2&&n<=4&&Math.min(...widths)>=.4&&Math.max(...widths)>=.6&&inside>=.15&&exposed<=.15});
}
for(const form of ['ball','hedge'])for(let i=0;i<3;i++){
  const {core,leaves,twigs}=shrubModel(form,i);
  normals(core);normals(leaves);if(form==='hedge')normals(twigs);
}
assert.equal(rows.length,18);
await fs.mkdir('outputs/felt-shots',{recursive:true});
await fs.writeFile('outputs/felt-shots/measurements.json',JSON.stringify(rows,null,2));
console.table(rows.map(({name,v,inside,exposed,ok})=>({name,v,inside,exposed,ok})));
assert(rows.every(r=>r.ok));

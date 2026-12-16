// node scripts/check_tree_shapes.mjs — measure actual unscaled geometry, including seeded bends and bulges.
import {createServer} from 'vite';
import * as T from 'three';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
const server = await createServer({configFile:false,server:{middlewareMode:true,watch:null,hmr:false},optimizeDeps:{noDiscovery:true}});
const {treeModel,shrubModel,SHAPES,foliageMaterial,MAPLE_LEAF} = await server.ssrLoadModule('/app/treeModels.ts');
const {VARIANTS,barkMaterial} = await server.ssrLoadModule('/app/raceTrees.ts');
await server.close();
for (const m of [foliageMaterial(0,'boa'), foliageMaterial(0,'leaf'), barkMaterial()]) {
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
// Front (+Z toward the origin, right = +x) or side (+X toward the origin, right = −z) silhouette of the masses on a 5 cm
// grid, and the asymmetry figures of STYLE_GUIDE「非対称の測定と検収」 (trunk axis at x = 0). Recorded, not judged.
function silhouette(points,tris,side){
  const cell=0.05,px=p=>side?-p.z:p.x;
  const xs=points.map(px),ys=points.map(p=>p.y);
  const x0=Math.min(...xs),y0=Math.min(...ys);
  const nx=Math.ceil((Math.max(...xs)-x0)/cell)+1,ny=Math.ceil((Math.max(...ys)-y0)/cell)+1;
  const grid=new Uint8Array(nx*ny);
  for(let t=0;t<tris.length;t+=3){
    const [a,b,c]=[0,1,2].map(k=>[(xs[tris[t+k]]-x0)/cell,(ys[tris[t+k]]-y0)/cell]);
    const d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
    if(Math.abs(d)<1e-12)continue;
    for(let i=Math.floor(Math.min(a[0],b[0],c[0]));i<=Math.ceil(Math.max(a[0],b[0],c[0]));i++)
      for(let j=Math.floor(Math.min(a[1],b[1],c[1]));j<=Math.ceil(Math.max(a[1],b[1],c[1]));j++){
        const l1=((b[1]-c[1])*(i+.5-c[0])+(c[0]-b[0])*(j+.5-c[1]))/d,l2=((c[1]-a[1])*(i+.5-c[0])+(a[0]-c[0])*(j+.5-c[1]))/d;
        if(l1>=0&&l2>=0&&l1+l2<=1&&i>=0&&j>=0&&i<nx&&j<ny)grid[j*nx+i]=1;
      }
  }
  const X=i=>x0+(i+.5)*cell,Y=j=>y0+(j+.5)*cell;
  let area=0,sx=0,minX=Infinity,maxX=-Infinity,top=-1,bottomL=Infinity,bottomR=Infinity;
  for(let j=0;j<ny;j++)for(let i=0;i<nx;i++)if(grid[j*nx+i]){
    area++;sx+=X(i);minX=Math.min(minX,X(i));maxX=Math.max(maxX,X(i));top=Math.max(top,j);
    if(X(i)<0)bottomL=Math.min(bottomL,Y(j));else bottomR=Math.min(bottomR,Y(j));
  }
  const row=j=>[...Array(nx).keys()].filter(i=>grid[j*nx+i]).map(X);
  const apexRow=row(top),apex=(Math.min(...apexRow)+Math.max(...apexRow))/2;
  const heightAt=x=>{const ys=[];for(let j=0;j<ny;j++)for(let i=0;i<nx;i++)if(grid[j*nx+i]&&Math.abs(X(i)-x)<cell/2)ys.push(Y(j));return (Math.min(...ys)+Math.max(...ys))/2;};
  let both=0,either=0;
  for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
    const m=Math.round((-X(i)-x0)/cell-.5),mirror=m>=0&&m<nx&&grid[j*nx+m];
    if(grid[j*nx+i]&&mirror)both++;if(grid[j*nx+i]||mirror)either++;
  }
  const w=maxX-minX+cell,h=(top+1)*cell-(Math.min(...ys)-y0);
  const r3=x=>Math.round(x*1000)/1000;
  return {w:r3(w),h:r3(h),centroid:r3(sx/area/w),apex:r3(apex/w),apexFromBox:r3((apex-(minX+maxX)/2)/w),spread:r3((maxX+minX)/w),
    sideHeights:r3((heightAt(maxX)-heightAt(minX))/h),bottoms:r3((bottomR-bottomL)/h),mirrorIoU:r3(both/either)};
}
const rows=[];
for(const [name,s] of Object.entries(SHAPES))for(let v=0;v<VARIANTS;v++){
  const {wood,leaves,type}=treeModel(name,v);
  normals(wood);normals(leaves);
  const {masses,leaves:leafRange}=leaves.userData;
  const p=leaves.attributes.position;
  const at=i=>new T.Vector3().fromBufferAttribute(p,i);
  const groups=masses.map(({start,count})=>Array.from({length:count},(_,k)=>at(start+k)));
  const points=groups.flat();
  const W=width(points),H=new T.Box3().setFromPoints(points).getSize(new T.Vector3()).y;
  const widths=groups.map(g=>width(g)/W);
  // The crown body: the masses' triangles only (the maple's leaves lie on its domes and are counted separately).
  const end=masses.at(-1).start+masses.at(-1).count;
  const tris=Array.from(leaves.index.array).filter((_,k,all)=>all[k-k%3]<end&&all[k-k%3+1]<end&&all[k-k%3+2]<end);
  const body=new T.BufferGeometry();body.setAttribute('position',p);body.setIndex(tris);
  const mesh=new T.Mesh(body,new T.MeshBasicMaterial({side:T.DoubleSide}));
  const {trunks,branches}=wood.userData;
  const inside=Math.min(...trunks.map(t=>measure(t,mesh).longest))/H;
  const exposed=Math.max(...branches.map(b=>measure(b,mesh).outside))/W;
  const stem=trunks[0];
  const diam=i=>2*stem[i].distanceTo(new T.Vector3().fromBufferAttribute(wood.attributes.position,i*33));
  const root=diam(0),top=diam(stem.length-1);
  assert(Math.abs(root-2*(1.25*1.35*s.radius+0.018))<1e-5,name+v+' root '+root);
  assert(Math.abs(top-2*(1.25*(s.leader?0.12:0.82)*s.radius+0.018))<1e-5,name+v+' top '+top);
  const relative=points.map(q=>q.clone());
  const front=silhouette(relative,tris,false),side=silhouette(relative,tris,true);
  const n=masses.length;
  const leafMix=s.form==='dome'?{small:leafRange.small,large:leafRange.large,smallShare:Math.round(leafRange.small/(leafRange.small+leafRange.large)*1000)/1000,length:MAPLE_LEAF}:null;
  const ok=n>=2&&n<=4&&Math.min(...widths)>=.4&&Math.max(...widths)>=.6&&inside>=.15&&exposed<=.15&&(!leafMix||leafMix.small>0&&leafMix.large>0);
  rows.push({name,v,type:type.name,n,W,H,root,top,widths,inside,exposed,trunks:trunks.length,branches:branches.length,leafMix,front,side,ok});
}
for(const form of ['ball','hedge'])for(let i=0;i<3;i++){
  const {core,leaves,twigs}=shrubModel(form,i);
  normals(core);normals(leaves);if(form==='hedge')normals(twigs);
}
assert.equal(rows.length,18);
await fs.mkdir('outputs/felt-shots',{recursive:true});
await fs.writeFile('outputs/felt-shots/measurements.json',JSON.stringify(rows,null,2));
const f=x=>Math.round(x*1000)/1000;
console.table(rows.map(({name,type,n,widths,inside,exposed,branches,leafMix,ok})=>({name,type,n,minW:f(Math.min(...widths)),maxW:f(Math.max(...widths)),inside:f(inside),exposed:f(exposed),branches,small:leafMix?.smallShare??'',ok})));
console.table(rows.filter(r=>['cherry','zelkova','ginkgo','maple'].includes(r.name)).map(({name,type,front})=>({name,type,...front})));
assert(rows.every(r=>r.ok));

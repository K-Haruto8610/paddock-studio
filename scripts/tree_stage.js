import * as T from 'three';
import {treeModel, SHAPES, shrubModel} from '../app/treeModels';
import {leafInstances, barkMaterial, BARK, VARIANTS} from '../app/raceTrees';
import {dayOfYear, foliage, shrubFoliage} from '../app/raceSeason';
import {shrubCoreTransform} from '../app/raceShrubs';
import {feltCourse} from '../app/courseFelt';

// Vite-only inspection stage. No changes to the race scene or published inputs.
export function inspectionStage() {
  const renderer = new T.WebGLRenderer({antialias:true});
  renderer.setSize(1600,850);
  const sheet = document.createElement('canvas');
  sheet.width=1600; sheet.height=850;
  const ctx=sheet.getContext('2d');
  const dates=['20260222','20260405','20260412','20260531','20261115','20260927'];
  const names=[...Object.keys(SHAPES),'azalea','enkianthus','box'];
  function draw(name,variant,date,side,mode) {
    const day=dayOfYear(date), tree=Object.hasOwn(SHAPES,name);
    const model=tree?treeModel(name,variant):shrubModel(name==='azalea'?'ball':'hedge',variant);
    const look=tree?foliage(['pine','camphor'].includes(name)?'evergreen':name,day,0):shrubFoliage(name,day,0,0);
    const scene=new T.Scene();
    scene.background=new T.Color('#f2eee5');
    scene.add(new T.HemisphereLight(0xffffff,0xd8c7a8,1.7));
    const light=new T.DirectionalLight(0xfff6ea,2.1);
    light.position.set(3,6,5);scene.add(light);
    const wood=tree?model.wood:model.twigs;
    if(tree||name==='enkianthus'){
      const bark=barkMaterial();bark.color.set(tree?BARK[name]:'#775640');
      scene.add(new T.Mesh(wood,bark));
    }
    if(!tree&&look.leaf>=.35){
      const core=new T.Mesh(model.core,new T.MeshStandardMaterial({color:look.main.clone().multiplyScalar(.72),roughness:1}));
      core.applyMatrix4(shrubCoreTransform(look.leaf));
      scene.add(core);
    }
    // As in the race: a bare deciduous tree draws no crown (STYLE_GUIDE「季節と枝」).
    const bare=tree&&look.leaf<=0&&look.bloom<=0;
    const leaves=leafInstances(model.leaves,0,[look],[bare?new T.Matrix4().makeScale(0,0,0):new T.Matrix4()],2203,
      tree&&model.shape.form==='dome'?'leaf':'boa');
    scene.add(leaves);
    feltCourse(scene,0);
    if(mode==='normal')scene.overrideMaterial=new T.MeshNormalMaterial();
    if(mode==='outline')scene.overrideMaterial=new T.MeshBasicMaterial({color:0x182132});
    const h=tree?model.shape.height:name==="azalea"?1.28:2.1;
    const camera=new T.OrthographicCamera(-h,h,h*850/1600,-h*850/1600,.01,100);
    const centre=tree?h*.5:.5;
    camera.position.set(side?35:0,centre,side?0:35);
    camera.lookAt(0,centre,0);
    camera.updateMatrixWorld();
    renderer.render(scene,camera);
    ctx.drawImage(renderer.domElement,0,0);
    ctx.fillStyle='#242831';ctx.font='22px monospace';
    ctx.fillText([name,tree?model.type.name:variant,date,side?'side':'front',mode].join('  '),18,32);
    if(tree&&mode==='numbered')model.type.masses.forEach((b,i)=>{
      const p=new T.Vector3(...b.c).project(camera);
      const x=800+800*p.x,y=425-425*p.y;
      ctx.beginPath();ctx.arc(x,y,16,0,Math.PI*2);ctx.fillStyle='#202836';ctx.fill();
      ctx.fillStyle='white';ctx.fillText(String(i+1),x-7,y+7);
    });
    scene.traverse(o=>{if(o.material)o.material.dispose()});
    leaves.geometry.dispose();
    scene.overrideMaterial?.dispose();
    return {jpg:sheet.toDataURL('image/jpeg',.96).split(',')[1],leaf:look.leaf,bloom:look.bloom,main:look.main.getHexString()};
  }
  const jobs=[];
  for(const name of names){
    for(let v=0;v<VARIANTS;v++)for(const side of [false,true])
      for(const mode of ['numbered','normal','outline'])jobs.push([name,v,'20260531',side,mode]);
    for(const date of dates)jobs.push([name,0,date,false,'season']);
  }
  return {jobs,draw};
}

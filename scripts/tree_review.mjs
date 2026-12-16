import sharp from 'sharp';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';

const root = 'outputs/felt-shots';
const records = JSON.parse(await fs.readFile(root + '/models/f2-index.json','utf8'));
const shots = ['trees','cherry','cherryWide','cherryLate','derby','dirt','hedge'];
const photos = shots.flatMap(n=>['before-','after-'].map(k=>k+n+'.jpg'));
const files = mode => records.filter(x=>x.file.includes('-'+mode+'.')).map(x=>'models/'+x.file);
assert.equal(new Set(records.map(r=>r.file)).size,216);
const groups = [
  ['shots','旧版と候補',photos,2,480,255],
  ['shapes','正面・側面',files('numbered'),6,240,128],
  ['seasons','季節と開催日',files('season'),6,230,122],
  ['normal','法線',files('normal'),6,240,128],
  ['outline','輪郭',files('outline'),6,240,128],
];
let html = '<!doctype html><meta charset="utf-8"><title>F2 検収</title><style>body{font:16px sans-serif;margin:24px;background:#f3f2ef}section{display:grid;gap:4px}img{width:100%;display:block}a{color:#234}body.full img{width:1600px}body.full section{grid-template-columns:repeat(2,1600px)!important}button{position:sticky;top:0;padding:12px}</style><h1>F2 検収候補　版28</h1><button onclick="document.body.classList.toggle(\'full\')">等倍／一覧</button>　画像を選ぶと原寸で開きます。<p>左から2/22、4/5、4/12、5/31、11/15、9/27。樹種はケヤキ、イチョウ、桜、モミジ、クスノキ、マツ、ツツジ、ドウダンツツジ、イヌツゲの順。</p>';
for(const [key,title,list,n,w,h] of groups){
  html+='<h2>'+title+'</h2><section style="grid-template-columns:repeat('+n+',1fr)">';
  const layers=[];
  for(const [i,file] of list.entries()){
    const image=sharp(root+'/'+file), meta=await image.metadata();
    assert.equal(meta.width,1600);assert.equal(meta.height,850);
    layers.push({input:await image.resize(w,h).toBuffer(),left:i%n*w,top:Math.floor(i/n)*h});
    html+='<a href="'+file+'"><img loading="lazy" src="'+file+'" alt="'+file+'"></a>';
  }
  html+='</section>';
  await sharp({create:{width:n*w,height:Math.ceil(list.length/n)*h,channels:3,background:'white'}}).composite(layers).jpeg({quality:93}).toFile(root+'/'+key+'.jpg');
}
await fs.writeFile(root+'/index.html',html);

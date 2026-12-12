import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {summarize} from '../../app/whatIf.ts';
const data = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const point = data.corners[0];
const condition = {horse:data.nums[0],metric:'rank',value:1,lane:null};
const n = data.nums.length;
const times = [];
for (let i=0; i<100; i++) {
  const start = performance.now();
  const result = summarize(data,point,{...condition,value:1+i%n});
  times.push(performance.now()-start);
  assert.equal(result.count,point.rank.filter((r,j)=>j%n===0 && Math.abs(r-1-i%n)<=1).length);
  assert.equal(Boolean(result.result),result.count>=50);
  for(const h of result.result??[]) assert.equal(h.hist.reduce((a,b)=>a+b),result.count);
}
for(const count of [49,50,1000]){
  const gap = data.finish.map((_,i)=>i<count*n?1.5:1.51);
  const test = summarize(data,{...point,gap,lane:gap.map(()=>1)},{...condition,metric:'gap',value:0,lane:1});
  assert.equal(test.count,count);
  assert.equal(Boolean(test.result),count>=50);
}
console.log('100 queries, max ms',Math.max(...times));

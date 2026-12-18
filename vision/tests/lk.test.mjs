import test from "node:test";
import assert from "node:assert/strict";
import {createEmotionTracker,fuseClipLK} from "../runtime/emotion.js";
test("LK fusion falls back for missing, late and low coverage clips",()=>{
 const base=["neutral","happiness","anger","sadness","fear","disgust"].map((label_id,i)=>({label_id,score:+(i===0)}));
 const clip={t_ms:10,coverage:1,probs:Object.fromEntries(base.map((x,i)=>[x.label_id,+(i===1)]))};
 assert.equal(fuseClipLK(base,clip,10)[1].score,.3);
 for(const x of [null,{...clip,t_ms:1},{...clip,coverage:.59},{...clip,probs:{}}])
   assert.equal(fuseClipLK(base,x,10),base);
});
test("synchronized flow reaches tracker and stale flow is ignored",()=>{
 const face=[{categories:[{categoryName:"mouthSmileLeft",score:0}]}];
 const v=createEmotionTracker({temporal:true,intervalMs:0,baseline:{values:{}}});
 const lk={t_ms:1,mode:"flow",mouth:.04,cheek:.03};
 assert.equal(v.update(face,1,"good",{lk}).temporal.happiness.phase,"onset");
 assert.equal(v.update(face,100,"good",{lk}).temporal.happiness,undefined);
});

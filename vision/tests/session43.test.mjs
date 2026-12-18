import test from "node:test";
import assert from "node:assert/strict";
import {createEmotionTracker} from "../runtime/emotion.js";
import {toVisionFrame} from "../runtime/emit.js";
import {aggregate,createTemporalClassifier} from "../runtime/emotion/classifier.mjs";
const face=v=>[{categories:["mouthSmileLeft","mouthSmileRight","cheekSquintLeft","cheekSquintRight"].map(categoryName=>({categoryName,score:v}))}];
test("only literal true enables temporal",()=>{
 for(const temporal of [undefined,false,{},1,"true",true]){
  const x=createEmotionTracker({temporal}).update(face(.2),0);
  assert.equal("temporal" in x,temporal===true);
 }
});
test("velocity uses previous frame; completed area and overlap stay local",()=>{
 const v=createEmotionTracker({temporal:true,baseline:{values:{}},intervalMs:0});
 v.update(face(.10),100);v.update(face(.11),200);
 const r=v.update(face(.30),300);
 assert.ok(Math.abs(r.temporal.happiness.velocity-1.9)<1e-6);
 const end=v.update(face(0),400);
 assert.equal(end.temporal_events[0].overlap_ms,200);
 assert.ok(Math.abs(end.temporal_events[0].area-.031)<1e-6);
 for(const contractVersion of [1,2]){
  const frame=toVisionFrame({t_ms:400,event:"mouth_motion",quality:"good",confidence:.8,temporal:r.temporal,temporal_events:end.temporal_events},{sessionId:"S3",seq:1},{contractVersion});
  assert.ok(!("temporal" in frame || "temporal_events" in frame));
 }
});
test("aggregate consumes classifier frames across windows",()=>{
 const c=createTemporalClassifier();
 const frames=[0,3000,12000,13000].map(t_ms=>c.analyze({t_ms,blendshapes:face(.2),quality:t_ms===12000?"low":"good"}));
 const a=aggregate(frames);
 assert.deepEqual(a.map(x=>x.n_frames),[2,2,4]);
 assert.equal(a[0].valid_ratio,.5);
 assert.equal(a[2].valid_ratio,.75);
});

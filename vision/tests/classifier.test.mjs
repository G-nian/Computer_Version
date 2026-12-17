import test from "node:test";
import assert from "node:assert/strict";
import {aggregate,createTemporalClassifier} from "../runtime/emotion/classifier.mjs";
test("30 帧中悲伤持续 10 帧",()=>{
 const frames=Array.from({length:30},(_,i)=>({t_ms:i*333,labels:[{label_id:i<10?"sadness":"neutral",score:.8}]}));
 const [,w]=aggregate(frames);
 assert.equal(w.n_frames,30);
 assert.equal(w.per_class.sadness.persistence,1/3);
 assert.equal(aggregate([])[0].confidence,null);
 assert.equal(aggregate([{valid:false,t_ms:0}])[0].valid_ratio,0);
});
test("协同微笑增强并在动作消退后结束",()=>{
 const c=createTemporalClassifier({baseline:{values:{}}});
 const f=(t_ms,v)=>c.analyze({t_ms,blendshapes:[{categories:["mouthSmileLeft","mouthSmileRight","cheekSquintLeft","cheekSquintRight"].map(categoryName=>({categoryName,score:v}))}]});
 assert.equal(f(0,.22).labels[0].label_id,"neutral");
 f(100,.22);
 assert.equal(f(200,.22).labels[0].label_id,"happiness");
 assert.equal(f(300,0).events[0].label_id,"happiness");
});

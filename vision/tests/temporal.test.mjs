import test from "node:test";
import assert from "node:assert/strict";
import { createEmotionTracker } from "../runtime/emotion.js";

const face = (smile, cheek = 0) => [{ categories: ["Left","Right"].flatMap(side => [
  { categoryName: "mouthSmile"+side, score: smile },
  { categoryName: "cheekSquint"+side, score: cheek },
]) }];
const make = opts => createEmotionTracker({temporal:true,intervalMs:0,smooth:0,baseline:{values:{}},...opts});
const top = r => r.labels[0]?.label_id;

test("轻微协同微笑有起始、峰值、消退和唯一结束记录，恢复静息",()=>{
  const v = make();
  assert.equal(v.update(face(.13),0).temporal.happiness.phase,"onset");
  v.update(face(.22,.12),100);
  v.update(face(.26,.12),200);
  const r = v.update(face(.26,.12),300);
  assert.equal(top(r),"happiness");
  assert.equal(r.temporal.happiness.phase,"apex");
  assert.equal(r.temporal.happiness.lag_ms,100);
  assert.equal(v.update(face(.11),400).temporal.happiness.phase,"offset");
  const end = v.update(face(0),500);
  assert.equal(top(end),"neutral");
  assert.equal(end.temporal_events[0].peak_ms,200);
  assert.equal(end.temporal_events[0].duration_ms,500);
  assert.equal(v.update(face(0),600).temporal_events.length,0);
});
test("旧规则可回退，孤立动作、说话标志与静息校准不增强",()=>{
  for (const mode of ["legacy","alone","speaking","calibration"]) {
    const v=make({temporal:mode!=="legacy"});
    if(mode==="calibration") v.setBaseline({values:{mouthSmileLeft:.26,mouthSmileRight:.26}});
    for(let t=0;t<1000;t+=100){
      const r=v.update(face(.26,mode==="alone"?0:.12),t,"good",{speaking:mode==="speaking"});
      assert.equal(top(r),"neutral");
    }
  }
});
test("低质量、间隔过长、丢脸和重置都中断证据",()=>{
  for(const mode of ["low","gap","missing","reset"]){
    const v=make();
    for(let i=0;i<4;i++) v.update(face(.26,.12),i*100);
    if(mode==="low")v.update(face(.26,.12),400,"low");
    if(mode==="missing")v.update(null,400);
    if(mode==="reset")v.reset();
    const r=v.update(face(.26,.12),mode==="gap"?900:500);
    assert.equal(r.temporal.happiness.boost,0);
    assert.equal(top(r),"neutral");
  }
});
test("默认节流下跨帧保留已结束事件，静息基线自动估计",()=>{
  const v=createEmotionTracker({temporal:true});
  for(let t=0;t<1000;t+=50)v.update(face(0),t);
  let r;
  for(let t=1000;t<=1500;t+=50)r=v.update(face(.27,.13),t);
  assert.equal(top(r),"happiness");
  assert.equal(v.update(face(0),1550),null);
  assert.equal(v.update(face(0),1750).temporal_events.length,1);
});
test("单帧尖峰不形成时序事件",()=>{
  const v=make();
  v.update(face(.27,.12),0);
  assert.deepEqual(v.update(face(0),83).temporal_events,[]);
});

test("经典 Worker 与主线程的时序结果逐帧一致",async()=>{
  const {readFileSync}=await import("node:fs");
  const {runInNewContext}=await import("node:vm");
  const ctx={self:{}};
  runInNewContext(readFileSync(new URL("../runtime/worker.classic.js",import.meta.url),"utf8"),ctx);
  const worker=ctx.createEmotionTracker({temporal:true,stateIntervalMs:83});
  const main=createEmotionTracker({temporal:true,stateIntervalMs:83});
  for(let t=0;t<=2000;t+=84){
    const f=t>=500 && t<1400?face(.28,.13):face(0);
    const a=worker.update(f,t), b=main.update(f,t);
    assert.equal(JSON.stringify(a),JSON.stringify(b));
  }
});

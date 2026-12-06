import test from 'node:test';import assert from 'node:assert/strict';
import {summarizeFrames,outputState} from './inference.mjs';
test('causal window summary uses good frames only',()=>{
 const f=v=>({valid:true,quality:'good',blendshapes:Array(52).fill(v),yaw:0,pitch:0,gaze:[0,0]});
 const x=summarizeFrames([f(.2),f(.8)]);assert.equal(x.length,224);assert.ok(Math.abs(x[0]-.5)<1e-6);assert.ok(Math.abs(x[56]-.3)<1e-6);
 assert.equal(summarizeFrames([f(.2),{...f(.8),valid:false}]),null);
});
test('TTL, unavailable and experimental gates prevent stale/fictional classifications',()=>{
 const manifest={model_version:'test',label_order:['neutral','happiness'],trained_label_mask:[true,true],thresholds:[.5,.5],approved_for_runtime:false};
 const base={manifest,logits:[10,10],nowMs:1000,lastFrameMs:900,usable:true};
 assert.equal(outputState(base).status,'uncertain');assert.deepEqual(outputState(base).labels,[]);
 assert.equal(outputState({...base,nowMs:2501}).status,'stale');
 assert.equal(outputState({...base,usable:false}).status,'unavailable');
 const approved={...manifest,approved_for_runtime:true,runtime_label_mask:[true,true]};
 assert.deepEqual(outputState({...base,manifest:approved}).labels.map(x=>x.label_id),['happiness']);
 assert.deepEqual(outputState({...base,manifest:{...approved,synthetic_pipeline_test:true}}).labels,[]);
});

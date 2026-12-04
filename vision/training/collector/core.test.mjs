import test from 'node:test';
import assert from 'node:assert/strict';
import {featureFrame,finishClip,validateAnnotation} from './core.mjs';
test('missing face never becomes neutral-valid feature',()=>{
 const frame=featureFrame({t_ms:0,landmarks:null,blendshapes:null,brightness:null},Array(52).fill('missing'));
 assert.equal(frame.valid,false);assert.equal(frame.quality,'unavailable');assert.equal(frame.blendshapes.length,52);
});
test('capture refuses too few or nonmonotonic frames',()=>{
 assert.throws(()=>finishClip({},[]));assert.throws(()=>finishClip({},[{t_ms:2},{t_ms:1}]));
});
test('annotation masks do not turn uncertainty into a negative label',()=>{
 const row={clip_id:'c',subject_id:'s',session_id:'z',annotator_id:'a',annotation_version:'v2',annotation_role:'independent',
 unit:'clip',speaking:false,context_event:'',t_start_ms:0,t_end_ms:100,apex_ms:null,label_state:'uncertain',labels:[],quality:'good',valence:null,arousal:null};
 assert.doesNotThrow(()=>validateAnnotation(row,['neutral','happiness']));
 assert.throws(()=>validateAnnotation({...row,labels:['neutral']},['neutral','happiness']));
 assert.throws(()=>validateAnnotation({...row,label_state:'labeled',labels:['neutral','happiness']},['neutral','happiness']));
 assert.throws(()=>validateAnnotation({...row,apex_ms:101},['neutral']));
});

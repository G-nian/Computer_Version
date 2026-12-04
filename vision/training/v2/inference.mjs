/** Browser handoff helpers; experimental models never silently become live labels. */
export function summarizeFrames(frames) {
  if(!Array.isArray(frames)||frames.length<2) return null;
  const valid=frames.filter(f=>f.valid&&f.quality==='good');
  if(valid.length<2||valid.length/frames.length<.6)return null;
  const values=valid.map(f=>[...f.blendshapes,f.yaw,f.pitch,...f.gaze]);
  if(values.some(x=>x.length!==56||x.some(v=>!Number.isFinite(v))))throw new Error('Invalid feature dimensions/values');
  const mean=Array(56).fill(0),std=Array(56).fill(0),max=Array(56).fill(-Infinity);
  for(const x of values)for(let i=0;i<56;i++){mean[i]+=x[i]/values.length;max[i]=Math.max(max[i],x[i]);}
  for(const x of values)for(let i=0;i<56;i++)std[i]+=(x[i]-mean[i])**2/values.length;
  return Float32Array.from([...mean,...std.map(Math.sqrt),...max,...values.at(-1).map((v,i)=>v-values[0][i])]);
}

export function outputState({manifest,logits,nowMs,lastFrameMs,usable}) {
  const base={schema_version:2,model_version:manifest.model_version,label_version:manifest.label_version,labels:[]};
  if(!Number.isFinite(nowMs)||!Number.isFinite(lastFrameMs)||nowMs<lastFrameMs)throw new Error('Invalid monotonic clock');
  if(nowMs-lastFrameMs>1500)return {...base,status:'stale'};
  if(!usable)return {...base,status:'unavailable'};
  if(!Array.isArray(logits)&&!ArrayBuffer.isView(logits))throw new Error('Missing logits');
  if(logits.length!==manifest.label_order.length||[...logits].some(x=>!Number.isFinite(x)))throw new Error('Invalid logits');
  if(manifest.approved_for_runtime!==true||manifest.evaluation_only||manifest.synthetic_pipeline_test)return {...base,status:'uncertain',reason:'model_not_approved'};
  const labels=manifest.label_order.flatMap((label_id,i)=>{
    const score=1/(1+Math.exp(-logits[i]));
    return manifest.trained_label_mask[i]&&manifest.runtime_label_mask?.[i]===true&&score>=manifest.thresholds[i]?[{label_id,score}]:[];
  });
  // Neutral cannot coexist with active expressions. Keep the observed expression set.
  const filtered=labels.some(x=>x.label_id!=='neutral')?labels.filter(x=>x.label_id!=='neutral'):labels;
  return {...base,status:filtered.length?'ok':'uncertain',labels:filtered};
}

import { startVision } from '../../runtime/index.js';
import { featureFrame, finishClip, validateAnnotation } from './core.mjs';

const $ = id => document.getElementById(id);
const labelTable = await (await fetch('../labels.v2.json')).json();
const featureSchema = await (await fetch('../features.v2.json')).json();
const ids = labelTable.labels.map(x => x.label_id);
const clips = [], annotations = [];
const modelVersion = '0.10.22-rc.20250304';
const source = { extractor: `mediapipe-tasks-vision@${modelVersion}`, geometry: 'repository-signals-v1',
  model_url: 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task',
  fps_target: 12, delegate: 'CPU', original_frames_saved: false };
let stream = null, stopVision = null, active = null, timer = null, lastFrame = null, dirty = false, cameraEpoch = 0;
$('session').value = `S-${new Date().toISOString().slice(0,10)}-${crypto.randomUUID().slice(0,8)}`;
for (const item of labelTable.labels) {
  const label = document.createElement('label');
  const box = document.createElement('input'); box.type='checkbox'; box.value=item.label_id;
  label.append(box, document.createTextNode(item.name_zh + (item.emission_status === 'research_only' ? ' *' : '')));
  label.title = `${item.definition}\n正例：${item.positive_example}\n反例：${item.negative_example}`;
  $('labels').append(label);
}
function message(text, error=false) { $('message').textContent=text; $('message').className=error?'error':''; }
function download(name, content, type='application/json') {
  const url=URL.createObjectURL(new Blob([content],{type})); const a=document.createElement('a');
  a.href=url; a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function selected() { return clips.find(x => x.clip_id === $('clips').value); }
function refresh() {
  $('captureStats').textContent=`已采集 ${clips.length} 段${active?' · 正在采集':''}`;
  $('exportFeatures').disabled=!clips.length || Boolean(active);
  $('saveAnnotation').disabled=!selected() || Boolean(active);
  $('exportAnnotations').disabled=!annotations.length;
  $('deleteAnnotation').disabled=!selected();
  $('annotationStats').textContent=`已保存 ${annotations.length} 条标注；裁定 ${annotations.filter(x=>x.annotation_role==='adjudicated').length} 条。`;
  showJudgments();
}
function showJudgments() {
  const visible=$('role').value==='adjudicated';$('judgments').hidden=!visible;
  $('judgmentText').textContent=visible?annotations.filter(x=>x.clip_id===$('clips').value&&x.annotation_role==='independent')
    .map(x=>`${x.annotator_id}：${x.label_state} / ${x.labels.join(', ')||'无类别'}\n依据：${x.notes||'未填写'}`).join('\n\n'):'已隐藏';
}
function clearAnnotation() {
  for(const box of $('labels').querySelectorAll('input')) box.checked=false;
  for(const id of ['apex','valence','arousal','notes']) $(id).value='';
  $('labelState').value='uncertain'; $('speaking').checked=false;
  $('quality').value=selected() && selected().valid_ratio < .6 ? 'low' : 'good';
}
function showClip() {
  clearAnnotation(); refresh(); const clip=selected();
  const ctx=$('plot').getContext('2d'); ctx.clearRect(0,0,640,130); if(!clip) return;
  const keys=featureSchema.blendshape_names;
  const li=keys.indexOf('mouthSmileLeft'),ri=keys.indexOf('mouthSmileRight'),ji=keys.indexOf('jawOpen');
  clip.frames.forEach((f,i)=>{if(!f.valid){ctx.fillStyle='#bd554a';ctx.fillRect(i/(clip.frames.length-1)*640,120,4,10);}});
  for(const [color,get] of [['#2c8060',f=>(f.blendshapes[li]+f.blendshapes[ri])/2],['#bd7629',f=>f.blendshapes[ji]]]) {
    ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath(); let pen=false;
    clip.frames.forEach((f,i)=>{if(!f.valid){pen=false;return;} const x=i/(clip.frames.length-1)*640,y=110-get(f)*100;
      if(pen)ctx.lineTo(x,y);else ctx.moveTo(x,y);pen=true;});ctx.stroke();
  }
  $('captureStats').textContent=`${clips.length} 段 · 当前 ${(clip.t_end_ms-clip.t_start_ms)/1000|0} 秒 · 有效帧 ${(clip.valid_ratio*100).toFixed(0)}% · ${clip.measured_fps.toFixed(1)} Hz`;
}
function addOption(clip) {
  const o=document.createElement('option');o.value=clip.clip_id;o.textContent=`${clip.subject_id} / ${clip.clip_id}`;
  if(!clips.length)$('clips').replaceChildren(); $('clips').append(o);
}
function endCapture() {
  if(!active)return; const current=active;active=null;clearTimeout(timer);
  $('stop').disabled=true;$('record').disabled=!stream;
  for(const id of ['subject','session','context','clips','importFeatures'])$(id).disabled=false;
  try {const clip=finishClip(current.meta,current.frames);addOption(clip);clips.push(clip);$('clips').value=clip.clip_id;
    dirty=true;showClip();message('片段已保存在内存。请现场独立标注，并导出特征包。');
  }catch(e){message(e.message,true);refresh();}
}
function closeCamera() {
  cameraEpoch++; endCapture(); stopVision?.();stopVision=null;
  stream?.getTracks().forEach(t=>t.stop());stream=null;$('video').srcObject=null;
  $('camera').disabled=false;$('close').disabled=true;$('record').disabled=true;lastFrame=null;
  $('cameraStatus').textContent='摄像头已关闭，画面与采集已停止';
}
$('camera').onclick=async()=>{
  if(!$('consent').checked){message('请先确认参与者同意本次采集。',true);return;}
  const epoch=++cameraEpoch;$('camera').disabled=true;$('close').disabled=false;
  try {
    $('cameraStatus').textContent='正在申请摄像头并加载模型…';
    const media=await navigator.mediaDevices.getUserMedia({video:{width:640,height:480},audio:false});
    if(epoch!==cameraEpoch){media.getTracks().forEach(t=>t.stop());return;}
    stream=media;$('video').srcObject=media;await $('video').play();
    const stop=await startVision($('video'),()=>{}, {useWorker:false,delegate:'CPU',emotion:false,calibrateMs:0,
      statsIntervalMs:1000,moduleUrl:`https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${modelVersion}/vision_bundle.mjs`,
      wasmRoot:`https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${modelVersion}/wasm`,
      modelUrl:source.model_url, onFrame(frame) {
        if(epoch!==cameraEpoch)return;
        if(frame.error){$('cameraStatus').textContent=`推理失败：${frame.error.message}`;return;}
        lastFrame=featureFrame(frame,featureSchema.blendshape_names);
        $('cameraStatus').textContent=`${lastFrame.valid?'画质可用':'暂不可用：'+lastFrame.reasons.join(' / ')}${active?' · 采集中':''}`;
        if(active)active.frames.push(lastFrame);
      }});
    if(epoch!==cameraEpoch){stop();return;}stopVision=stop;$('record').disabled=false;message('模型已加载，先检查画质再开始片段。');
  }catch(e){if(epoch===cameraEpoch){closeCamera();message(`无法开启采集：${e.message}。检查权限和网络后可重试。`,true);}}
};
$('close').onclick=closeCamera;
$('record').onclick=()=>{
  try {
    for(const id of ['subject','session'])if(!/^[A-Za-z0-9_-]{1,64}$/.test($(id).value.trim()))throw new Error('人物/会话编号仅使用英文字母、数字、短横线或下划线');
    if(!$('consent').checked)throw new Error('请先确认采集同意');
    if(!lastFrame)throw new Error('尚无模型帧，请稍候');
    active={meta:{clip_id:`clip-${crypto.randomUUID()}`,subject_id:$('subject').value.trim(),session_id:$('session').value.trim(),
      context_event:$('context').value.trim(),feature_version:featureSchema.feature_version,consent_confirmed:true,source},frames:[]};
    for(const id of ['subject','session','context','clips','importFeatures'])$(id).disabled=true;
    $('record').disabled=true;$('stop').disabled=false;timer=setTimeout(endCapture,30000);refresh();message('正在采集；完成动作后点击“结束片段”。');
  }catch(e){message(e.message,true);}
};
$('stop').onclick=endCapture;$('clips').onchange=showClip;
$('role').onchange=showJudgments;
$('nextAnnotator').onclick=()=>{clearAnnotation();$('annotator').value='';$('role').value='independent';message('上一位的选择已隐藏。请另一位标注者填写自己的编号。');};
$('saveAnnotation').onclick=()=>{
  try {
    const clip=selected();if(!clip)throw new Error('请先选择片段');
    const num=id=>$(id).value.trim()===''?null:Number($(id).value);
    const offset=num('apex');
    const row=validateAnnotation({unit:'clip',clip_id:clip.clip_id,subject_id:clip.subject_id,session_id:clip.session_id,
      t_start_ms:clip.t_start_ms,t_end_ms:clip.t_end_ms,apex_ms:offset===null?null:clip.t_start_ms+offset,
      annotator_id:$('annotator').value.trim(),annotation_version:'clip-annotation-v2',annotation_role:$('role').value,
      speaking:$('speaking').checked,context_event:clip.context_event,quality:$('quality').value,label_state:$('labelState').value,
      labels:[...$('labels').querySelectorAll('input:checked')].map(x=>x.value),valence:num('valence'),arousal:num('arousal'),
      va_source:num('valence')===null?null:$('vaSource').value,dominant_distribution:null,notes:$('notes').value.trim()},ids);
    const index=annotations.findIndex(x=>x.clip_id===row.clip_id&&x.annotator_id===row.annotator_id&&x.annotation_role===row.annotation_role);
    if(index>=0)throw new Error('此标注者已保存该片段。需要修改时先删除当前记录，再重新保存。');
    if(row.annotation_role==='adjudicated'&&annotations.some(x=>x.clip_id===row.clip_id&&x.annotation_role==='adjudicated'))throw new Error('此片段已有裁定记录，请先由原裁定者删除旧记录。');
    annotations.push(row);dirty=true;refresh();message('标注已保存。另一位标注者请点击“隐藏选择 / 下一位”。');
  }catch(e){message(e.message,true);}
};
$('deleteAnnotation').onclick=()=>{
  const i=annotations.findIndex(x=>x.clip_id===$('clips').value&&x.annotator_id===$('annotator').value.trim()&&x.annotation_role===$('role').value);
  if(i<0){message('没有匹配的标注记录。',true);return;}annotations.splice(i,1);dirty=true;refresh();message('已删除指定记录。');
};
$('exportFeatures').onclick=()=>{
  download(`features-${Date.now()}.json`,JSON.stringify({schema_version:2,feature_version:featureSchema.feature_version,
    blendshape_names:featureSchema.blendshape_names,synthetic:false,clips}));
  message('特征包已下载；标注需要单独导出。');
};
$('exportAnnotations').onclick=()=>{download(`annotations-${Date.now()}.jsonl`,annotations.map(x=>JSON.stringify(x)).join('\n')+'\n','application/x-ndjson');message('标注已下载；特征包需要单独导出。');};
$('importAnnotations').onchange=async event=>{
  try {
    const loaded=[];const keys=new Set(annotations.map(x=>`${x.clip_id}|${x.annotator_id}|${x.annotation_role}`));
    const adjudicated=new Set(annotations.filter(x=>x.annotation_role==='adjudicated').map(x=>x.clip_id));
    for(const file of event.target.files){
      if(file.size>10*1024*1024)throw new Error('标注文件超过 10 MB');
      for(const line of (await file.text()).split(/\r?\n/).filter(x=>x.trim())){
        const row=validateAnnotation(JSON.parse(line),ids);const clip=clips.find(x=>x.clip_id===row.clip_id);
        if(!clip)throw new Error('请先导入对应特征包，再导入标注');
        if(row.subject_id!==clip.subject_id||row.session_id!==clip.session_id||row.t_start_ms<clip.t_start_ms||row.t_end_ms>clip.t_end_ms)throw new Error('标注与片段身份或时间范围不匹配');
        const key=`${row.clip_id}|${row.annotator_id}|${row.annotation_role}`;
        if(keys.has(key))throw new Error('存在重复标注，请不要重复导入同一文件');keys.add(key);
        if(row.annotation_role==='adjudicated'){if(adjudicated.has(row.clip_id))throw new Error('同一片段有多个裁定');adjudicated.add(row.clip_id);}
        loaded.push(row);
      }
    }
    annotations.push(...loaded);dirty=true;refresh();message(`已导入 ${loaded.length} 条标注。独立标注模式隐藏他人选择；裁定模式可展开参考。`);
  }catch(e){message(`标注导入失败：${e.message}`,true);}finally{event.target.value='';}
};
$('importFeatures').onchange=async event=>{
  try {
    const file=event.target.files[0];if(!file)return;if(file.size>50*1024*1024)throw new Error('文件超过 50 MB，请分批导入');
    const value=JSON.parse(await file.text());
    if(value.feature_version!==featureSchema.feature_version||JSON.stringify(value.blendshape_names)!==JSON.stringify(featureSchema.blendshape_names)||!Array.isArray(value.clips))throw new Error('特征版本或维度顺序不匹配');
    const seen=new Set(clips.map(x=>x.clip_id)); const loaded=[];
    for(const clip of value.clips){
      if(seen.has(clip.clip_id))throw new Error('片段 ID 重复');seen.add(clip.clip_id);
      if(!clip.clip_id || !clip.subject_id || !clip.session_id || !Array.isArray(clip.frames))throw new Error('缺少片段元数据');
      for(const f of clip.frames)if(!Array.isArray(f.blendshapes)||f.blendshapes.length!==52||f.blendshapes.some(x=>!Number.isFinite(x)||x<0||x>1)||typeof f.valid!=='boolean')throw new Error('特征帧格式无效');
      loaded.push(finishClip({...clip,synthetic:clip.synthetic===true||value.synthetic===true},clip.frames));
    }
    for(const clip of loaded){addOption(clip);clips.push(clip);}if(loaded.length)$('clips').value=loaded[0].clip_id;
    dirty=true;showClip();message(`已导入 ${loaded.length} 段；未导入其他人的标签。${value.synthetic?'注意：这是合成流程测试数据，不能计入真实采集。':''}`);
  }catch(e){message(`导入失败：${e.message}`,true);}finally{event.target.value='';}
};
window.addEventListener('beforeunload',e=>{if(dirty||active){e.preventDefault();e.returnValue='';}});
window.addEventListener('pagehide',closeCamera);
document.addEventListener('visibilitychange',()=>{if(document.hidden&&active){endCapture();message('页面隐藏，已结束当前片段以避免采样间隔失真。');}});

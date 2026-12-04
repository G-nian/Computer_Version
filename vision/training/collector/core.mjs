import { assessQuality, blendshapeMap, headPose, eyeGaze } from '../../runtime/signals.js';

export function featureFrame(frame, names) {
  if (!Number.isFinite(frame.t_ms)) throw new Error('缺少帧时间');
  const map = blendshapeMap(frame.blendshapes);
  const quality = assessQuality(frame);
  const pose = headPose(frame.landmarks);
  const gaze = eyeGaze(frame.landmarks);
  const complete = names.every(name => Number.isFinite(map[name]) && map[name] >= 0 && map[name] <= 1);
  const valid = quality.quality === 'good' && complete && pose && gaze &&
    [pose.yaw, pose.pitch, gaze.gazeX, gaze.gazeY].every(Number.isFinite);
  return { t_ms: frame.t_ms, blendshapes: complete ? names.map(name => map[name]) : names.map(() => 0),
    yaw: pose?.yaw ?? 0, pitch: pose?.pitch ?? 0, gaze: [gaze?.gazeX ?? 0, gaze?.gazeY ?? 0],
    quality: quality.quality === 'good' && !complete ? 'low' : quality.quality,
    valid: Boolean(valid), reasons: [...quality.reasons, ...(!complete ? ['incomplete_blendshapes'] : [])] };
}

export function validateAnnotation(row, ids) {
  for (const key of ['clip_id','subject_id','session_id','annotator_id','annotation_version']) {
    if (typeof row[key] !== 'string' || !row[key].trim()) throw new Error(`请填写 ${key}`);
  }
  if (!(Number.isFinite(row.t_start_ms) && Number.isFinite(row.t_end_ms) && row.t_start_ms >= 0 && row.t_end_ms > row.t_start_ms)) throw new Error('片段起止时间不合法');
  if (row.apex_ms !== null && (!Number.isFinite(row.apex_ms) || row.apex_ms < row.t_start_ms || row.apex_ms > row.t_end_ms)) throw new Error('峰值须在片段内，或留空');
  if (!['independent','adjudicated'].includes(row.annotation_role)) throw new Error('标注角色无效');
  if (row.unit!=='clip'||typeof row.speaking!=='boolean'||typeof row.context_event!=='string') throw new Error('缺少片段单位、说话状态或上下文');
  if (!['good','low','unavailable'].includes(row.quality)) throw new Error('画质值无效');
  if (!['labeled','uncertain','unavailable'].includes(row.label_state)) throw new Error('标注状态无效');
  if (!Array.isArray(row.labels) || new Set(row.labels).size !== row.labels.length || row.labels.some(x => !ids.includes(x))) throw new Error('标签无效');
  if ((row.label_state === 'labeled') !== (row.labels.length > 0)) throw new Error('已标注须选择类别；不确定/不可用不能选类别');
  if (row.labels.includes('neutral') && row.labels.length > 1) throw new Error('中性不能与其他类别共选');
  if (row.quality !== 'good' && row.label_state === 'labeled') throw new Error('低质量片段请标为不确定或不可用');
  if ((row.valence === null) !== (row.arousal === null)) throw new Error('效价和唤醒度请同时填写或同时留空');
  for (const key of ['valence','arousal']) if (row[key] !== null && (!Number.isFinite(row[key]) || row[key] < -1 || row[key] > 1)) throw new Error('VA 范围为 -1 到 1');
  if (row.valence !== null && !['observer','self_report'].includes(row.va_source)) throw new Error('请选择 VA 来源');
  return row;
}

export function finishClip(meta, frames) {
  if (frames.length < 2) throw new Error('片段至少需要两帧，请重新采集');
  if (frames.some((f,i) => i && f.t_ms <= frames[i-1].t_ms)) throw new Error('帧时间必须递增');
  return { ...meta, t_start_ms: frames[0].t_ms, t_end_ms: frames.at(-1).t_ms, frames,
    valid_ratio: frames.filter(f => f.valid).length / frames.length,
    measured_fps: (frames.length - 1) * 1000 / (frames.at(-1).t_ms - frames[0].t_ms) };
}

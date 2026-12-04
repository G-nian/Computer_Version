// Reuse the actual repository rules instead of maintaining a second implementation.
import { scoreEmotions, EMOTION_LABEL_IDS } from '../../runtime/emotion.js';
let input='';for await (const chunk of process.stdin) input+=chunk;
const {names,clips}=JSON.parse(input);
const result=clips.map(clip=>{
  const sums=Object.fromEntries(EMOTION_LABEL_IDS.map(id=>[id,0]));
  for(const frame of clip.frames){
    const categories=names.map((categoryName,i)=>({categoryName,score:frame[i]}));
    for(const {label_id,score} of scoreEmotions([{categories}]))sums[label_id]+=score;
  }
  const scores=EMOTION_LABEL_IDS.map(id=>sums[id]/clip.frames.length);
  const best=scores.indexOf(Math.max(...scores));
  return scores.map((_,i)=>Number(i===best)).concat([0,0,0,0]);
});
process.stdout.write(JSON.stringify(result));

import {createEmotionTracker} from "../runtime/emotion.js";
import fs from "node:fs";
const {names,clips}=JSON.parse(fs.readFileSync(0,"utf8"));
const results={};
for(const [id,frames] of Object.entries(clips)){
  results[id]=[0,1,2,3].map(branch=>{
    const tracker=createEmotionTracker({temporal:true,intervalMs:0,stateIntervalMs:0,smooth:0});
    let peak=0, count=0, lag=null, last=null;
    for(const [t,s,raw,comp] of frames){
      const x=branch===1?raw:comp;
      if(!s || (branch && !x)){tracker.reset();last=null;continue;}
      const lk=branch?{mode:branch===3?"fusion":"flow",mouth:x[0],cheek:x[1],t_ms:t}:null;
      const face=[{categories:names.map((categoryName,i)=>({categoryName,score:s[i]}))}];
      const e=tracker.update(face,t,"good",{lk})?.temporal?.happiness;
      if(e?.boost>0 && e.start_ms!==last){count++;last=e.start_ms;}
      if(e?.boost>peak){peak=e.boost;lag=e.lag_ms;}
    }
    return {peak,count,lag};
  });
}
console.log(JSON.stringify(results));

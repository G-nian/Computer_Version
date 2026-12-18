import {aggregate,createTemporalClassifier} from "../runtime/emotion/classifier.mjs";
import {scoreEmotions} from "../runtime/emotion.js";
import fs from "node:fs";
const {names,clips}=JSON.parse(fs.readFileSync(0,"utf8"));
const results={},windows={};
for(const [id,frames] of Object.entries(clips)){
 const model=createTemporalClassifier();
 const states=[];
 const votes=[{},{}];
 let last=-Infinity;
 for(const [t,s] of frames){
   const blendshapes=s?[{categories:names.map((categoryName,i)=>({categoryName,score:s[i]}))}]:[];
   const r=model.analyze({blendshapes,t_ms:t,quality:s?"good":"unavailable"});
   states.push(r);
   if(!s || t-last<250) continue;
   last=t;
   [scoreEmotions(blendshapes),r.labels].forEach((ls,i)=>{
     const v=ls[0];
     if(v && v.score>=.4) votes[i][v.label_id]=(votes[i][v.label_id]??0)+1;
   });
 }
 windows[id]=aggregate(states);
 results[id]=votes.map(v=>{
   const a=Object.entries(v).sort((a,b)=>b[1]-a[1]);
   return a.length && a[0][1]!==a[1]?.[1]?a[0][0]:"unknown";
 });
}
if(process.argv.includes("--windows")) {
  fs.mkdirSync("evidence",{recursive:true});
  fs.writeFileSync("evidence/temporal_windows.json",JSON.stringify(windows));
}
console.log(JSON.stringify(results));

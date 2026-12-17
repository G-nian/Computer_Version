import {fuseClipLK} from "../runtime/emotion.js";
import fs from "node:fs";
const [labels,base,flow,coverage]=JSON.parse(fs.readFileSync(0,"utf8"));
console.log(JSON.stringify(base.map((row,i)=>fuseClipLK(
  labels.map((label_id,k)=>({label_id,score:row[k]})),
  {t_ms:i,coverage:coverage[i],probs:Object.fromEntries(labels.map((k,j)=>[k,flow[i][j]]))},i
).map(x=>x.score))));

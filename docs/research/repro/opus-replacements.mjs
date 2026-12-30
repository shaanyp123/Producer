import { readFileSync } from "node:fs";
import { OpusDecoder } from "opus-decoder";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const pk=JSON.parse(readFileSync("packets.json")).map(a=>a.map(s=>Buffer.from(s,"base64")));
for (const [N,rate,ch] of [[1,48000,2],[3,48000,2],[8,48000,2],[3,16000,1]]) {
  const decs=[]; for(let i=0;i<N;i++){ const d=new OpusDecoder({sampleRate:rate,channels:ch, forceStereo:false}); await d.ready; decs.push(d);} 
  const good=Array(N).fill(0), bad=Array(N).fill(0), rms=Array(N).fill(0); let t0=performance.now(), errs={};
  for(let k=0;k<1500;k++) for(let i=0;i<N;i++){ try{ const r=decs[i].decodeFrame(pk[i%4][k]); const c=r.channelData[0]; if(r.samplesDecoded!==rate/50) throw new Error("samples "+r.samplesDecoded+" errs "+JSON.stringify(r.errors)); let a=0; for(let j=0;j<c.length;j++) a+=c[j]*c[j]; rms[i]+=Math.sqrt(a/c.length)*32768; good[i]++; }catch(e){bad[i]++; errs[e.message.slice(0,60)]=1;} }
  console.log(`opus-decoder N=${N} ${rate}/${ch} good=${good} bad=${bad} rms=${rms.map((r,i)=>Math.round(r/Math.max(1,good[i])))} ms/frame=${((performance.now()-t0)/(1500*N)).toFixed(3)}`, errs);
  decs.forEach(d=>d.free());
}
try {
  const { Decoder } = require("@evan/opus");
  for (const [N,rate,ch] of [[3,48000,2],[8,48000,2],[3,16000,1]]) { const decs=[]; for(let i=0;i<N;i++) decs.push(new Decoder({sample_rate:rate,channels:ch}));
   const good=Array(N).fill(0), bad=Array(N).fill(0), rms=Array(N).fill(0); let t0=performance.now();
   for(let k=0;k<1500;k++) for(let i=0;i<N;i++){ try{ const pcm=decs[i].decode(pk[i%4][k]); const s=new Int16Array(pcm.buffer.slice(pcm.byteOffset,pcm.byteOffset+pcm.length)); if(s.length!==rate/50*ch) throw new Error("len"); let a=0; for(let j=0;j<s.length;j++) a+=s[j]*s[j]; rms[i]+=Math.sqrt(a/s.length); good[i]++; }catch(e){bad[i]++;} }
   console.log(`@evan/opus N=${N} ${rate}/${ch} good=${good} bad=${bad} rms=${rms.map((r,i)=>Math.round(r/Math.max(1,good[i])))} ms/frame=${((performance.now()-t0)/(1500*N)).toFixed(3)}`); }
} catch(e){ console.log("@evan/opus failed:", e.message); }

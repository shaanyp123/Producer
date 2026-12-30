const OpusScript = require("opusscript"); const fs=require("fs");
// speech-like: amplitude-modulated harmonics + noise, 3 voices, 20 ms stereo frames, 48k
const out=[];
for(let v=0;v<4;v++){ const e=new OpusScript(48000,2,OpusScript.Application.VOIP); e.setBitrate(64000); const pk=[]; let ph=0;
 for(let k=0;k<1500;k++){ const b=Buffer.alloc(3840); for(let i=0;i<960;i++){ const t=(k*960+i)/48000; const env=0.5+0.5*Math.sin(2*Math.PI*3*t+v); const f0=110+40*v+20*Math.sin(2*Math.PI*0.7*t); ph+=2*Math.PI*f0/48000; let s=0; for(let h=1;h<8;h++) s+=Math.sin(h*ph)/h; const val=Math.max(-32767,Math.min(32767,Math.round(env*7000*s+600*(Math.random()-0.5)))); b.writeInt16LE(val,i*4); b.writeInt16LE(val,i*4+2);} pk.push(e.encode(b,960).toString("base64")); }
 out.push(pk); e.delete(); }
fs.writeFileSync("packets.json",JSON.stringify(out));

const OpusScript = require("opusscript"); const pk=JSON.parse(require("fs").readFileSync("packets.json")).map(a=>a.map(s=>Buffer.from(s,"base64")));
const N=+process.argv[2];
{ const c=new OpusScript(48000,2,OpusScript.Application.AUDIO); const sil=Buffer.alloc(3840); for(let i=0;i<50;i++){ c.decode(c.encode(sil,960)); } c.delete(); }
const decs=[]; const bad=Array(N).fill(0), good=Array(N).fill(0), errs={}; let first=null, total=0;
for(let turn=0;turn<30;turn++){ const i=turn%N; if(!decs[i]) decs[i]=new OpusScript(48000,2,OpusScript.Application.AUDIO);
  for(let k=turn*50;k<turn*50+50;k++){ total++; try{ const pcm=decs[i].decode(pk[i][k]); if(pcm.length!==3840) throw new Error("pcm length "+pcm.length); good[i]++; }catch(e){ bad[i]++; if(first===null) first={turn,i,total,msg:e.message}; errs[e.message.slice(0,40)]=(errs[e.message.slice(0,40)]||0)+1; } } }
console.log(`decoders=${N} good=${good} bad=${bad} first=`,first, errs);

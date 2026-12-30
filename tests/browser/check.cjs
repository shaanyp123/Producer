// A real browser against the real Producer server: an honest custom widget must show, a hostile one must
// reach nothing, our own pages must work, and another website must be refused. Run by tests/test_browser.py.
const http = require("http"), { spawn } = require("child_process"), { chromium } = require("playwright");
const hits = [];
const leakServer = http.createServer((q, r) => { hits.push(q.url.split("?")[0]); r.setHeader("Access-Control-Allow-Origin", "*"); r.end("x"); }).listen(0, async () => {
  const leak = `http://127.0.0.1:${leakServer.address().port}`;
  const server = spawn(process.env.PRODUCER_PYTHON || "python", [require("path").join(__dirname, "serve.py"), leak], { stdio: ["ignore", "pipe", "pipe"] });
  let log = ""; server.stdout.on("data", d => log += d); server.stderr.on("data", d => log += d);
  await new Promise(r => setTimeout(r, 2500));
  const b = await chromium.launch(); const out = {};
  try {
    const overlay = await b.newPage({ viewport: { width: 1920, height: 1080 } });
    const errors = []; overlay.on("console", m => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });
    await overlay.goto("http://127.0.0.1:4747/overlay"); await overlay.waitForTimeout(2500);
    out.overlayFrames = await overlay.evaluate(() => document.querySelectorAll("iframe").length);
    out.frameSizes = await overlay.evaluate(() => [...document.querySelectorAll("iframe")].map(f => [f.title, Math.round(f.getBoundingClientRect().width), Math.round(f.getBoundingClientRect().height)]));
    const honest = overlay.frames().find(f => f !== overlay.mainFrame());
    out.frameUrls = overlay.frames().filter(f => f !== overlay.mainFrame()).map(f => f.url());
    out.honestText = await overlay.frames().filter(f => f !== overlay.mainFrame())[0].evaluate(() => document.body.innerText.replace(/\s+/g, " ")).catch(e => "ERR " + e.message);
    out.obsstudioInFrame = await overlay.frames().filter(f => f !== overlay.mainFrame())[0].evaluate(() => typeof window.obsstudio).catch(e => "ERR");
    out.overlayConsoleErrors = errors;
    
    const panel = await b.newPage({ viewport: { width: 1400, height: 1000 } });
    await panel.goto("http://127.0.0.1:4747/panel"); await panel.waitForTimeout(1500);
    // the panel's own request path: a real same-origin POST from the page
    out.panelPost = await panel.evaluate(async () => (await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type: "widget.create", kind: "counter", title: "FromPanel" }) })).status);
    out.panelHasState = await panel.evaluate(() => document.body.innerText.includes("FromPanel"));
    await overlay.waitForTimeout(800);
    out.overlayGotUpdate = await overlay.evaluate(() => document.body.innerText.includes("FromPanel") || document.documentElement.innerHTML.includes("FromPanel"));
    out.pwnedCreated = await panel.evaluate(() => document.body.innerText.includes("PWNED"));
    // another website trying the same things
    const evil = await b.newPage(); await evil.goto(leak + "/evilpage");
    out.evil = await evil.evaluate(async () => {
      const r = {};
      try { r.jsonPost = (await fetch("http://127.0.0.1:4747/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).status; } catch (e) { r.jsonPost = "blocked by browser"; }
      try { await fetch("http://127.0.0.1:4747/api/action", { method: "POST", mode: "no-cors", headers: { "Content-Type": "text/plain" }, body: JSON.stringify({ type: "widget.create", kind: "counter", title: "EVILFORM" }) }); r.plainPost = "sent"; } catch (e) { r.plainPost = "blocked"; }
      r.ws = await new Promise(res => { const w = new WebSocket("ws://127.0.0.1:4747/ws/panel"); w.onmessage = () => res("GOT DATA"); w.onclose = () => res("refused"); setTimeout(() => res("timeout"), 2000); });
      return r;
    });
    await panel.waitForTimeout(500);
    out.evilFormCreated = await panel.evaluate(() => document.body.innerText.includes("EVILFORM"));
  } catch (e) { out.error = e.message; }
  out.requestsThatReachedOutside = hits.filter(h => h !== "/evilpage");
  console.log(JSON.stringify(out)); if (out.error) console.error(log.slice(-800));
  await b.close(); server.kill(); leakServer.close(); process.exit(0);
});

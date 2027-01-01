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
    const panelErrors = []; panel.on("pageerror", (e) => panelErrors.push(e.message)); out.panelErrors = panelErrors;
    await panel.goto("http://127.0.0.1:4747/panel"); await panel.waitForTimeout(1500);
    // the panel's own request path: a real same-origin POST from the page
    out.panelPost = await panel.evaluate(async () => (await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type: "widget.create", kind: "counter", title: "FromPanel" }) })).status);
    out.panelHasState = await panel.evaluate(() => document.body.innerText.includes("FromPanel"));
    await overlay.waitForTimeout(800);
    out.overlayGotUpdate = await overlay.evaluate(() => document.body.innerText.includes("FromPanel") || document.documentElement.innerHTML.includes("FromPanel"));
    out.pwnedCreated = await panel.evaluate(() => document.body.innerText.includes("PWNED"));
    // dragging a widget on the panel's layout map moves it on the overlay
    await panel.evaluate(() => fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type: "widget.create", kind: "note", title: "Refresh", text: "x" }) }));
    await panel.waitForTimeout(1200);
    const where = () => overlay.evaluate(() => { const w = [...document.querySelectorAll("[data-id], .widget")].find(e => e.textContent.includes("FromPanel")); const q = w.getBoundingClientRect(); return [Math.round(q.left), Math.round(q.top)]; });
    const box = panel.locator(".stage-box", { hasText: "FromPanel" });
    await box.scrollIntoViewIfNeeded();
    const r = await box.boundingBox();
    const scale = 1920 / await panel.evaluate(() => document.querySelector("#stage").clientWidth);
    const start = await where();
    await panel.mouse.move(r.x + 5, r.y + 5); await panel.mouse.down(); await panel.mouse.move(r.x + 105, r.y + 65, { steps: 5 }); await panel.mouse.up();
    await panel.waitForTimeout(1000);
    const dropped = await where();
    out.dragMovedBy = [dropped[0] - start[0], dropped[1] - start[1]];
    out.dragExpected = [Math.round(100 * scale), Math.round(60 * scale)];
    // knobs and themes: turning a knob in the panel changes the drawing; a theme recolours built-in and designed widgets alike
    const act = (body) => panel.evaluate((b) => fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then(r => r.status), body);
    const knobFrame = () => overlay.frames().find(f => f !== overlay.mainFrame() && f.url() === "about:srcdoc" && f.evaluate(() => !!document.getElementById("flame")).catch(() => false));
    let kf = null; for (const f of overlay.frames()) { if (f !== overlay.mainFrame() && await f.evaluate(() => !!document.getElementById("flame")).catch(() => false)) kf = f; }
    const look = () => kf.evaluate(() => { const f = document.getElementById("flame"), c = document.getElementById("cap"); return { width: f.getBoundingClientRect().width, bar: getComputedStyle(f).backgroundColor, caption: c.textContent, title: getComputedStyle(c).display, titleColour: getComputedStyle(c).color }; });
    out.knobBefore = await look();
    const slider = panel.locator('input[type="range"][aria-label="Flame size"]');
    await slider.evaluate((input) => { input.value = "200"; input.dispatchEvent(new Event("change", { bubbles: true })); });
    await act({ type: "custom.knob", id: "knobby", knob: "caption", value: "<img src=x onerror=alert(1)>" });
    await act({ type: "custom.knob", id: "knobby", knob: "show title", value: false });
    await overlay.waitForTimeout(700);
    out.knobAfter = await look();
    out.builtInBefore = await overlay.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--green").trim());
    out.themeStatus = await act({ type: "theme.set", preset: "ice" });
    await overlay.waitForTimeout(700);
    out.themeAfter = await look();
    out.builtInAfter = await overlay.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--green").trim());
    out.badTheme = await act({ type: "theme.set", accent: "red;background:url(http://127.0.0.1:9/x)" });
    await act({ type: "theme.set", preset: "producer" });
    out.imgInFrame = await kf.evaluate(() => document.querySelectorAll("img").length);
    // the self-test asks this overlay whether the ticker loads; the overlay must answer yes or no (here: whatever this machine's network gives)
    out.selftest = await panel.evaluate(() => fetch("/api/selftest", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ claude: false }) }).then(r => r.json()));
    out.selftestRows = await panel.evaluate(() => [...document.querySelectorAll("#selftest-rows .check-row")].map(r => [r.querySelector(".what").textContent, r.className.split(" ")[1]]));
    out.probeFramesLeft = await overlay.evaluate(() => [...document.querySelectorAll("body > iframe")].length);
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
    // The control panel as it could end up on stream: full screen, as a window in a corner, as a narrow OBS dock,
    // scrolled down, and half off the edge. Each is shrunk to the small copy Producer checks, two different ways.
    const stage = await b.newPage({ viewport: { width: 1920, height: 1080 } });
    const shots = {};
    async function shrink(name, html) {
      await stage.setContent('<body style="margin:0;background:#1b2a3a;overflow:hidden">' + html + "</body>");
      await stage.waitForTimeout(700);
      const full = (await stage.screenshot({ type: "png" })).toString("base64");
      for (const smooth of [true, false]) {
        shots[name + (smooth ? " (smooth)" : " (rough)")] = await stage.evaluate(async ([data, smooth]) => {
          const image = new Image(); image.src = "data:image/png;base64," + data; await image.decode();
          const canvas = document.createElement("canvas"); canvas.width = 320; canvas.height = 180;
          const pen = canvas.getContext("2d"); pen.imageSmoothingEnabled = smooth; pen.imageSmoothingQuality = "low";
          pen.drawImage(image, 0, 0, 320, 180);
          return canvas.toDataURL("image/png").split(",")[1];
        }, [full, smooth]);
      }
    }
    const frame = (style) => '<iframe src="http://127.0.0.1:4747/panel" style="border:0;position:absolute;' + style + '"></iframe>';
    await stage.goto("http://127.0.0.1:4747/panel"); // same origin, so the panel may be framed for this test only if allowed
    out.markerShots = shots;
    const panelShot = await b.newPage({ viewport: { width: 1920, height: 1080 } });
    await panelShot.goto("http://127.0.0.1:4747/panel"); await panelShot.waitForTimeout(800);
    const asImage = async (w, h, scroll) => { await panelShot.setViewportSize({ width: w, height: h }); await panelShot.evaluate((y) => scrollTo(0, y), scroll); await panelShot.waitForTimeout(300); return (await panelShot.screenshot({ type: "png" })).toString("base64"); };
    const img = (data, style) => '<img src="data:image/png;base64,' + data + '" style="position:absolute;' + style + '">';
    await shrink("panel full screen", img(await asImage(1920, 1080, 0), "left:0;top:0"));
    await shrink("panel as a window in the corner", img(await asImage(900, 700, 0), "right:40px;bottom:30px"));
    await shrink("panel as a narrow dock", img(await asImage(420, 900, 0), "left:0;top:90px"));
    await shrink("panel scrolled down", img(await asImage(900, 700, 900), "left:300px;top:200px"));
    await shrink("panel half off the right edge", img(await asImage(900, 700, 0), "left:1500px;top:100px"));
    await shrink("panel shrunk to two thirds", img(await asImage(1200, 800, 0), "left:100px;top:100px;width:800px"));
    // Things that are not the panel: the overlay with its widgets, and a busy colourful page.
    const overlayShot = (await overlay.screenshot({ type: "png" })).toString("base64");
    await shrink("NOT overlay with widgets", img(overlayShot, "left:0;top:0"));
    let bars = ""; for (let i = 0; i < 60; i++) bars += '<div style="position:absolute;left:' + (i * 32) + 'px;top:' + (i % 9) * 120 + 'px;width:' + (20 + (i * 37) % 90) + 'px;height:60px;background:' + ["#39ff6a", "#ff3b4e", "#f2fff5", "#2b6", "#d22", "#eee", "#fc0", "#08f"][i % 8] + '"></div>';
    await shrink("NOT a busy page of green, red and white bars", bars);
  } catch (e) { out.error = e.message; }
  out.requestsThatReachedOutside = hits.filter(h => h !== "/evilpage");
  console.log(JSON.stringify(out)); if (out.error) console.error(log.slice(-800));
  await b.close(); server.kill(); leakServer.close(); process.exit(0);
});

// Looks at the overlay the way a viewer would, and measures it.
//
// Every kind of widget is put on a 1920x1080 page, in every theme, over a dark, a bright and a busy
// background (a stream can be any of those). For each piece of text it measures:
//   - contrast: the text's colour against the pixels actually behind it (WCAG's formula);
//   - size: big enough to read on a 1080p stream;
//   - clipping: whether any of it is cut off.
// And for each widget: whether it is fully inside the picture, and whether two widgets overlap.
// Prints a JSON list of findings. Nothing here changes Producer; it only looks.
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const PY = process.argv[2], ROOT = process.argv[3], PORT = Number(process.argv[4] || 4767);
const WITH_TICKER = process.argv.includes("--ticker");
const BACKGROUNDS = {
  dark: "#101418",
  bright: "#ffffff",
  busy: "repeating-linear-gradient(45deg,#ffe23d 0 40px,#ff3df2 40px 80px,#3df2ff 80px 120px,#ffffff 120px 160px,#1a1a1a 160px 200px)",
};
const THEMES = ["producer", "crimson", "ice", "gold", "violet"];
const MIN_TEXT_PX = 18;          // smallest text allowed on stream
const lum = ([r, g, b]) => { const c = [r, g, b].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);

// Runs inside each page or frame: every run of visible text, with its colour, size and place.
const COLLECT = () => {
  const out = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent.trim();
    const el = node.parentElement;
    if (!text || !el || ["SCRIPT", "STYLE", "NOSCRIPT"].includes(el.tagName)) continue;
    const style = getComputedStyle(el);
    if (style.visibility === "hidden" || style.display === "none" || Number(style.opacity) === 0) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const m = style.color.match(/[\d.]+/g).map(Number);
    let clipped = false;
    for (let p = el; p && p !== document.body; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if ((ps.overflow !== "visible" || ps.textOverflow === "ellipsis") && (p.scrollWidth > p.clientWidth + 1)) { clipped = true; break; }
    }
    const widget = el.closest(".widget");
    out.push({ text: text.slice(0, 40), colour: m.slice(0, 3), alpha: m.length > 3 ? m[3] : 1, px: parseFloat(style.fontSize), bold: Number(style.fontWeight) >= 600,
               rect: [r.left, r.top, r.width, r.height], clipped, widget: widget ? (widget.querySelector(".widget-title") || {}).textContent || widget.className : "" });
  }
  return out;
};

(async () => {
  const server = spawn(PY, [ROOT + "/tests/browser/visual_serve.py", String(PORT), ...(WITH_TICKER ? ["--ticker"] : []), ...(process.argv.includes("--bad") ? ["--bad"] : [])], { stdio: ["ignore", "pipe", "ignore"] });
  await new Promise((resolve) => { server.stdout.on("data", (d) => String(d).includes("ready") && setTimeout(resolve, 1500)); setTimeout(resolve, 8000); });
  const findings = [], summary = { texts: 0, widgets: 0, combos: 0, worst: null, tickerSeen: false };
  const browser = await chromium.launch();
  try {
    const overlay = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    const panel = await browser.newPage();
    const pixels = await browser.newPage();   // a blank page used only to read the screenshots' pixels
    await overlay.goto(`http://127.0.0.1:${PORT}/overlay`);
    await panel.goto(`http://127.0.0.1:${PORT}/panel`);
    const act = (body) => panel.evaluate((b) => fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }).then(r => r.status), body);
    await overlay.waitForTimeout(WITH_TICKER ? 9000 : 1500);

    for (const theme of THEMES) {
      await act({ type: "theme.set", preset: theme });
      await overlay.waitForTimeout(500);
      for (const [name, background] of Object.entries(BACKGROUNDS)) {
        summary.combos++;
        await overlay.evaluate((bg) => { document.documentElement.style.background = bg; }, background);
        // 1. Where every widget is.
        const boxes = await overlay.evaluate(() => [...document.querySelectorAll(".widget")].map((w) => {
          const inner = w.querySelector("iframe") || w; const r = inner.getBoundingClientRect();
          return { name: (w.querySelector(".widget-title") || {}).textContent || w.className.replace("widget ", ""), rect: [r.left, r.top, r.width, r.height] };
        }));
        summary.widgets = boxes.length;
        for (const b of boxes) {
          const [x, y, w, h] = b.rect;
          if (x < -1 || y < -1 || x + w > 1921 || y + h > 1081) findings.push({ kind: "off the picture", widget: b.name, theme, background: name, detail: `at ${Math.round(x)},${Math.round(y)} size ${Math.round(w)}x${Math.round(h)}` });
        }
        for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
          const [ax, ay, aw, ah] = boxes[i].rect, [bx, by, bw, bh] = boxes[j].rect;
          const ox = Math.min(ax + aw, bx + bw) - Math.max(ax, bx), oy = Math.min(ay + ah, by + bh) - Math.max(ay, by);
          if (ox > 4 && oy > 4 && name === "dark") findings.push({ kind: "widgets overlap", widget: boxes[i].name + " / " + boxes[j].name, theme, background: name, detail: `${Math.round(ox)}x${Math.round(oy)} px` });
        }
        // 2. Every piece of text, in the page and inside each frame. Anything that scrolls is held still first,
        //    so the words are where they were measured when the picture is taken.
        for (const frame of overlay.frames()) {
          await frame.addStyleTag({ content: "*, *::before, *::after { animation-play-state: paused !important; transition: none !important; }" }).catch(() => null);
        }
        await overlay.waitForTimeout(120);
        const texts = [];
        for (const frame of overlay.frames()) {
          let dx = 0, dy = 0, inside = "";
          if (frame !== overlay.mainFrame()) {
            const handle = await frame.frameElement().catch(() => null);
            const box = handle && await handle.boundingBox();
            if (!box) continue;
            dx = box.x; dy = box.y;
            inside = frame.url().includes("tradingview") ? "Market ticker" : "";
            if (inside) summary.tickerSeen = true;
          }
          const found = await frame.evaluate(COLLECT).catch(() => []);
          for (const t of found) { t.rect[0] += dx; t.rect[1] += dy; if (inside) t.widget = inside; if (frame !== overlay.mainFrame() && !t.widget) t.widget = "a designed widget"; texts.push(t); }
        }
        // 3. The same picture with the text made invisible: what is left is what sits behind each word.
        const hide = "* { color: transparent !important; -webkit-text-fill-color: transparent !important; text-shadow: none !important; }";
        const tags = [];
        for (const frame of overlay.frames()) tags.push(await frame.addStyleTag({ content: hide }).catch(() => null));
        await overlay.waitForTimeout(150);
        const shot = (await overlay.screenshot({ type: "png" })).toString("base64");
        for (const tag of tags) if (tag) await tag.evaluate((node) => node.remove()).catch(() => {});
        const behind = await pixels.evaluate(async ({ shot, rects }) => {
          const image = new Image(); image.src = "data:image/png;base64," + shot; await image.decode();
          const canvas = document.createElement("canvas"); canvas.width = image.width; canvas.height = image.height;
          const ctx = canvas.getContext("2d", { willReadFrequently: true }); ctx.drawImage(image, 0, 0);
          const lumOf = (r, g, b) => { const c = [r, g, b].map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
          window.medianOf = ([x, y, w, h]) => {
            const data = ctx.getImageData(Math.max(0, Math.floor(x)), Math.max(0, Math.floor(y)), Math.max(1, Math.floor(w)), Math.max(1, Math.floor(h))).data, values = [];
            for (let i = 0; i < data.length; i += 4 * 5) values.push(lumOf(data[i], data[i + 1], data[i + 2]));
            values.sort((a, b) => a - b);
            return values[Math.floor(values.length / 2)];
          };
          return rects.map(([x, y, w, h]) => {
            x = Math.max(0, Math.floor(x)); y = Math.max(0, Math.floor(y)); w = Math.max(1, Math.min(image.width - x, Math.ceil(w))); h = Math.max(1, Math.min(image.height - y, Math.ceil(h)));
            if (x >= image.width || y >= image.height) return null;
            const data = ctx.getImageData(x, y, w, h).data, values = [];
            for (let i = 0; i < data.length; i += 4 * 3) values.push([data[i], data[i + 1], data[i + 2]]);
            return values;
          });
        }, { shot, rects: texts.map((t) => t.rect) });
        // A ticker's words are TradingView's and they scroll, so they aren't measured one by one. What is ours is
        // the panel behind them: most of the strip is panel, so its middle brightness must stay dark whatever is behind.
        for (const b of boxes.filter((box) => box.name.includes("ticker"))) {
          const [x, y, w, h] = b.rect;
          const median = await pixels.evaluate((rect) => window.medianOf(rect), [x + 4, y + 4, w - 8, h - 8]);
          summary.tickerPanel = Math.max(summary.tickerPanel || 0, Math.round(median * 1000) / 1000);
          if (median > 0.012) findings.push({ kind: "panel too see-through", widget: "Market ticker", theme, background: name, detail: `the strip's brightness follows what is behind it (${median.toFixed(2)})` });
        }
        texts.forEach((t, index) => {
          if (t.widget === "Market ticker") return;
          summary.texts++;
          const where = { widget: t.widget, theme, background: name, text: t.text };
          // A ticker's words run off its ends on purpose, so "cut off" is not checked there.
          if (t.clipped && t.widget !== "Market ticker") findings.push({ kind: "text cut off", ...where, detail: "" });
          if (t.widget === "Market ticker" && (t.rect[0] < 40 || t.rect[0] + t.rect[2] > 1880)) return;   // part-way off the strip's end
          if (t.px < MIN_TEXT_PX && t.widget !== "Market ticker") findings.push({ kind: "text too small", ...where, detail: `${t.px}px (at least ${MIN_TEXT_PX})` });
          const values = behind[index];
          if (!values || t.alpha < 0.05) return;
          const lums = values.map(lum).sort((a, b) => a - b);
          const low = lums[Math.floor(lums.length * 0.05)], high = lums[Math.floor(lums.length * 0.95)];
          const own = lum(t.colour);
          const worst = Math.min(ratio(own, low), ratio(own, high));
          const needed = (t.px >= 24 || (t.px >= 18.66 && t.bold)) ? 3 : 4.5;
          if (!summary.worst || worst < summary.worst.contrast) summary.worst = { contrast: Math.round(worst * 100) / 100, ...where };
          if (worst < needed) findings.push({ kind: "hard to read", ...where, detail: `contrast ${worst.toFixed(2)} to 1, needs ${needed}` });
        });
      }
    }
    await act({ type: "theme.set", preset: "producer" });
    const keep = process.argv.find((a) => a.startsWith("--shot="));
    if (keep) { await overlay.waitForTimeout(400); await overlay.screenshot({ path: keep.slice(7) }); }
  } catch (error) {
    findings.push({ kind: "the check itself failed", detail: String(error && error.message || error).slice(0, 300) });
  } finally {
    await browser.close();
    server.kill();
  }
  // The same problem in every theme and background is one problem: group them.
  const grouped = {};
  for (const f of findings) {
    const key = [f.kind, f.widget, f.text || ""].join(" | ");
    (grouped[key] = grouped[key] || { kind: f.kind, widget: f.widget, text: f.text, where: [], detail: f.detail }).where.push(f.theme + "/" + f.background);
  }
  console.log(JSON.stringify({ summary, problems: Object.values(grouped).map((g) => ({ ...g, where: g.where.length > 6 ? g.where.length + " combinations" : g.where.join(", ") })) }, null, 1));
  process.exit(0);
})();

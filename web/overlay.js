// Producer overlay: draws whatever the local server says is on screen.
// It only listens. It never sends commands and never receives anything private.
(function () {
  "use strict";

  const shown = new Map(); // widget id -> element

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const renderers = {};
  renderers.counter = {
      build(node) {
        node.append(el("div", "widget-title"), el("div", "counter-items"));
      },
      update(node, widget) {
        node.querySelector(".widget-title").textContent = widget.title;
        const row = node.querySelector(".counter-items");
        while (row.children.length > widget.items.length) row.lastChild.remove();
        widget.items.forEach((item, i) => {
          let cell = row.children[i];
          if (!cell) {
            cell = el("div", "counter-item");
            cell.append(el("div", "counter-value", String(item.value)), el("div", "counter-label"));
            row.append(cell);
          }
          const value = cell.querySelector(".counter-value");
          const old = Number(value.textContent);
          if (old !== item.value) {
            value.textContent = String(item.value);
            value.classList.remove("up", "down");
            void value.offsetWidth; // restart the animation
            value.classList.add(item.value > old ? "up" : "down");
          }
          const label = cell.querySelector(".counter-label");
          label.textContent = item.label;
          label.hidden = !item.label;
        });
      },
  };

  function clock(seconds) {
    const total = Math.max(0, Math.round(seconds));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const sec = String(total % 60).padStart(2, "0");
    return h ? h + ":" + String(m).padStart(2, "0") + ":" + sec : m + ":" + sec;
  }

  function number(value) {
    // 4 stays "4", 2.1 becomes "2.10", like a price.
    const whole = Number.isInteger(Number(value));
    return Number(value).toLocaleString("en-US", {
      minimumFractionDigits: whole ? 0 : 2,
      maximumFractionDigits: 2,
    });
  }

  function money(value) {
    const text = "$" + Math.abs(value).toLocaleString("en-US", { maximumFractionDigits: 0 });
    return (value < 0 ? "−" : "+") + text;
  }

  function titled(node, bodyClass) {
    node.append(el("div", "widget-title"), el("div", bodyClass));
  }

  renderers.timer = {
    build(node) {
      titled(node, "timer-value");
    },
    update(node, widget) {
      node.querySelector(".widget-title").textContent = widget.title;
      node._timer = widget;
      tickTimer(node);
    },
  };

  function tickTimer(node) {
    const w = node._timer;
    let elapsed = w.banked + (w.running ? Date.now() / 1000 - w.started_at : 0);
    elapsed = Math.max(0, elapsed);
    const left = w.mode === "down" ? w.duration - elapsed : elapsed;
    node.querySelector(".timer-value").textContent = clock(left);
    node.classList.toggle("done", w.mode === "down" && left <= 0);
    node.classList.toggle("paused", !w.running);
  }

  setInterval(() => {
    for (const node of shown.values()) if (node._timer) tickTimer(node);
  }, 250);

  renderers.poll = {
    build(node) {
      titled(node, "poll-options");
    },
    update(node, widget) {
      node.querySelector(".widget-title").textContent = widget.title;
      node.classList.toggle("closed", !widget.open);
      const total = widget.options.reduce((sum, o) => sum + o.votes, 0);
      const top = Math.max(...widget.options.map((o) => o.votes));
      const rows = node.querySelector(".poll-options");
      while (rows.children.length > widget.options.length) rows.lastChild.remove();
      widget.options.forEach((option, i) => {
        let row = rows.children[i];
        if (!row) {
          row = el("div", "poll-row");
          const bar = el("div", "bar");
          bar.append(el("div", "bar-fill"));
          row.append(el("span", "poll-label"), el("span", "poll-pct"), bar);
          rows.append(row);
        }
        const pct = total ? Math.round((option.votes / total) * 100) : 0;
        row.querySelector(".poll-label").textContent = option.label;
        row.querySelector(".poll-pct").textContent = pct + "% · " + option.votes;
        row.querySelector(".bar-fill").style.width = pct + "%";
        row.classList.toggle("leading", total > 0 && option.votes === top);
      });
    },
  };

  renderers.goal = {
    build(node) {
      const bar = el("div", "bar big");
      bar.append(el("div", "bar-fill"));
      node.append(el("div", "widget-title"), el("div", "goal-numbers"), bar);
    },
    update(node, widget) {
      node.querySelector(".widget-title").textContent = widget.title;
      const unit = widget.unit || "";
      const show = (v) => (unit === "$" ? "$" + number(v) : number(v));
      node.querySelector(".goal-numbers").textContent =
        show(widget.current) + " / " + show(widget.target) + (unit && unit !== "$" ? " " + unit : "");
      const pct = Math.max(0, Math.min(100, (widget.current / widget.target) * 100));
      node.querySelector(".bar-fill").style.width = pct + "%";
      node.classList.toggle("reached", widget.current >= widget.target);
    },
  };

  renderers.note = {
    build(node) {
      titled(node, "note-text");
    },
    update(node, widget) {
      node.querySelector(".widget-title").textContent = widget.title;
      node.querySelector(".note-text").textContent = widget.text;
    },
  };

  renderers.trades = {
    build(node) {
      const head = el("div", "trades-head");
      head.append(el("div", "widget-title"), el("div", "trades-record"));
      node.append(head, el("div", "trades-rows"));
    },
    update(node, widget) {
      node.querySelector(".widget-title").textContent = widget.title;
      const record = node.querySelector(".trades-record");
      record.replaceChildren(
        el("span", "win", widget.wins + "W"),
        el("span", "", " – "),
        el("span", "loss", widget.losses + "L")
      );
      const latest = widget.trades.slice(-5).reverse();
      node.querySelector(".trades-rows").replaceChildren(
        ...latest.map((trade) => {
          const row = el("div", "trade-row");
          const open = trade.pct === null;
          const prices = "$" + number(trade.entry) + (open ? "" : " → $" + number(trade.exit));
          let result = "OPEN";
          if (!open) {
            result = (trade.pct > 0 ? "+" : trade.pct < 0 ? "−" : "") + Math.abs(trade.pct).toFixed(1) + "%";
            if (widget.show_dollars) result += "  " + money(trade.pnl);
          }
          const cls = open ? "open" : trade.pct > 0 ? "win" : trade.pct < 0 ? "loss" : "flat";
          row.append(
            el("span", "trade-name", trade.label),
            el("span", "trade-prices", prices),
            el("span", "trade-result " + cls, result)
          );
          return row;
        })
      );
    },
  };

  // ---- Discord call widgets: filled in live from the "voices" message --------

  let voices = []; // [{ name, talking, seconds }]

  function talkClock(seconds) {
    const total = Math.floor(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = String(total % 60).padStart(2, "0");
    return h ? h + ":" + String(m).padStart(2, "0") + ":" + s : m + ":" + s;
  }

  function voiceRows(node, className, fill) {
    const rows = node.querySelector(".voice-rows");
    while (rows.children.length > voices.length) rows.lastChild.remove();
    voices.forEach((person, i) => {
      let row = rows.children[i];
      if (!row) {
        row = el("div", className);
        rows.append(row);
      }
      fill(row, person);
    });
    node.classList.toggle("voice-empty", voices.length === 0);
  }

  renderers.talking = {
    build(node) {
      titled(node, "voice-rows");
    },
    update(node, widget) {
      if (widget) node.querySelector(".widget-title").textContent = widget.title;
      voiceRows(node, "voice-person", (row, person) => {
        if (!row.firstChild) row.append(el("span", "voice-dot"), el("span", "voice-name"));
        row.querySelector(".voice-name").textContent = person.name;
        row.classList.toggle("talking", person.talking);
      });
    },
  };

  // The market ticker: TradingView's widget, in a page of its own at a different local
  // address. The frame may run scripts and keep its own identity, and nothing else:
  // no pop-ups, no forms, no moving this page somewhere else.
  // The ticker's page says one thing back: whether TradingView's widget loaded. That yes or
  // no is passed to Producer for the self-test. Only our own ticker frames are listened to.
  const tickerFrames = new Map(); // iframe window -> the self-test's number (0 for the widget on stream)
  addEventListener("message", (event) => {
    if (!tickerFrames.has(event.source) || !event.data || event.data.type !== "ticker") return;
    if (socket && socket.readyState === 1) {
      const chrome = Number((navigator.userAgent.match(/Chrome\/(\d+)/) || [])[1]) || 0; // how old OBS's browser is
      socket.send(JSON.stringify({
        type: "ticker", loaded: event.data.loaded === true, probe: tickerFrames.get(event.source),
        why: String(event.data.why || "").slice(0, 60), blocked: Array.isArray(event.data.blocked) ? event.data.blocked.slice(0, 5).map(String) : [],
        errors: Number(event.data.errors) || 0, chrome,
      }));
    }
  });

  function tickerAddress(symbols) {
    return "http://127.0.0.1:" + (Number(location.port || 80) + 1) + "/ticker?s=" + encodeURIComponent(symbols.join(","));
  }

  function tickerFrame() {
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.setAttribute("scrolling", "no");
    return frame;
  }

  // The self-test asks: "can the ticker load here?" It is tried off-screen, so nothing shows on stream.
  let lastProbe = 0;
  function probeTicker(number) {
    if (!number || number === lastProbe) return;
    lastProbe = number;
    const frame = tickerFrame();
    frame.style.cssText = "position:absolute;left:-5000px;top:-5000px;width:600px;height:80px;border:0";
    frame.src = tickerAddress(["SPY"]);
    document.body.append(frame);
    tickerFrames.set(frame.contentWindow, number);
    setTimeout(() => {
      tickerFrames.delete(frame.contentWindow);
      frame.remove();
    }, 20000);
  }

  renderers.ticker = {
    build(node) {
      const frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
      frame.setAttribute("referrerpolicy", "no-referrer");
      frame.setAttribute("scrolling", "no");
      frame.title = "Market ticker";
      node.append(frame);
    },
    update(node, widget) {
      const top = String(widget.slot || "").startsWith("top");
      node.classList.toggle("at-top", top);
      node.classList.toggle("at-bottom", !top);
      node._edge = top ? "top" : "bottom";
      const wanted = tickerAddress(widget.symbols || []);
      const frame = node.querySelector("iframe");
      tickerFrames.set(frame.contentWindow, 0);
      if (frame.dataset.showing !== wanted) {
        frame.dataset.showing = wanted;
        frame.src = wanted;
      }
    },
  };

  // A cover: a solid block over part of the picture (the minimap, the draft), so viewers can't see it.
  renderers.cover = {
    build(node) {
      node.append(el("span", "cover-label"));
    },
    update(node, widget) {
      const [left, top, width, height] = widget.box || [0, 0, 100, 100];
      Object.assign(node.style, { left: left + "px", top: top + "px", width: width + "px", height: height + "px" });
      const label = node.querySelector(".cover-label");
      label.textContent = widget.label || "";
      label.style.fontSize = Math.max(18, Math.min(72, Math.round(Math.min(width / Math.max(6, (widget.label || "").length) * 0.95, height / 2.5)))) + "px";
    },
  };

  renderers.talktime = {
    build(node) {
      titled(node, "voice-rows");
    },
    update(node, widget) {
      if (widget) node.querySelector(".widget-title").textContent = widget.title;
      const most = Math.max(1, ...voices.map((p) => p.seconds));
      voiceRows(node, "talk-row", (row, person) => {
        if (!row.firstChild) {
          const bar = el("div", "bar");
          bar.append(el("div", "bar-fill"));
          row.append(el("span", "voice-name"), bar, el("span", "talk-clock"));
        }
        row.querySelector(".voice-name").textContent = person.name;
        row.querySelector(".bar-fill").style.width = (person.seconds / most) * 100 + "%";
        row.querySelector(".talk-clock").textContent = talkClock(person.seconds);
        row.classList.toggle("talking", person.talking);
      });
    },
  };

  function renderVoices(people) {
    voices = Array.isArray(people) ? people : [];
    for (const node of shown.values()) {
      if (node._kind === "talking" || node._kind === "talktime") renderers[node._kind].update(node, null);
    }
  }

  // ---- Custom widgets: designs made on request, shown in a locked frame ----
  //
  // The frame itself and its restrictions are in frame.js.

  const frames = new Map(); // iframe window -> { frame, data }
  let theme = {}; // the six colours everything is drawn in

  // A theme change reaches every widget at once: this page's own, and each locked frame.
  function applyTheme(next) {
    if (!next || JSON.stringify(next) === JSON.stringify(theme)) return;
    theme = next;
    for (const name of ["--black", "--green-deep", "--green-edge", "--green", "--red", "--white"]) {
      if (/^#[0-9a-fA-F]{6}$/.test(theme[name])) document.documentElement.style.setProperty(name, theme[name]);
    }
    for (const [target, entry] of frames) if (entry.ready) target.postMessage({ type: "theme", theme }, "*");
  }

  addEventListener("message", (event) => {
    const entry = frames.get(event.source);
    if (!entry || !event.data) return; // only our own frames, and only two kinds of message
    if (event.data.type === "ready") {
      entry.ready = true;
      event.source.postMessage({ type: "theme", theme }, "*");
      event.source.postMessage({ type: "data", data: entry.data, knobs: entry.knobs }, "*");
    } else if (event.data.type === "size") {
      const width = Math.max(40, Math.min(760, Number(event.data.width) || 0));
      const height = Math.max(30, Math.min(560, Number(event.data.height) || 0));
      entry.frame.style.width = width + "px";
      entry.frame.style.height = height + "px";
      const p = event.data.panel;
      entry.panel = Array.isArray(p) && p.length === 4 && p.every((n) => Number.isFinite(n)) ? p : null;
      queueRects();
    }
  });

  renderers.custom = {
    build(node) {
      node.classList.add("widget-bare");
    },
    update(node, widget) {
      let frame = node.querySelector("iframe");
      if (!frame || node._html !== widget.html) {
        if (frame) {
          frames.delete(frame.contentWindow);
          frame.remove();
        }
        frame = window.ProducerFrame.create(widget.title, widget.html); // see frame.js
        node._html = widget.html;
        node.append(frame);
        frames.set(frame.contentWindow, { frame, data: widget.data, ready: false });
      }
      const entry = frames.get(frame.contentWindow);
      entry.data = widget.data;
      entry.knobs = widget.knob_values || {};
      if (entry.ready) frame.contentWindow.postMessage({ type: "data", data: widget.data, knobs: entry.knobs }, "*");
    },
    remove(node) {
      const frame = node.querySelector("iframe");
      if (frame) frames.delete(frame.contentWindow);
    },
  };

  function render(widgets) {
    const seen = new Set();
    for (const widget of widgets) {
      const renderer = renderers[widget.kind];
      if (!renderer) continue;
      seen.add(widget.id);
      let node = shown.get(widget.id);
      if (!node) {
        node = el("div", "widget widget-" + widget.kind);
        renderer.build(node);
        node._remove = renderer.remove;
        node._kind = widget.kind;
        shown.set(widget.id, node);
      }
      // A ticker strip belongs to a whole edge of the picture, not to a corner, so it sits on the page itself.
      const slot = widget.kind === "ticker" || widget.kind === "cover" ? document.getElementById("stage") : document.querySelector('.slot[data-slot="' + widget.slot + '"]');
      if (slot && node.parentNode !== slot) slot.append(node);
      node.style.translate = (widget.dx || 0) + "px " + (widget.dy || 0) + "px"; // fine placement
      node.style.scale = String(widget.scale || 1); // overall size; grows away from the widget's corner
      node.style.transformOrigin =
        (widget.slot.endsWith("right") ? "right" : widget.slot.endsWith("center") ? "center" : "left") + " " +
        (widget.slot.startsWith("bottom") ? "bottom" : "top");
      renderer.update(node, widget);
    }
    // Make room along whichever edge a ticker strip is showing on.
    const edges = [...shown.entries()].filter(([id, node]) => seen.has(id) && node._kind === "ticker").map(([, node]) => node._edge);
    document.body.classList.toggle("ticker-bottom", edges.includes("bottom"));
    document.body.classList.toggle("ticker-top", edges.includes("top"));
    for (const [id, node] of shown) {
      if (seen.has(id)) continue;
      shown.delete(id);
      if (node._remove) node._remove(node);
      node.classList.add("leaving");
      setTimeout(() => node.remove(), 320);
    }
  }

  let build = null; // which version of this page's files is loaded
  let socket = null;
  let lastRects = "";
  let rectTimer = null;

  // Tells Producer where each widget's visible panel really is on the picture,
  // so "flush to the corner" can be exact. Only numbers are sent, and Producer
  // reads them as measurements: nothing sent from this page can be a request.
  function sendRects() {
    rectTimer = null;
    const scale = 1920 / Math.max(1, innerWidth);
    const rects = {};
    for (const [id, node] of shown) {
      let r = node.getBoundingClientRect();
      // The fixed point the widget grows from when resized (its slot's corner).
      const slot = node.parentNode && node.parentNode.dataset ? node.parentNode.dataset.slot || "" : "";
      const ox = slot.endsWith("right") ? r.right : slot.endsWith("center") ? r.left + r.width / 2 : r.left;
      const oy = slot.startsWith("bottom") ? r.bottom : r.top;
      const frame = node.querySelector("iframe");
      const entry = frame && frames.get(frame.contentWindow);
      if (entry && entry.panel) {
        const f = frame.getBoundingClientRect();
        const s = f.width / Math.max(1, frame.offsetWidth); // the widget's own size setting
        r = { left: f.left + entry.panel[0] * s, top: f.top + entry.panel[1] * s, width: entry.panel[2] * s, height: entry.panel[3] * s };
      }
      rects[id] = [r.left, r.top, r.width, r.height, ox, oy].map((n) => Math.round(n * scale));
    }
    const text = JSON.stringify(rects);
    if (text === lastRects || !socket || socket.readyState !== 1) return;
    lastRects = text;
    socket.send(JSON.stringify({ type: "rects", rects }));
  }

  function queueRects() {
    if (!rectTimer) rectTimer = setTimeout(sendRects, 450); // after entry animations settle
  }
  setInterval(queueRects, 3000);

  function connect() {
    const ws = new WebSocket("ws://" + location.host + "/ws/overlay");
    socket = ws;
    lastRects = "";
    ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "state") {
        // After an update the page files change: reload once to pick them up.
        if (build && message.build && message.build !== build) return location.reload();
        build = message.build || build;
        applyTheme(message.theme);
        render(message.widgets);
        probeTicker(message.ticker_probe);
        lastRects = ""; // Producer may have dropped its copy: always send a fresh measurement
        queueRects();
      }
      else if (message.type === "voices") renderVoices(message.people);
    };
    // If Producer restarts, keep what is on screen and quietly reconnect.
    ws.onclose = () => setTimeout(connect, 2000);
  }

  connect();
})();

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

  // ---- Custom widgets: designs made on request, shown in a locked frame ----
  //
  // The frame has no network, no sound, no storage and no way to reach this
  // page, the control panel or the PC. It receives its own data and nothing
  // else, and the only thing it can tell this page is how big it wants to be.

  const FRAME_POLICY =
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; " +
    "img-src data:; font-src data:; media-src 'none'; connect-src 'none'; " +
    "frame-src 'none'; form-action 'none'; base-uri 'none'";

  const FRAME_STYLE = `
    :root { --black:#050a06; --green-deep:#0b2413; --green-edge:#1f6b36; --green:#39ff6a; --red:#ff3b4e; --white:#f2fff5; }
    * { box-sizing: border-box; }
    html, body { margin:0; background:transparent; overflow:hidden; color:var(--white);
      font-family:"Segoe UI","Arial Black",Arial,sans-serif; font-weight:900; }
    #root { display:inline-block; padding:0 10px 14px 0; }
    .box { background:linear-gradient(160deg,var(--green-deep),var(--black) 70%); border:3px solid var(--green-edge);
      border-left:8px solid var(--green); border-radius:10px; padding:12px 22px 14px; box-shadow:0 6px 12px rgba(0,0,0,.5); }
    .title { font-size:22px; letter-spacing:.12em; text-transform:uppercase; color:var(--green); white-space:nowrap; }`;

  // Runs before the design's own code: removes every way to make sound.
  const FRAME_SILENCE = `
    for (const name of ["AudioContext","webkitAudioContext","OfflineAudioContext","Audio","speechSynthesis","SpeechSynthesisUtterance"]) {
      try { Object.defineProperty(window, name, { value: undefined, writable: false, configurable: false }); } catch (e) {}
    }`;

  // Runs after the design's code: passes data in, reports the size out.
  const FRAME_BRIDGE = `
    addEventListener("message", (event) => {
      if (event.source !== parent || !event.data || event.data.type !== "data") return;
      try { if (typeof render === "function") render(event.data.data); } catch (e) {}
      report();
    });
    const root = document.getElementById("root");
    function report() {
      const box = root.getBoundingClientRect();
      parent.postMessage({ type: "size", width: Math.ceil(box.width), height: Math.ceil(box.height) }, "*");
    }
    new ResizeObserver(report).observe(root);
    parent.postMessage({ type: "ready" }, "*");`;

  function frameDocument(html) {
    // A design can't close our script tags early and break out of its slot.
    const safe = String(html).replace(/<\/(html|body|head)>/gi, "");
    return (
      '<!DOCTYPE html><html><head><meta charset="utf-8">' +
      '<meta http-equiv="Content-Security-Policy" content="' + FRAME_POLICY + '">' +
      "<style>" + FRAME_STYLE + "</style><script>" + FRAME_SILENCE + "<\/script></head><body>" +
      '<div id="root">' + safe + "</div><script>" + FRAME_BRIDGE + "<\/script></body></html>"
    );
  }

  const frames = new Map(); // iframe window -> { frame, data }

  addEventListener("message", (event) => {
    const entry = frames.get(event.source);
    if (!entry || !event.data) return; // only our own frames, and only two kinds of message
    if (event.data.type === "ready") {
      entry.ready = true;
      event.source.postMessage({ type: "data", data: entry.data }, "*");
    } else if (event.data.type === "size") {
      const width = Math.max(40, Math.min(760, Number(event.data.width) || 0));
      const height = Math.max(30, Math.min(560, Number(event.data.height) || 0));
      entry.frame.style.width = width + "px";
      entry.frame.style.height = height + "px";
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
        frame = document.createElement("iframe");
        frame.setAttribute("sandbox", "allow-scripts"); // scripts only: no same-origin, forms, popups or downloads
        frame.setAttribute("allow", "autoplay 'none'; microphone 'none'; camera 'none'");
        frame.setAttribute("referrerpolicy", "no-referrer");
        frame.title = widget.title;
        frame.srcdoc = frameDocument(widget.html);
        node._html = widget.html;
        node.append(frame);
        frames.set(frame.contentWindow, { frame, data: widget.data, ready: false });
      }
      const entry = frames.get(frame.contentWindow);
      entry.data = widget.data;
      if (entry.ready) frame.contentWindow.postMessage({ type: "data", data: widget.data }, "*");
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
        shown.set(widget.id, node);
      }
      const slot = document.querySelector('.slot[data-slot="' + widget.slot + '"]');
      if (slot && node.parentNode !== slot) slot.append(node);
      renderer.update(node, widget);
    }
    for (const [id, node] of shown) {
      if (seen.has(id)) continue;
      shown.delete(id);
      if (node._remove) node._remove(node);
      node.classList.add("leaving");
      setTimeout(() => node.remove(), 320);
    }
  }

  function connect() {
    const ws = new WebSocket("ws://" + location.host + "/ws/overlay");
    ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "state") render(message.widgets);
    };
    // If Producer restarts, keep what is on screen and quietly reconnect.
    ws.onclose = () => setTimeout(connect, 2000);
  }

  connect();
})();

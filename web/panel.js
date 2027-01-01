// Producer control panel.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const cards = new Map(); // widget id -> card element
  let slots = [];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function slotName(slot) {
    return slot.replace("-", " ");
  }

  function showError(text) {
    $("error").textContent = text;
    $("error").hidden = !text;
  }

  function send(action) {
    return post("/api/action", action);
  }

  function button(label, className, title, onClick) {
    const node = el("button", "btn " + className, label);
    node.type = "button";
    node.title = title;
    node.setAttribute("aria-label", title);
    node.addEventListener("click", onClick);
    return node;
  }

  function fillSlots(select, current) {
    if (select.options.length !== slots.length) {
      select.replaceChildren(...slots.map((slot) => new Option(slotName(slot), slot)));
    }
    if (current && document.activeElement !== select) select.value = current;
  }

  function buildCard(widget) {
    const card = el("div", "card");
    const head = el("div", "card-head");
    const position = el("select");
    position.title = "Position on screen";
    position.setAttribute("aria-label", "Position on screen");
    position.addEventListener("change", () =>
      send({ type: "widget.update", id: widget.id, slot: position.value })
    );
    const toggle = button("Hide", "toggle", "Hide or show on stream", () =>
      send({ type: "widget.update", id: widget.id, visible: card.classList.contains("is-hidden") })
    );
    const remove = button("Remove", "danger", "Remove this widget", () =>
      send({ type: "widget.remove", id: widget.id })
    );
    const edit = button("Edit", "edit-toggle", "Edit this widget by hand", () => toggleEditor(card));
    head.append(el("span", "card-title"), position, edit, toggle, remove);
    card.append(head, el("div", "items"));
    return card;
  }

  // ---- Editing a widget by hand ---------------------------------------------
  // The form is filled from the widget when it opens and left alone while you
  // type, so live updates never overwrite what you are entering.

  function field(label, value, options = {}) {
    const wrap = el("label", "edit-field", label);
    const input = el(options.long ? "textarea" : "input");
    if (!options.long) input.type = options.number ? "number" : "text";
    if (options.number) input.step = "any";
    if (options.max) input.maxLength = options.max;
    input.value = value === null || value === undefined ? "" : String(value);
    wrap.append(input);
    return { wrap, input };
  }

  function rowsEditor(title, rows, valueKey, min, max) {
    // A list of name + number rows that can grow and shrink (counter parts, poll options).
    const box = el("div", "edit-rows");
    box.append(el("div", "hint", title));
    const list = el("div");
    function addRow(row) {
      const line = el("div", "item-row");
      const name = el("input");
      name.maxLength = 40;
      name.placeholder = "name";
      name.value = row.label || "";
      const value = el("input");
      value.type = "number";
      value.value = String(row[valueKey] || 0);
      value.className = "small";
      line.append(name, value, button("✕", "danger", "Remove this row", () => {
        if (list.children.length > min) line.remove();
      }));
      list.append(line);
    }
    rows.forEach(addRow);
    box.append(list, button("+ Add", "", "Add a row", () => {
      if (list.children.length < max) addRow({ label: "", [valueKey]: 0 });
    }));
    box.read = () => [...list.children].map((line) => {
      const [name, value] = line.querySelectorAll("input");
      return { label: name.value, [valueKey]: Number(value.value || 0) };
    });
    return box;
  }

  const editors = {
    counter(form, w, out) {
      const rows = rowsEditor("Parts (leave the name empty for a single number)", w.items, "value", 1, 6);
      const watch = field("Counts automatically when you say… (empty = off)", w.watch, { max: 240 });
      form.append(rows, watch.wrap);
      out.push(() => ({ items: rows.read(), watch: watch.input.value }));
    },
    timer(form, w, out) {
      const label = w.mode === "down" ? "Length in seconds (restarts the countdown)" : "Set the stopwatch to this many seconds";
      const seconds = field(label, "", { number: true });
      form.append(seconds.wrap);
      out.push(() => (seconds.input.value === "" ? {} : { seconds: Number(seconds.input.value) }));
    },
    poll(form, w, out) {
      const rows = rowsEditor("Options and votes", w.options, "votes", 2, 6);
      form.append(rows);
      out.push(() => ({ options: rows.read() }));
    },
    goal(form, w, out) {
      const current = field("Progress so far", w.current, { number: true });
      const target = field("Target", w.target, { number: true });
      const unit = field("Unit (a short word, or $)", w.unit, { max: 12 });
      form.append(current.wrap, target.wrap, unit.wrap);
      out.push(() => ({ current: Number(current.input.value), target: Number(target.input.value), unit: unit.input.value }));
    },
    note(form, w, out) {
      const text = field("Text", w.text, { long: true, max: 200 });
      form.append(text.wrap);
      out.push(() => ({ text: text.input.value }));
    },
    trades(form, w, out, extra) {
      form.append(el("div", "hint", "Entry, exit (empty = still open) and quantity for each trade"));
      w.trades.forEach((trade) => {
        const line = el("div", "item-row");
        const make = (value, hint) => {
          const input = el("input");
          input.type = "number";
          input.step = "any";
          input.className = "small";
          input.title = hint;
          input.setAttribute("aria-label", hint + " for " + trade.label);
          input.value = value === null ? "" : String(value);
          return input;
        };
        const entry = make(trade.entry, "Entry");
        const exit = make(trade.exit, "Exit");
        const quantity = make(trade.quantity, "Quantity");
        line.append(el("span", "summary", trade.label), entry, exit, quantity,
          button("✕", "danger", "Delete " + trade.label, async () => {
            if (await send({ type: "trade.remove", trade: trade.id })) line.remove();
          }));
        form.append(line);
        extra.push(() => {
          if (!line.isConnected) return null;
          const same = Number(entry.value) === trade.entry && Number(quantity.value) === trade.quantity &&
            (exit.value === "" ? trade.exit === null : Number(exit.value) === trade.exit);
          return same ? null : {
            type: "trade.edit", trade: trade.id, entry: Number(entry.value),
            exit: exit.value === "" ? null : Number(exit.value), quantity: Number(quantity.value),
          };
        });
      });
    },
    custom(form, w, out, extra) {
      form.append(el("div", "hint", w.data_notes || "What this widget shows"));
      const inputs = Object.entries(w.data || {}).map(([key, value]) => {
        const text = typeof value === "string" ? value : JSON.stringify(value);
        const one = field(key, text, { max: 400 });
        form.append(one.wrap);
        return { key, input: one.input, text, wasString: typeof value === "string" };
      });
      extra.push(() => {
        const data = {};
        for (const item of inputs) {
          if (item.input.value === item.text) continue;
          if (item.wasString) data[item.key] = item.input.value;
          else {
            try { data[item.key] = JSON.parse(item.input.value); } catch (err) { data[item.key] = item.input.value; }
          }
        }
        return Object.keys(data).length ? { type: "custom.data", id: w.id, data } : null;
      });
    },
  };

  function toggleEditor(card) {
    const open = card.querySelector(".editor");
    if (open) return open.remove();
    const w = card._widget;
    const form = el("form", "editor");
    const title = field("Name", w.title, { max: 40 });
    const dx = field("Nudge right (pixels, negative = left)", w.dx || 0, { number: true });
    const dy = field("Nudge down (pixels, negative = up)", w.dy || 0, { number: true });
    const size = field("Size (percent, 100 = normal)", Math.round((w.scale || 1) * 100), { number: true });
    form.append(title.wrap, size.wrap, dx.wrap, dy.wrap);
    const out = [];   // pieces of one widget.edit action
    const extra = []; // other actions to send (trades, custom data)
    if (editors[w.kind]) editors[w.kind](form, w, out, extra);
    const buttons = el("div", "row");
    const save = el("button", "btn primary", "Save");
    buttons.append(save, button("Cancel", "", "Close without saving", () => form.remove()));
    form.append(buttons);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      let ok = await send(Object.assign(
        { type: "widget.edit", id: w.id, title: title.input.value, dx: Number(dx.input.value || 0), dy: Number(dy.input.value || 0),
          scale: Number(size.input.value || 100) },
        ...out.map((f) => f())
      ));
      for (const make of extra) {
        const action = make();
        if (action && ok) ok = await send(action);
      }
      if (ok) form.remove();
    });
    card.append(form);
    title.input.focus();
  }

  let voiceState = { counter_keys: [] };

  function counterKey(widget, index) {
    return voiceState.counter_keys.find((k) => k.id === widget.id && k.item === index && k.delta === 1);
  }

  function updateCounter(rows, widget) {
    if (rows.dataset.kind !== "counter") rows.replaceChildren();
    rows.dataset.kind = "counter";
    while (rows.children.length > widget.items.length) rows.lastChild.remove();
    widget.items.forEach((item, index) => {
      let row = rows.children[index];
      if (!row) {
        const name = () => (widget.title + " " + (widget.items[index].label || "")).trim();
        const add = (delta) => send({ type: "counter.add", id: widget.id, item: index, delta });
        row = el("div", "item-row");
        row.append(
          el("span", "item-label"),
          button("−", "big minus", "Subtract one from " + name(), () => add(-1)),
          el("span", "item-value"),
          button("+", "big plus", "Add one to " + name(), () => add(1)),
          button("", "key", "", () => {
            const current = counterKey(widget, index);
            if (current) post("/api/voice", { op: "clear_counter_key", key: current.key });
            else post("/api/voice", { op: "set_counter_key", id: widget.id, item: index, delta: 1 });
          }),
          button("Reset", "reset", "Reset " + name() + " to zero", () =>
            send({ type: "counter.set", id: widget.id, item: index, value: 0 })
          )
        );
        rows.append(row);
      }
      const label = row.querySelector(".item-label");
      label.textContent = item.label;
      label.hidden = !item.label;
      row.querySelector(".item-value").textContent = String(item.value);
      const key = row.querySelector(".key");
      const current = counterKey(widget, index);
      key.textContent = current ? "+1 key: " + current.label + " ✕" : "Set +1 key";
      const hint = current
        ? "Remove the " + current.label + " key from this counter"
        : "Pick a keyboard key that adds one, even with no internet";
      key.title = hint;
      key.setAttribute("aria-label", hint);
    });
  }

  function clockText(seconds) {
    const total = Math.max(0, Math.round(seconds));
    const m = Math.floor(total / 60);
    return m + ":" + String(total % 60).padStart(2, "0");
  }

  const summaries = {
    timer(rows, w) {
      const elapsed = Math.max(0, w.banked + (w.running ? Date.now() / 1000 - w.started_at : 0));
      const text = w.mode === "down"
        ? "Countdown, " + clockText(w.duration - elapsed) + " left"
        : "Stopwatch at " + clockText(elapsed);
      rows.append(
        el("span", "summary", text + (w.running ? "" : " (paused)")),
        button(w.running ? "Pause" : "Start", "", (w.running ? "Pause " : "Start ") + w.title, () =>
          send({ type: "timer.control", id: w.id, op: w.running ? "pause" : "start" })
        ),
        button("Reset", "", "Reset " + w.title, () => send({ type: "timer.control", id: w.id, op: "reset" }))
      );
    },
    poll(rows, w) {
      w.options.forEach((option, index) => {
        rows.append(
          button(option.label + ": " + option.votes + "  +1", "", "Add a vote for " + option.label, () =>
            send({ type: "poll.vote", id: w.id, item: index, votes: 1 })
          )
        );
      });
      rows.append(
        button(w.open ? "Close poll" : "Reopen poll", "", w.open ? "Close the poll" : "Reopen the poll", () =>
          send({ type: "poll.open", id: w.id, open: !w.open })
        )
      );
    },
    goal(rows, w) {
      rows.append(el("span", "summary", w.current + " of " + w.target + (w.unit ? " " + w.unit : "")));
    },
    note(rows, w) {
      rows.append(el("span", "summary", w.text));
    },
    talking(rows) {
      rows.append(el("span", "summary", "Who's talking in the Discord call (fills in by itself)"));
    },
    talktime(rows) {
      rows.append(el("span", "summary", "Talk time per person in the Discord call (fills in by itself)"));
    },
    custom(rows, w) {
      rows.append(el("span", "summary", "Custom widget · " + JSON.stringify(w.data).slice(0, 120)));
      // Knobs: what this design lets you adjust without a redesign. Each change is instant and free.
      for (const knob of w.knobs || []) {
        const now = (w.knob_values || {})[knob.key];
        const label = el("label", "knob");
        label.append(el("span", "", knob.label));
        let input;
        const set = (value) => send({ type: "custom.knob", id: w.id, knob: knob.key, value });
        if (knob.type === "choice") {
          input = document.createElement("select");
          for (const option of knob.options) input.append(Object.assign(document.createElement("option"), { value: option, textContent: option }));
          input.value = now;
          input.addEventListener("change", () => set(input.value));
        } else {
          input = document.createElement("input");
          if (knob.type === "number") {
            Object.assign(input, { type: "range", min: knob.min, max: knob.max, step: knob.step, value: now });
            input.addEventListener("change", () => set(Number(input.value)));
          } else if (knob.type === "colour") {
            Object.assign(input, { type: "color", value: now || "#39ff6a" });
            input.addEventListener("change", () => set(input.value));
          } else if (knob.type === "toggle") {
            Object.assign(input, { type: "checkbox", checked: !!now });
            input.addEventListener("change", () => set(input.checked));
          } else {
            Object.assign(input, { type: "text", maxLength: 60, value: now || "" });
            input.addEventListener("change", () => set(input.value));
          }
        }
        input.setAttribute("aria-label", knob.label);
        label.append(input);
        if (knob.type === "colour" && now) {
          label.append(button("Theme colour", "small", "Follow the theme again", () => set("theme")));
        }
        rows.append(label);
      }
    },
    trades(rows, w) {
      const open = w.trades.filter((t) => t.pct === null).map((t) => t.label);
      rows.append(
        el("span", "summary", w.wins + "W – " + w.losses + "L" + (open.length ? " · open: " + open.join(", ") : "")),
        button(w.show_dollars ? "Showing $ and %" : "Showing % only", "", "Switch between percent only and dollars too", () =>
          send({ type: "trades.settings", show_dollars: !w.show_dollars })
        )
      );
    },
  };

  function updateCard(card, widget) {
    card._widget = widget;
    card.classList.toggle("is-hidden", !widget.visible);
    card.querySelector(".card-title").textContent = widget.title;
    card.querySelector(".toggle").textContent = widget.visible ? "Hide" : "Show";
    fillSlots(card.querySelector("select"), widget.slot);
    const rows = card.querySelector(".items");
    let watch = card.querySelector(".watch");
    if (widget.kind === "counter" && widget.watch) {
      if (!watch) {
        watch = el("div", "watch");
        watch.append(
          el("span", "watch-text"),
          button("Stop listening", "", "Stop counting this automatically", () =>
            send({ type: "counter.watch", id: widget.id, watch: "" })
          )
        );
        card.append(watch);
      }
      watch.querySelector(".watch-text").textContent = "Listening for: " + widget.watch;
    } else if (watch) {
      watch.remove();
    }
    let feed = card.querySelector(".feed");
    if (widget.feed === "soundboard" && !feed) {
      card.append(el("div", "feed hint", "Adds one by itself each time the soundboard bot plays a clip."));
    } else if (widget.feed !== "soundboard" && feed) {
      feed.remove();
    }
    if (widget.kind === "counter") {
      updateCounter(rows, widget);
    } else if (summaries[widget.kind]) {
      const hadFocus = rows.contains(document.activeElement);
      rows.dataset.kind = widget.kind;
      rows.className = "items row";
      rows.replaceChildren();
      summaries[widget.kind](rows, widget);
      if (hadFocus && rows.querySelector("button")) rows.querySelector("button").focus();
    }
  }

  // ---- the layout map: drag widgets into place -------------------------------------
  let dragging = false;
  function renderStage(widgets, rects) {
    if (dragging) return;                       // don't redraw under the pointer
    const stage = $("stage");
    const shown = widgets.filter((widget) => rects[widget.id] && widget.visible !== false);
    $("stage-note").textContent = shown.length
      ? ""
      : widgets.length
        ? "Positions appear once the overlay is open in OBS and a widget is showing."
        : "";
    $("stage-wrap").hidden = widgets.length === 0;
    stage.replaceChildren(...shown.map((widget) => {
      const [left, top, width, height] = rects[widget.id];
      const box = el("div", "stage-box", widget.title);
      box.tabIndex = 0;
      box.setAttribute("role", "button");
      box.setAttribute("aria-label", widget.title + ", " + left + " from the left, " + top + " from the top. Arrow keys move it.");
      const place = (x, y) => {
        box.style.left = (x / 1920) * 100 + "%";
        box.style.top = (y / 1080) * 100 + "%";
      };
      place(left, top);
      box.style.width = (width / 1920) * 100 + "%";
      box.style.height = (height / 1080) * 100 + "%";
      box.addEventListener("pointerdown", (down) => {
        if (down.button !== 0) return;
        down.preventDefault();
        box.setPointerCapture(down.pointerId);
        box.classList.add("dragging");
        dragging = true;
        const scale = 1920 / stage.clientWidth;
        let x = left;
        let y = top;
        const move = (event) => {
          x = Math.round(Math.max(0, Math.min(1920 - width, left + (event.clientX - down.clientX) * scale)));
          y = Math.round(Math.max(0, Math.min(1080 - height, top + (event.clientY - down.clientY) * scale)));
          place(x, y);
        };
        const done = (event) => {
          box.removeEventListener("pointermove", move);
          box.removeEventListener("pointerup", done);
          box.removeEventListener("pointercancel", done);
          box.classList.remove("dragging");
          dragging = false;
          if (event.type === "pointerup" && (x !== left || y !== top)) {
            post("/api/action", { type: "widget.update", id: widget.id, place_left: x, place_top: y });
          } else {
            place(left, top);
          }
        };
        box.addEventListener("pointermove", move);
        box.addEventListener("pointerup", done);
        box.addEventListener("pointercancel", done);
      });
      box.addEventListener("keydown", (event) => {
        const step = event.shiftKey ? 50 : 10;
        const by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key];
        if (!by) return;
        event.preventDefault();
        post("/api/action", { type: "widget.update", id: widget.id, shift_x: by[0], shift_y: by[1] });
      });
      return box;
    }));
  }

  function renderWidgets(widgets) {
    const seen = new Set();
    for (const widget of widgets) {
      seen.add(widget.id);
      let card = cards.get(widget.id);
      if (!card) {
        card = buildCard(widget);
        cards.set(widget.id, card);
        $("widgets").append(card);
      }
      updateCard(card, widget);
    }
    for (const [id, card] of cards) {
      if (!seen.has(id)) {
        card.remove();
        cards.delete(id);
      }
    }
    $("empty").hidden = widgets.length > 0;
  }

  // ---- Newly designed widgets waiting for approval -------------------------
  // Each is previewed in the same locked frame the overlay uses (frame.js).

  let waitingCount = 0;
  const previews = new Map(); // design id -> { row, frame, data, ready }
  let panelTheme = {};

  addEventListener("message", (event) => {
    for (const entry of previews.values()) {
      if (!entry.frame || event.source !== entry.frame.contentWindow || !event.data) continue;
      if (event.data.type === "ready") {
        event.source.postMessage({ type: "theme", theme: panelTheme }, "*");
        event.source.postMessage({ type: "data", data: entry.data, knobs: entry.knobs || {} }, "*");
      } else if (event.data.type === "size") {
        entry.frame.style.width = Math.max(40, Math.min(760, Number(event.data.width) || 0)) + "px";
        entry.frame.style.height = Math.max(30, Math.min(560, Number(event.data.height) || 0)) + "px";
      }
    }
  });

  async function loadPreview(entry, id) {
    try {
      const response = await fetch("/api/widget-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      if (!response.ok) return;
      const design = await response.json();
      entry.data = design.data;
      entry.knobs = design.knobs || {};
      entry.frame = window.ProducerFrame.create("Preview of " + design.name, design.html);
      entry.row.querySelector(".preview").append(entry.frame);
    } catch (err) {
      /* the panel shows "not running" elsewhere */
    }
  }

  function renderWaiting(waiting) {
    $("waiting-section").hidden = waiting.length === 0;
    document.title = (waiting.length ? "(" + waiting.length + " waiting) " : "") + "Producer control panel";
    if (waiting.length > waitingCount) $("waiting-section").scrollIntoView({ behavior: "smooth", block: "start" });
    waitingCount = waiting.length;
    const seen = new Set();
    for (const item of waiting) {
      seen.add(item.id);
      if (previews.has(item.id)) continue;
      const row = el("div", "waiting-row");
      const answer = (accept) => post("/api/widget-approval", { id: item.id, accept });
      const buttons = el("div", "row");
      buttons.append(
        button("Approve and show on stream", "primary", "Put " + item.name + " on the overlay", () => answer(true)),
        button("Discard", "danger", "Throw " + item.name + " away", () => answer(false))
      );
      row.append(el("strong", "", item.name), el("div", "preview"), buttons);
      const entry = { row, frame: null, data: {} };
      previews.set(item.id, entry);
      $("waiting").append(row);
      loadPreview(entry, item.id);
    }
    for (const [id, entry] of previews) {
      if (seen.has(id)) continue;
      entry.row.remove();
      previews.delete(id);
    }
  }

  // ---- Discord call ---------------------------------------------------------

  const DISCORD_STATES = {
    off: "Off", starting: "Starting…", waiting: "Waiting for you", joining: "Joining…", joined: "In the call", error: "Problem",
  };
  let discordPeople = [];
  let liveVoices = [];

  function talkClock(seconds) {
    const total = Math.floor(seconds);
    return Math.floor(total / 60) + ":" + String(total % 60).padStart(2, "0");
  }

  function renderDiscord(discord) {
    $("discord-status").textContent = DISCORD_STATES[discord.state] + (discord.channel ? ": " + discord.channel : "");
    $("discord-status").className = "status " + (discord.state === "joined" ? "on" : "off");
    $("discord-message").textContent = discord.message;
    $("discord-message").hidden = !discord.message;
    // The call's health: how much sound arrived from Discord and how much of it could not be understood.
    const health = discord.health || {};
    const failedShare = callHealth.packets ? callHealth.failed / callHealth.packets : 0;
    $("discord-health").hidden = !callHealth.packets;
    $("discord-health").textContent = "Call sound: " + (callHealth.packets || 0) + " pieces received in the last few seconds, " + (callHealth.failed || 0) + " unreadable" +
      (failedShare > 0.2 ? ". That is a lot: the talking lights and talk time will be unreliable. Send the diagnostics." : ".");
    $("discord-health").style.color = failedShare > 0.2 ? "var(--red)" : "";
    $("discord-on").textContent = discord.on ? "Turn off (bot leaves the call)" : "Turn on (bot joins your call)";
    $("discord-on").onclick = () => post("/api/discord", { op: "on", on: !discord.on });
    if (document.activeElement !== $("discord-noise")) $("discord-noise").value = discord.noise;
    $("discord-token-state").textContent = discord.token_saved ? "(saved — paste a new one to replace it)" : "(not saved yet)";
    discordPeople = discord.people;
    const list = $("discord-people");
    while (list.children.length > discord.people.length) list.lastChild.remove();
    discord.people.forEach((person, index) => {
      let row = list.children[index];
      if (!row || row.dataset.id !== person.id) {
        const fresh = el("div", "item-row person");
        fresh.dataset.id = person.id;
        const name = el("input");
        name.maxLength = 40;
        name.setAttribute("aria-label", "Name shown on stream");
        name.addEventListener("change", () => post("/api/discord", { op: "rename", id: person.id, name: name.value }));
        const me = el("label", "hint who");
        const meBox = el("input");
        meBox.type = "checkbox";
        meBox.className = "me";
        meBox.addEventListener("change", () => post("/api/discord", { op: "me", id: meBox.checked ? person.id : null }));
        me.append(meBox, " this is me");
        const out = el("label", "hint who");
        const outBox = el("input");
        outBox.type = "checkbox";
        outBox.className = "out";
        outBox.addEventListener("change", () => post("/api/discord", { op: "leave_out", id: person.id, out: outBox.checked }));
        out.append(outBox, " leave out");
        fresh.append(el("span", "voice-dot"), name, el("span", "hint talk"), me, out);
        if (row) row.replaceWith(fresh);
        else list.append(fresh);
        row = fresh;
      }
      const input = row.querySelector("input");
      input.title = "Shown on stream. Discord name: " + person.discord_name;
      if (document.activeElement !== input) input.value = person.name;
      row.querySelector("input.me").checked = discord.me === person.id;
      row.querySelector("input.out").checked = (discord.left_out || []).includes(person.id);
    });
    if (document.activeElement !== $("discord-transcribe")) $("discord-transcribe").checked = Boolean(discord.transcribe);
    const text = discord.text || {};
    const callHealth = discord.health || {};
    const share = text.heard_seconds ? Math.round((100 * text.work_seconds) / text.heard_seconds) : 0;
    $("discord-text-note").textContent =
      (health.packets ? "Listening: " + health.failed + " of " + health.packets + " sound packets couldn't be decoded. " : "") +
      (discord.transcribe && text.sentences
        ? "Turned " + text.sentences + " sentences (" + text.heard_seconds + " seconds of speech) into text, using " + share +
          "% as much time as the speech itself took" +
          (text.dropped ? ". Fell behind and let " + text.dropped + " go: pick a lighter speech engine under Voice settings." : ".")
        : "");
    renderVoices(liveVoices);
  }

  function renderVoices(people) {
    liveVoices = people || [];
    [...$("discord-people").children].forEach((row, index) => {
      const live = liveVoices[index];
      row.classList.toggle("talking", Boolean(live && live.talking));
      row.querySelector(".talk").textContent = live ? "talked " + talkClock(live.seconds) : "";
    });
  }

  function renderHelpers(helpers) {
    $("heads-up").hidden = helpers.alerts.length === 0;
    $("alerts").replaceChildren(...helpers.alerts.map((alert) => {
      const row = document.createElement("div");
      row.className = "alert";
      const text = document.createElement("strong");
      text.textContent = alert.text;
      const fix = document.createElement("span");
      fix.className = "hint";
      fix.textContent = alert.fix;
      const reminder = alert.kind === "reminder";
      const later = document.createElement("button");
      later.className = "btn";
      later.type = "button";
      later.textContent = reminder ? "Remind me again in 10 minutes" : "Hide for 10 minutes";
      later.addEventListener("click", () => post("/api/option", { name: "warning_snooze", value: alert.id }));
      const never = document.createElement("button");
      never.className = "btn";
      never.type = "button";
      never.textContent = reminder ? "Done" : "Never on this scene";
      never.addEventListener("click", () => post("/api/option", { name: reminder ? "reminder_done" : "warning_never_here", value: alert.id }));
      row.append(text, fix, never, " ", later);
      return row;
    }));
    const marks = { yes: "✓", no: "✗", unknown: "?" };
    $("checklist-section").hidden = helpers.checklist.length === 0;
    $("checklist").replaceChildren(...helpers.checklist.map((item) => {
      const row = el("div", "check-row " + item.state);
      row.append(el("span", "mark", marks[item.state]), el("span", "what", item.what), el("span", "hint", item.note));
      return row;
    }));
    $("reminders").textContent = helpers.reminders.length
      ? "Reminders waiting: " + helpers.reminders.map((r) => r.text + " (in " + r.minutes + " min)").join("; ")
      : "";
    const kinds = $("warning-kinds");
    if (kinds.children.length !== helpers.kinds.length) {
      kinds.replaceChildren(...helpers.kinds.map((kind) => {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.dataset.kind = kind.id;
        box.addEventListener("change", () => post("/api/option", { name: "warning", value: kind.id, on: box.checked }));
        label.append(box, " " + kind.name);
        return label;
      }));
    }
    helpers.kinds.forEach((kind) => {
      const box = kinds.querySelector('input[data-kind="' + kind.id + '"]');
      if (box && document.activeElement !== box) box.checked = kind.on;
    });
  }

  let routineOptions = "";
  function renderRoutines(view) {
    $("routine-list").replaceChildren(...view.routines.map((routine) => {
      const row = el("div", "routine-row" + (routine.on ? "" : " off"));
      const on = document.createElement("input");
      on.type = "checkbox";
      on.checked = routine.on;
      on.setAttribute("aria-label", "On");
      on.addEventListener("change", () => post("/api/action", { type: "routine.switch", id: routine.id, on: on.checked }));
      const count = el("span", "hint", "ran " + routine.runs + (routine.undone ? ", undone " + routine.undone : ""));
      const remove = el("button", "btn small", "Remove");
      remove.type = "button";
      remove.addEventListener("click", () => post("/api/action", { type: "routine.remove", id: routine.id }));
      row.append(on, el("span", "said", routine.text), count, remove);
      return row;
    }));
    const signature = JSON.stringify([view.triggers, view.steps]);
    if (signature !== routineOptions) {
      routineOptions = signature;
      $("routine-when").replaceChildren(...view.triggers.map((t) => Object.assign(document.createElement("option"), { value: t.id, textContent: t.text })));
      $("routine-do").replaceChildren(...view.steps.map((step) => Object.assign(document.createElement("option"), { value: step.id, textContent: step.text })));
      $("routine-form").dataset.ready = "1";
      routineFields(view);
    }
    $("routine-form").routineView = view;
  }

  function routineFields(view) {
    const trigger = view.triggers.find((t) => t.id === $("routine-when").value) || {};
    const step = view.steps.find((item) => item.id === $("routine-do").value) || {};
    $("routine-scene").hidden = !trigger.needs_scene;
    $("routine-target").hidden = !step.needs_target;
    $("routine-amount").hidden = !step.needs_amount;
    $("routine-text").hidden = !step.needs_text;
  }

  function renderSelfTest(test) {
    const marks = { yes: "✓", no: "✗", unknown: "?" };
    $("selftest-run").disabled = test.running;
    $("selftest-cases").textContent = String(test.cases);
    const bad = test.rows.filter((r) => r.state === "no").length;
    const unsure = test.rows.filter((r) => r.state === "unknown").length;
    $("selftest-status").textContent = test.running
      ? "Running…" + (test.rows.length ? " checking with Claude, this takes up to a minute." : "")
      : test.rows.length
        ? (test.rows.length - bad - unsure) + " fine, " + bad + " to fix, " + unsure + " couldn't tell."
        : "";
    $("selftest-rows").replaceChildren(...test.rows.map((item) => {
      const line = el("div", "check-row " + item.state);
      line.append(el("span", "mark", marks[item.state]), el("span", "what", item.what), el("span", "hint", item.note));
      return line;
    }));
  }

  function renderRecap(recap) {
    $("recap-section").hidden = recap.lines.length === 0;
    $("recap-lines").replaceChildren(...recap.lines.map((line) => el("p", "", line)));
    const written = recap.draft ? [...recap.draft.titles.map((title) => el("p", "", "Title: " + title)), el("p", "", "Post: " + recap.draft.post)] : [];
    $("recap-written").replaceChildren(...written);
  }

  function renderChat(chat) {
    const sources = chat.sources || {};
    const reading = Object.values(sources).some((source) => source.state === "on");
    $("chat-status").textContent = reading ? "Reading" : "Not reading";
    $("chat-status").className = "status " + (reading ? "on" : "off");
    if (document.activeElement !== $("twitch-channel")) $("twitch-channel").value = chat.twitch_channel;
    if (document.activeElement !== $("chat-alerts")) $("chat-alerts").checked = chat.alerts;
    $("chat-notes").textContent = ["twitch", "kick"].map((name) => (sources[name] ? sources[name].note : "")).filter(Boolean).join("  ·  ") +
      (chat.counts.messages ? "  ·  " + chat.counts.messages + " messages, " + chat.counts.votes + " poll votes so far." : "");
    const words = { follow: "followed", sub: "subscribed", resub: "resubscribed", gift: "gifted a sub", raid: "raided" };
    $("chat-list").replaceChildren(...chat.messages.map((message) => {
      const row = el("div", "chat-line" + (message.kind === "message" ? "" : " event"));
      const who = el("span", "who");
      who.textContent = message.name;
      who.title = message.platform;
      const said = el("span", "said");
      said.textContent = message.kind === "message" ? message.text : words[message.kind] + (message.detail ? " (" + message.detail + ")" : "");
      row.append(who, said);
      if (message.first) row.append(Object.assign(el("span", "tag"), { textContent: "first ever message" }));
      else if (message.arrived) row.append(Object.assign(el("span", "tag"), { textContent: "just arrived" }));
      if (message.platform !== "twitch") row.append(Object.assign(el("span", "tag"), { textContent: message.platform }));
      if (message.kind === "message") {
        const show = el("button", "btn small");
        show.type = "button";
        show.textContent = "Show on stream";
        show.addEventListener("click", () => post("/api/action", { type: "chat.feature", id: message.id }));
        row.append(show);
      }
      return row;
    }));
    const restream = chat.restream || {};
    $("restream-redirect").textContent = restream.redirect || "";
    $("restream-connect").hidden = !restream.has_app || restream.signed_in;
    $("restream-forget").hidden = !restream.signed_in;
    const twitch = chat.twitch || {};
    $("twitch-sign-in").hidden = !twitch.has_client_id || twitch.signed_in;
    $("twitch-sign-out").hidden = !twitch.signed_in;
    $("twitch-code").hidden = !twitch.code;
    if (twitch.code) {
      $("twitch-code").replaceChildren("Go to " + twitch.code.address + " and type: ", Object.assign(document.createElement("b"), { textContent: twitch.code.code }));
    }
    $("twitch-note").textContent = twitch.problem
      ? twitch.problem
      : twitch.signed_in
        ? "Signed in" + (twitch.name ? " as " + twitch.name : "") + ". Say “mark that”, “make a Twitch clip”, or “change the title to …”."
        : "";
  }

  function renderDota(dota) {
    const status = $("dota-status");
    status.textContent = dota.receiving ? "Receiving" : dota.set_up ? "Waiting for Dota" : "Not set up";
    status.className = "status " + (dota.receiving ? "on" : "off");
    $("dota-setup").hidden = dota.set_up;
    $("dota-remove").hidden = !dota.set_up;
    const phases = { menu: "in the menu", loading: "loading", picking: "picking heroes", strategy: "strategy time", playing: "in a match", post_game: "on the results screen" };
    $("dota-note").textContent = dota.receiving
      ? "Dota is " + (phases[dota.phase] || "running") +
        (dota.hero ? " as " + dota.hero + (dota.kda ? " (" + dota.kda.join("/") + ")" : "") : "") +
        ". Ask for “a win loss record from Dota”, “a K D A counter” or “a buyback widget”."
      : dota.set_up
        ? "The file is in place. If Dota is running and this still says waiting: in Steam, right-click Dota 2 → Properties → General → Launch Options, type " +
          dota.launch_option + " and restart Dota."
        : "";
  }

  function renderPrivacy(privacy) {
    $("panel-on-stream").hidden = !privacy.panel_on_stream;
    $("privacy-row").hidden = !privacy.scene;
    if (document.activeElement !== $("privacy-rule")) $("privacy-rule").value = privacy.rule;
    $("privacy-rule").dataset.scene = privacy.scene || "";
    $("privacy-note").textContent = privacy.reason
      ? "Not sending pictures right now: " + privacy.reason + " Producer still works; it just can't see behind its widgets here." +
        (privacy.rule === "auto" ? " If this scene never shows anything private, choose “Fine to send” below." : "")
      : privacy.scene
        ? "Pictures of “" + privacy.scene + "” may be sent." +
          (privacy.held_back ? " " + privacy.held_back + " pictures have been held back since Producer started." : "")
        : "";
  }

  function renderVision(vision) {
    const every = $("vision-seconds");
    if (every.options.length !== vision.intervals.length) {
      every.replaceChildren(...vision.intervals.map((s) => new Option(s + " seconds", String(s))));
    }
    if (document.activeElement !== $("vision-mode")) $("vision-mode").value = vision.mode;
    if (document.activeElement !== every) every.value = String(vision.seconds);
    every.disabled = vision.mode !== "always";
    $("vision-note").textContent = vision.problem
      ? vision.problem
      : "It only ever sees OBS's output, the same picture your viewers get. " +
        (vision.mode === "always"
          ? vision.looks + " looks so far" + (vision.skipped ? ", and " + vision.skipped + " saved because nothing had changed. " : ". ")
          : "") +
        (vision.note ? "Last saw: " + vision.note : "");
  }

  let notesDirty = false;

  const UPDATE_TEXT = {
    unknown: "Not checked for updates yet.",
    checking: "Checking for updates…",
  };

  function renderSettings(options, update) {
    const approve = options.approve_new_widgets;
    $("approve-new").textContent = approve ? "On — turn off" : "Off — turn on";
    $("approve-new").onclick = () => post("/api/option", { name: "approve_new_widgets", on: !approve });
    if (document.activeElement !== $("brain-model")) $("brain-model").value = options.brain_model || "fast";
    if (document.activeElement !== $("quick-commands")) $("quick-commands").checked = options.quick_commands !== false;
    if (document.activeElement !== $("notes") && !notesDirty) $("notes").value = options.notes || "";
    if (!update) {
      $("update-status").textContent = "Updates aren't available in this copy.";
      $("update-check").hidden = true;
      return;
    }
    const version = update.version ? " (this is version " + update.version + ")" : "";
    $("update-status").textContent = update.developer_copy
      ? "Developer copy: update with git."
      : (update.message || UPDATE_TEXT[update.status] || "") + version;
    $("update-check").hidden = update.developer_copy;
    $("update-check").disabled = !update.can_install;
    $("update-install").hidden = update.status !== "available";
    $("update-install").disabled = !update.can_install;
    $("update-back").hidden = !update.can_go_back;
  }

  function renderSaved(all) {
    renderWaiting(all.filter((item) => item.pending));
    const saved = all.filter((item) => !item.pending);
    $("saved-section").hidden = saved.length === 0;
    $("saved").replaceChildren(
      ...saved.map((item) => {
        const row = el("div", "item-row");
        const name = el("span", "summary", item.name);
        name.title = item.description;
        row.append(
          name,
          button("Show", "", "Show " + item.name + " on the overlay", () =>
            send({ type: "custom.show", template: item.id })
          ),
          button("Delete", "danger", "Delete the saved widget " + item.name, () =>
            send({ type: "custom.forget", template: item.id })
          )
        );
        return row;
      })
    );
  }

  function renderLog(entries) {
    $("log").replaceChildren(
      ...entries.map((entry) => {
        const row = el("li");
        const when = new Date(entry.time * 1000);
        row.append(
          el("time", "", when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }))
        );
        const text = el("span");
        if (entry.heard) {
          text.append(el("span", "heard", (entry.source === "typed" ? "Typed: “" : entry.source === "listening" ? "Overheard: “" : "Heard: “") + entry.heard + "”"));
        }
        text.append(entry.did);
        row.append(text);
        return row;
      })
    );
  }

  function toggleRow(container, entries) {
    container.replaceChildren(
      ...entries.map((entry) => {
        const node = button(entry.label, entry.className, entry.title, entry.onClick);
        node.setAttribute("aria-pressed", String(entry.pressed));
        return node;
      })
    );
  }

  let confirmId = null;

  function renderObs(obs, confirm) {
    $("obs-status").textContent = obs.connected ? "Connected" : "Not connected";
    $("obs-status").className = "status " + (obs.connected ? "on" : "off");
    $("obs-error").textContent = obs.error || "";
    $("obs-error").hidden = !obs.error;
    $("obs-password-form").hidden = !obs.needs_password;
    $("obs-controls").hidden = !obs.connected;

    toggleRow($("obs-scenes"), obs.scenes.map((scene) => ({
      label: scene,
      className: scene === obs.current_scene ? "active" : "",
      title: "Switch to scene " + scene,
      pressed: scene === obs.current_scene,
      onClick: () => send({ type: "obs.scene", scene }),
    })));
    toggleRow($("obs-sources"), obs.sources.map((source) => ({
      label: source.name,
      className: source.visible ? "" : "off",
      title: (source.visible ? "Hide " : "Show ") + source.name,
      pressed: source.visible,
      onClick: () => send({ type: "obs.source", source: source.name, visible: !source.visible }),
    })));
    toggleRow($("obs-audio"), obs.audio.map((input) => ({
      label: input.name + (input.muted ? " (muted)" : ""),
      className: input.muted ? "off" : "",
      title: (input.muted ? "Unmute " : "Mute ") + input.name,
      pressed: !input.muted,
      onClick: () => send({ type: "obs.mute", input: input.name, muted: !input.muted }),
    })));

    $("obs-record").textContent = obs.recording ? "● Recording — stop" : "Start recording";
    $("obs-record").className = "btn" + (obs.recording ? " live" : "");
    $("obs-record").onclick = () => send({ type: "obs.record", active: !obs.recording });
    $("obs-stream").textContent = obs.streaming ? "● LIVE — stop stream…" : "Start stream…";
    $("obs-stream").className = "btn" + (obs.streaming ? " live" : "");
    $("obs-stream").onclick = () => send({ type: "obs.stream", active: !obs.streaming });

    const wasHidden = $("confirm").hidden;
    confirmId = confirm ? confirm.id : null;
    $("confirm").hidden = !confirm;
    if (confirm) {
      $("confirm-label").textContent = confirm.label + "?";
      if (wasHidden) $("confirm-no").focus();
    }
  }

  async function post(path, body) {
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const result = await response.json();
      showError(response.ok ? "" : result.error || "That did not work.");
      return response.ok;
    } catch (err) {
      showError("Producer is not running. Start it again with start.bat.");
      return false;
    }
  }

  const VOICE_STATES = {
    listening: "● Listening… let go when you're done",
    transcribing: "Working out what you said…",
  };

  function renderBrain(brain, voice) {
    voiceState = voice;
    const capturing = voice.capturing;
    let status = "";
    if (capturing) status = "Press the key you want to use now (Esc cancels)…";
    else if (VOICE_STATES[voice.state]) status = VOICE_STATES[voice.state];
    else if (brain.designing) status = "Designing “" + brain.designing + "”… this can take up to a minute.";
    else if (brain.busy) status = "Thinking…";
    if (brain.waiting) status += " (" + brain.waiting + " more request" + (brain.waiting > 1 ? "s" : "") + " waiting their turn)";
    else if (!voice.ready) status = "Voice isn't ready yet. You can type requests below.";
    else if (!voice.talk_key_set) status = "Pick a talk key below, or type a request.";
    else if (voice.talk_mode === "tap") status = "Tap " + voice.talk_key + ", talk, tap again. Or type a request.";
    else status = "Hold " + voice.talk_key + " and talk, or type a request.";
    $("voice-status").textContent = status;
    // The badge in the header: visible from across the room while something is in progress.
    let working = "";
    if (brain.designing) working = "● Designing “" + brain.designing + "”…";
    else if (brain.busy) working = "● Working…";
    else if (voice.state === "transcribing") working = "● Working…";
    if (working && brain.waiting) working += " +" + brain.waiting + " waiting";
    $("working").textContent = working;
    $("working").hidden = !working;
    $("voice-status").className = "voice-status" + (voice.state === "listening" || capturing ? " hot" : "");

    const problems = voice.problems.slice();
    if (brain.problem) problems.unshift(brain.problem);
    $("brain-problems").replaceChildren(...problems.map((text) => el("li", "", text)));
    $("brain-problems").hidden = problems.length === 0;
    $("api-key-form").hidden = brain.ready;

    $("talk-key").textContent = voice.talk_key;
    if (document.activeElement !== $("talk-mode")) $("talk-mode").value = voice.talk_mode || "hold";
    const hold = voice.last_hold;
    $("last-hold").textContent = hold
      ? "Last time it listened for " + hold.seconds + " seconds and stopped because: " + hold.ended_by +
        (hold.false_releases ? ". The key wrongly reported a release " + hold.false_releases + " time(s) and was ignored." : ".") +
        (hold.missed_keys
          ? " Since Producer started, Windows failed to report the talk key " + hold.missed_keys + " time(s); Producer noticed anyway."
          : "")
      : "";
    $("set-talk-key").textContent = capturing === "talk" ? "Cancel" : "Change";
    const mic = $("microphone");
    const names = ["", ...voice.microphones];
    if (mic.options.length !== names.length) {
      mic.replaceChildren(...names.map((n) => new Option(n || "Automatic (Yeti if found)", n)));
    }
    if (document.activeElement !== mic) {
      mic.value = voice.microphones.includes(voice.microphone) ? voice.microphone : "";
    }
    $("mic-now").textContent = voice.microphone ? "Using: " + voice.microphone : "";
    const speech = $("speech-model");
    const models = Object.entries(voice.speech_models || {});
    if (speech.options.length !== models.length) {
      speech.replaceChildren(...models.map(([value, label]) => new Option(label, value)));
    }
    if (document.activeElement !== speech) speech.value = voice.speech_model;
    $("listening").hidden = !voice.background_on;
    $("always-listen").textContent = voice.always_listen ? "On — turn off" : "Off — turn on";
    $("cost").textContent =
      "Claude cost since Producer started: $" + brain.cost.toFixed(4) + " (" + brain.requests + " requests)";
  }

  // ---- memory, what it may do by itself, and spending ------------------------

  const money = (n) => "$" + (n < 0.1 ? n.toFixed(3) : n.toFixed(2));
  let editingMemory = null; // id of the memory item being edited, so redraws don't wipe the box

  function memoryRow(item) {
    const row = el("div", "mem-item" + (item.status === "suggested" ? " suggested" : ""));
    if (editingMemory === item.id) {
      const box = el("input");
      box.maxLength = 200;
      box.value = item.text;
      box.setAttribute("aria-label", "What it should say");
      const save = async () => {
        if (await post("/api/memory", { op: "edit", id: item.id, text: box.value })) editingMemory = null;
      };
      box.addEventListener("keydown", (event) => {
        if (event.key === "Enter") save();
        if (event.key === "Escape") { editingMemory = null; row.replaceWith(memoryRow(item)); }
      });
      row.append(box, button("Save", "primary", "Save this change", save),
        button("Cancel", "", "Leave it as it was", () => { editingMemory = null; row.replaceWith(memoryRow(item)); }));
      setTimeout(() => box.focus(), 0);
      return row;
    }
    row.append(el("span", "mem-text", item.text));
    if (item.status === "suggested") {
      row.append(
        button("Keep", "primary", "Remember this", () => post("/api/memory", { op: "keep", id: item.id })),
        button("Discard", "", "Don't remember this", () => post("/api/memory", { op: "discard", id: item.id }))
      );
    }
    row.append(
      button("Edit", "", "Change what this says", () => { editingMemory = item.id; row.replaceWith(memoryRow(item)); }),
    );
    if (item.status !== "suggested") {
      row.append(button("Delete", "danger", "Forget this", () => post("/api/memory", { op: "delete", id: item.id })));
    }
    const when = item.at ? new Date(item.at * 1000).toLocaleDateString([], { day: "numeric", month: "short" }) : "";
    row.append(el("span", "mem-source", "From: " + item.source + (when ? " · " + when : "")));
    return row;
  }

  function renderMemory(memory) {
    $("memory-status").textContent = memory.paused ? "Paused" : "Learning";
    $("memory-status").className = "status " + (memory.paused ? "off" : "on");
    $("memory-pause").textContent = memory.paused ? "Learning is paused — turn back on" : "Pause learning";
    $("memory-pause").onclick = () => post("/api/memory", { op: "pause", on: !memory.paused });
    const kinds = $("memory-kind");
    if (!kinds.options.length) {
      kinds.replaceChildren(...Object.entries(memory.kinds).map(([value, label]) => new Option(label, value)));
      kinds.value = "fact";
    }
    if (editingMemory && !memory.items.some((item) => item.id === editingMemory)) editingMemory = null;
    if (!editingMemory || !document.activeElement || document.activeElement.tagName !== "INPUT" ||
        !document.activeElement.closest(".mem-item")) {
      const waiting = memory.items.filter((item) => item.status === "suggested");
      const known = memory.items.filter((item) => item.status !== "suggested");
      const waitingNodes = waiting.map(memoryRow);
      if (waiting.length) {
        waitingNodes.unshift(el("p", "mem-kind", "Learned, waiting for you to keep or discard (" + waiting.length + ")"));
      }
      $("memory-waiting").replaceChildren(...waitingNodes);
      const nodes = [];
      for (const [kind, label] of Object.entries(memory.kinds)) {
        const rows = known.filter((item) => item.kind === kind);
        if (rows.length) nodes.push(el("p", "mem-kind", label), ...rows.map(memoryRow));
      }
      $("memory-items").replaceChildren(...nodes);
      $("memory-count").textContent = known.length
        ? "Show the " + known.length + " thing" + (known.length > 1 ? "s" : "") + " it knows"
        : "Nothing learned yet";
    }
    const learner = memory.learner || {};
    $("memory-learn").disabled = !!learner.busy;
    $("memory-learn").textContent = learner.busy ? "Looking…" : "Look for things to learn now";
    $("memory-note").textContent =
      (learner.last ? learner.last + " " : "") +
      (learner.waiting ? learner.waiting + " request" + (learner.waiting > 1 ? "s" : "") + " not looked at yet. " : "") +
      "It looks by itself when a stream ends and when Producer starts.";
    const summary = memory.summary || { fresh: [], by_itself: [] };
    $("summary-section").hidden = summary.fresh.length === 0;
    $("summary-list").replaceChildren(...summary.fresh.map((text) => el("li", "", text)));
    $("summary-auto").textContent = summary.by_itself.length
      ? "Doing by itself now: " + summary.by_itself.join(", ") + "."
      : "Nothing is set to act by itself yet; everything asks first.";
  }

  function renderAutonomy(autonomy) {
    const levels = Object.entries(autonomy.levels);
    $("behaviours").replaceChildren(...autonomy.behaviours.map((behaviour) => {
      const row = el("div", "behaviour");
      const name = el("div", "behaviour-name");
      name.append(el("strong", "", behaviour.name), el("span", "hint", behaviour.about + " Cost: " + behaviour.cost + "."));
      const select = el("select");
      select.setAttribute("aria-label", "How much “" + behaviour.name + "” may do by itself");
      select.replaceChildren(...levels.map(([value, label]) => new Option(label, value)));
      select.value = behaviour.level;
      select.addEventListener("change", () => post("/api/autonomy", { op: "level", id: behaviour.id, level: select.value }));
      row.append(name, select);
      return row;
    }));
    const nodes = autonomy.suggestions.map((suggestion) => {
      const row = el("div", "suggestion");
      const text = el("div", "suggestion-text");
      text.append(el("strong", "", suggestion.text),
        el("span", "hint", (suggestion.because ? "Because " + suggestion.because + ". " : "") + "(" + suggestion.behaviour + ")"));
      row.append(text,
        button("Yes", "primary", "Do it", () => post("/api/autonomy", { op: "answer", id: suggestion.id, accept: true })),
        button("No", "", "Not this time", () => post("/api/autonomy", { op: "answer", id: suggestion.id, accept: false })));
      return row;
    });
    for (const behaviour of autonomy.behaviours.filter((b) => b.offer_raise)) {
      const row = el("div", "suggestion");
      const text = el("div", "suggestion-text");
      text.append(el("strong", "", "You keep saying yes to “" + behaviour.name + "”. Let it do this by itself and tell you?"),
        el("span", "hint", "You can move it back any time under Memory."));
      row.append(text,
        button("Yes, do it and tell me", "primary", "Raise this to Do it and tell me",
          () => post("/api/autonomy", { op: "offer", id: behaviour.id, accept: true })),
        button("Keep asking", "", "Leave it at Suggest", () => post("/api/autonomy", { op: "offer", id: behaviour.id, accept: false })));
      nodes.push(row);
    }
    if (autonomy.held) {
      nodes.push(el("p", "hint", autonomy.held + (autonomy.held === 1 ? " suggestion is" : " suggestions are") + " waiting for a quiet moment in your match."));
    }
    $("suggestions").replaceChildren(...nodes);
    $("suggest-section").hidden = nodes.length === 0;
  }

  function renderCosts(costs) {
    $("spend-total").textContent = money(costs.month_total) + " this month" + (costs.limit ? " of " + money(costs.limit) : "");
    $("spend-total").className = "status " + (costs.over_limit ? "off" : "on");
    $("spend-warning").hidden = !costs.over_limit;
    $("spend-warning").textContent = costs.over_limit
      ? "The monthly limit is reached. Watching, trackers, learning and design checks are paused. What you ask for directly still works."
      : "";
    const head = el("tr");
    head.append(el("th", "", "Feature"), el("th", "", "Since start"), el("th", "", "This month"), el("th", "", "Calls"));
    const rows = costs.rows.map((row) => {
      const tr = el("tr");
      tr.append(el("td", "", row.label + (row.automatic ? " (by itself)" : "")), el("td", "", money(row.session)),
        el("td", "", money(row.month)), el("td", "", String(row.calls)));
      return tr;
    });
    const total = el("tr", "total");
    total.append(el("td", "", "Total"), el("td", "", money(costs.session_total)), el("td", "", money(costs.month_total)), el("td", "", ""));
    $("spend-table").replaceChildren(head, ...rows, total);
    if (document.activeElement !== $("spend-limit")) $("spend-limit").value = costs.limit || "";
    if (document.activeElement !== $("spend-session")) $("spend-session").value = costs.session_limit || "";
    if (costs.over_session && !costs.over_limit) {
      $("spend-warning").hidden = false;
      $("spend-warning").textContent = "This stream's limit is reached. Watching, trackers, learning and design checks are paused until Producer is restarted. What you ask for directly still works.";
    }
  }

  function render(state) {
    if (state.memory) renderMemory(state.memory);
    if (state.autonomy) renderAutonomy(state.autonomy);
    if (state.costs) renderCosts(state.costs);
    renderBrain(state.brain, state.voice);
    renderObs(state.obs, state.confirm);
    slots = state.slots;
    if (state.theme) {
      if (document.activeElement !== $("theme-preset")) $("theme-preset").value = state.theme.name === "your own" ? "" : state.theme.name;
      if (document.activeElement !== $("theme-accent")) $("theme-accent").value = state.theme.variables["--green"];
      for (const entry of previews.values()) {
        if (entry.frame && entry.frame.contentWindow) entry.frame.contentWindow.postMessage({ type: "theme", theme: state.theme.variables }, "*");
      }
      panelTheme = state.theme.variables;
    }
    fillSlots($("new-slot"));
    renderWidgets(state.widgets);
    renderStage(state.widgets, state.rects || {});
    renderSaved(state.saved || []);
    renderSettings(state.options || {}, state.update);
    if (state.vision) renderVision(state.vision);
    if (state.privacy) renderPrivacy(state.privacy);
    if (state.dota) renderDota(state.dota);
    if (state.chat) renderChat(state.chat);
    if (state.recap) renderRecap(state.recap);
    $("shortcut-list").replaceChildren(...(state.shortcuts || []).map((shortcut) => {
      const row = el("div", "routine-row");
      const forget = el("button", "btn small", "Forget");
      forget.type = "button";
      forget.addEventListener("click", () => post("/api/option", { name: "shortcut_forget", value: shortcut.say }));
      row.append(el("span", "said", "“" + shortcut.say + "”"), el("span", "hint", "does: " + shortcut.does + " · used " + shortcut.runs), forget);
      return row;
    }));
    $("pause-section").classList.toggle("is-paused", !!state.paused);
    $("pause-on").hidden = !!state.paused;
    $("pause-off").hidden = !state.paused;
    $("pause-note").textContent = state.paused
      ? "PAUSED. Producer is doing nothing by itself: no routines, suggestions, watching, trackers, automatic clips or alerts. What you ask for still works."
      : "A panic button. Your own requests still work.";
    if (state.selftest) renderSelfTest(state.selftest);
    if (state.routines) renderRoutines(state.routines);
    if (state.helpers) renderHelpers(state.helpers);
    if (state.discord) renderDiscord(state.discord);
    renderLog(state.log);
    $("undo").disabled = !state.undo;
    $("undo").title = state.undo ? "Undo: " + state.undo : "Nothing to undo";
  }

  function setStatus(connected) {
    $("status").textContent = connected ? "Running" : "Not connected";
    $("status").className = "status " + (connected ? "on" : "off");
  }

  let build = null; // which version of this page's files is loaded

  function connect() {
    const ws = new WebSocket("ws://" + location.host + "/ws/panel");
    ws.onopen = () => {
      setStatus(true);
      showError("");
    };
    ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "state") {
        // After an update the page files change: reload once to pick them up.
        if (build && message.build && message.build !== build) return location.reload();
        build = message.build || build;
        render(message);
      }
      else if (message.type === "voices") renderVoices(message.people);
    };
    ws.onclose = () => {
      setStatus(false);
      setTimeout(connect, 2000);
    };
  }

  $("summary-seen").addEventListener("click", () => post("/api/memory", { op: "seen" }));
  $("memory-learn").addEventListener("click", () => post("/api/memory", { op: "learn_now" }));
  $("memory-wipe").addEventListener("click", () => {
    if (confirm("Wipe everything Producer has learned about you? This can't be undone.")) post("/api/memory", { op: "wipe" });
  });
  $("memory-add").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("memory-text").value.trim();
    if (text && (await post("/api/memory", { op: "add", text, kind: $("memory-kind").value }))) $("memory-text").value = "";
  });
  $("spend-limit-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const value = $("spend-limit").value.trim();
    post("/api/costs", { limit: value ? Number(value) : null });
  });
  $("undo").addEventListener("click", () => send({ type: "undo" }));
  $("say-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("say").value.trim();
    if (!text) return;
    $("say").value = "";
    await post("/api/say", { text });
  });
  $("api-key-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/api-key", { key: $("api-key").value })) $("api-key").value = "";
  });
  $("set-talk-key").addEventListener("click", () =>
    post("/api/voice", { op: voiceState.capturing === "talk" ? "cancel" : "set_talk_key" })
  );
  $("talk-mode").addEventListener("change", () => post("/api/voice", { op: "talk_mode", mode: $("talk-mode").value }));
  $("always-listen").addEventListener("click", () =>
    post("/api/voice", { op: "always_listen", on: !voiceState.always_listen })
  );
  $("microphone").addEventListener("change", () =>
    post("/api/voice", { op: "microphone", name: $("microphone").value })
  );
  $("speech-model").addEventListener("change", () =>
    post("/api/option", { name: "speech_model", value: $("speech-model").value })
  );
  $("vision-mode").addEventListener("change", () => post("/api/option", { name: "vision", value: $("vision-mode").value }));
  $("discord-transcribe").addEventListener("change", () =>
    post("/api/discord", { op: "transcribe", on: $("discord-transcribe").checked }));
  for (const id of ["checklist-run", "checklist-again"]) $(id).addEventListener("click", () => post("/api/option", { name: "pre_stream_check" }));
  for (const id of ["routine-when", "routine-do"]) {
    $(id).addEventListener("change", () => $("routine-form").routineView && routineFields($("routine-form").routineView));
  }
  $("routine-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const step = { do: $("routine-do").value };
    if (!$("routine-target").hidden) step.target = $("routine-target").value;
    if (!$("routine-amount").hidden && $("routine-amount").value) step.amount = Number($("routine-amount").value);
    if (!$("routine-text").hidden) step.text = $("routine-text").value;
    const made = await post("/api/action", { type: "routine.create", when: $("routine-when").value, scene: $("routine-scene").value, steps: [step] });
    if (made) for (const id of ["routine-scene", "routine-target", "routine-amount", "routine-text"]) $(id).value = "";
  });
  $("theme-preset").addEventListener("change", () => $("theme-preset").value && post("/api/action", { type: "theme.set", preset: $("theme-preset").value }));
  $("theme-accent").addEventListener("change", () => post("/api/action", { type: "theme.set", accent: $("theme-accent").value }));
  $("selftest-run").addEventListener("click", () => post("/api/selftest", { claude: $("selftest-claude").checked }));
  $("pause-on").addEventListener("click", () => post("/api/action", { type: "pause.set", on: true }));
  $("pause-off").addEventListener("click", () => post("/api/action", { type: "pause.set", on: false }));
  $("spend-session-save").addEventListener("click", () => {
    const value = $("spend-session").value.trim();
    post("/api/costs", { session_limit: value === "" ? null : Number(value) });
  });
  $("recap-draft").addEventListener("click", () => post("/api/option", { name: "recap_draft" }));
  $("checklist-close").addEventListener("click", () => post("/api/option", { name: "checklist_clear" }));
  $("twitch-channel").addEventListener("change", () => post("/api/option", { name: "twitch_channel", value: $("twitch-channel").value }));
  $("chat-alerts").addEventListener("change", () => post("/api/option", { name: "chat_alerts", on: $("chat-alerts").checked }));
  $("restream-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/chat", { op: "restream_app", id: $("restream-id").value, secret: $("restream-secret").value })) {
      $("restream-id").value = "";
      $("restream-secret").value = "";
    }
  });
  $("restream-connect").addEventListener("click", async () => {
    try {
      const response = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "restream_connect" }) });
      const result = await response.json();
      if (response.ok && result.open) window.open(result.open, "_blank", "noopener");
      else showError(result.error || "That did not work.");
    } catch (err) {
      showError("Producer is not running. Start it again with start.bat.");
    }
  });
  $("restream-forget").addEventListener("click", () => post("/api/chat", { op: "restream_forget" }));
  $("twitch-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/chat", { op: "twitch_client_id", value: $("twitch-client-id").value })) $("twitch-client-id").value = "";
  });
  $("twitch-sign-in").addEventListener("click", () => post("/api/chat", { op: "twitch_sign_in" }));
  $("twitch-sign-out").addEventListener("click", () => post("/api/chat", { op: "twitch_sign_out" }));
  $("dota-set-up").addEventListener("click", () => post("/api/dota", { folder: $("dota-folder").value }));
  $("dota-remove").addEventListener("click", () => post("/api/dota", { remove: true }));
  $("diagnostics").addEventListener("click", async () => {
    try {
      const response = await fetch("/api/diagnostics", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const box = $("diagnostics-text");
      box.value = (await response.json()).text || "";
      box.hidden = false;
      $("diagnostics-copy").hidden = false;
    } catch (err) {
      showError("Producer is not running. Start it again with start.bat.");
    }
  });
  $("diagnostics-copy").addEventListener("click", async () => {
    const box = $("diagnostics-text");
    box.select();
    try {
      await navigator.clipboard.writeText(box.value);
    } catch (err) {
      document.execCommand("copy"); // an OBS dock may not allow the newer way
    }
    $("diagnostics-copy").textContent = "Copied";
    setTimeout(() => ($("diagnostics-copy").textContent = "Copy it"), 2000);
  });
  $("privacy-rule").addEventListener("change", () =>
    post("/api/option", { name: "scene_pictures", scene: $("privacy-rule").dataset.scene, value: $("privacy-rule").value }));
  $("vision-seconds").addEventListener("change", () =>
    post("/api/option", { name: "vision_seconds", value: Number($("vision-seconds").value) })
  );
  $("quick-commands").addEventListener("change", () => post("/api/option", { name: "quick_commands", on: $("quick-commands").checked }));
  $("brain-model").addEventListener("change", () =>
    post("/api/option", { name: "brain_model", value: $("brain-model").value })
  );
  $("notes").addEventListener("input", () => (notesDirty = true));
  $("notes-save").addEventListener("click", async () => {
    if (await post("/api/option", { name: "notes", value: $("notes").value })) notesDirty = false;
  });
  $("discord-reset").addEventListener("click", () => post("/api/discord", { op: "reset_talk_time" }));
  $("discord-noise").addEventListener("change", () => post("/api/discord", { op: "noise", level: $("discord-noise").value }));
  $("discord-add-talking").addEventListener("click", () => send({ type: "widget.create", kind: "talking", title: "Voice" }));
  $("discord-add-talktime").addEventListener("click", () => send({ type: "widget.create", kind: "talktime", title: "Talk time" }));
  $("discord-add-soundboard").addEventListener("click", () =>
    send({ type: "widget.create", kind: "counter", title: "Soundboard", feed: "soundboard" })
  );
  $("discord-token-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/discord-token", { token: $("discord-token").value })) $("discord-token").value = "";
  });
  $("update-check").addEventListener("click", () => post("/api/update", { op: "check" }));
  $("update-install").addEventListener("click", () => post("/api/update", { op: "install" }));
  $("update-back").addEventListener("click", () => {
    if (window.confirm("Put back the version you had before the last update? Producer restarts. Your widgets, settings and keys are not touched.")) {
      post("/api/update", { op: "go_back" });
    }
  });
  $("confirm-yes").addEventListener("click", () => post("/api/confirm", { id: confirmId, accept: true }));
  $("confirm-no").addEventListener("click", () => post("/api/confirm", { id: confirmId, accept: false }));
  $("obs-password-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/obs-password", { password: $("obs-password").value })) {
      $("obs-password").value = "";
    }
  });

  $("add-counter").addEventListener("submit", async (event) => {
    event.preventDefault();
    const ok = await send({
      type: "widget.create",
      kind: "counter",
      title: $("new-title").value,
      items: $("new-items").value.split(",").map((part) => part.trim()).filter(Boolean),
      slot: $("new-slot").value,
    });
    if (ok) {
      $("new-title").value = "";
      $("new-items").value = "";
    }
  });

  connect();
})();

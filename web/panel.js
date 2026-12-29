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
    head.append(el("span", "card-title"), position, toggle, remove);
    card.append(head, el("div", "items"));
    return card;
  }

  function updateCard(card, widget) {
    card.classList.toggle("is-hidden", !widget.visible);
    card.querySelector(".card-title").textContent = widget.title;
    card.querySelector(".toggle").textContent = widget.visible ? "Hide" : "Show";
    fillSlots(card.querySelector("select"), widget.slot);

    const rows = card.querySelector(".items");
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
    });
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

  function renderLog(entries) {
    $("log").replaceChildren(
      ...entries.map((entry) => {
        const row = el("li");
        const when = new Date(entry.time * 1000);
        row.append(
          el("time", "", when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }))
        );
        const text = el("span");
        if (entry.heard) text.append(el("span", "heard", "Heard: “" + entry.heard + "” — "));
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

  function render(state) {
    renderObs(state.obs, state.confirm);
    slots = state.slots;
    fillSlots($("new-slot"));
    renderWidgets(state.widgets);
    renderLog(state.log);
    $("undo").disabled = !state.undo;
    $("undo").title = state.undo ? "Undo: " + state.undo : "Nothing to undo";
  }

  function setStatus(connected) {
    $("status").textContent = connected ? "Running" : "Not connected";
    $("status").className = "status " + (connected ? "on" : "off");
  }

  function connect() {
    const ws = new WebSocket("ws://" + location.host + "/ws/panel");
    ws.onopen = () => {
      setStatus(true);
      showError("");
    };
    ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "state") render(message);
    };
    ws.onclose = () => {
      setStatus(false);
      setTimeout(connect, 2000);
    };
  }

  $("undo").addEventListener("click", () => send({ type: "undo" }));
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

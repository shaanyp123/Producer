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

  const renderers = {
    counter: {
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
        shown.set(widget.id, node);
      }
      const slot = document.querySelector('.slot[data-slot="' + widget.slot + '"]');
      if (slot && node.parentNode !== slot) slot.append(node);
      renderer.update(node, widget);
    }
    for (const [id, node] of shown) {
      if (seen.has(id)) continue;
      shown.delete(id);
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

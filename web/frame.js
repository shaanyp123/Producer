// The locked frame that custom widgets run in. Shared by the overlay and by
// the control panel's preview, so both use exactly the same restrictions.
//
// The frame has no network, no sound, no storage and no way to reach the page
// around it, the control panel or the PC. It receives its own data and nothing
// else, and the only thing it can tell the page is how big it wants to be.
(function () {
  "use strict";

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

  // Runs before the design's own code: removes every way to make sound, and
  // OBS's own controls ("obsstudio"), which a browser source can be given.
  const FRAME_SILENCE = `
    for (const name of ["AudioContext","webkitAudioContext","OfflineAudioContext","Audio","speechSynthesis","SpeechSynthesisUtterance","obsstudio"]) {
      try { Object.defineProperty(window, name, { value: undefined, writable: false, configurable: false }); } catch (e) {}
    }`;

  // Runs after the design's code: passes data in, reports the size out.
  const FRAME_BRIDGE = `
    addEventListener("message", (event) => {
      if (event.source !== parent || !event.data) return;
      if (event.data.type === "theme") {
        // The six theme colours, checked here again: only those names, only plain colour codes.
        const theme = event.data.theme || {};
        for (const name of ["--black", "--green-deep", "--green-edge", "--green", "--red", "--white"]) {
          if (/^#[0-9a-fA-F]{6}$/.test(theme[name])) document.documentElement.style.setProperty(name, theme[name]);
        }
        return;
      }
      if (event.data.type !== "data") return;
      try { if (typeof render === "function") render(event.data.data, event.data.knobs || {}); } catch (e) {}
      report();
    });
    const root = document.getElementById("root");
    function report() {
      const box = root.getBoundingClientRect();
      const panel = (root.querySelector(".box") || root.firstElementChild || root).getBoundingClientRect();
      parent.postMessage({ type: "size", width: Math.ceil(box.width), height: Math.ceil(box.height),
        panel: [Math.round(panel.left), Math.round(panel.top), Math.round(panel.width), Math.round(panel.height)] }, "*");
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

  function create(title, html) {
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts"); // scripts only: no same-origin, forms, popups or downloads
    frame.setAttribute("allow", "autoplay 'none'; microphone 'none'; camera 'none'");
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.title = title;
    frame.srcdoc = frameDocument(html);
    return frame;
  }

  window.ProducerFrame = { create };
})();

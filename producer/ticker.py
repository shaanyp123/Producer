"""A market ticker on the overlay, drawn by TradingView's free embeddable widget.

This is the ONE thing on the overlay that loads from the internet, and the streamer
approved it as an exception. Everything here exists to keep that exception small:

- TradingView's code never runs in the overlay page. It runs in a page of its own,
  served from a second local address (the next port up), and shown on the overlay
  inside a frame. To the browser that is a different website from Producer, so the
  code in it cannot read or change the overlay, and Producer's own server refuses
  any request that comes from it.
- That page may only talk to TradingView's own addresses.
- It is given the ticker symbols you named and nothing else. No account, no keys,
  no positions. TradingView sees your IP address and those symbols, as any website
  showing its widget would.
- Prices for US stocks in this widget are delayed (TradingView's exchanges require
  it); forex and crypto are live. TradingView's terms require its attribution to
  stay visible, so it is not cropped or covered.
"""

from __future__ import annotations

import html
import logging
import re
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

log = logging.getLogger("producer.ticker")

MAX_SYMBOLS = 12
SYMBOL = re.compile(r"[A-Z0-9_.!]{1,12}(?::[A-Z0-9_.!]{1,20})?")
TV = "https://*.tradingview-widget.com https://*.tradingview.com"
# The one script of our own on the ticker page. It tells the overlay whether TradingView's
# widget loaded: a yes or a no, and nothing else. It is allowed by a one-time code in the page.
REPORT = ("(function(){var done=false;function say(ok){if(done)return;done=true;parent.postMessage({type:'ticker',loaded:ok},'*');}"
          "var s=document.querySelector('script[type=module]');if(s)s.addEventListener('error',function(){say(false);});"
          "if(window.customElements&&customElements.whenDefined){customElements.whenDefined('tv-ticker-tape').then(function(){say(true);});}"
          "setTimeout(function(){say(false);},10000);})();")
CSP = (f"default-src 'none'; script-src {TV} 'nonce-NONCE'; connect-src {TV} wss://*.tradingview.com wss://*.tradingview-widget.com; "
       f"img-src {TV} data:; style-src {TV} 'unsafe-inline'; font-src {TV} data:; frame-src {TV}; worker-src blob:; "
       "form-action 'none'; base-uri 'none'")


def clean_symbols(symbols: Any) -> list[str]:
    """Ticker symbols as TradingView writes them: AAPL or NASDAQ:AAPL. Anything else is dropped."""
    if isinstance(symbols, str):
        symbols = re.split(r"[,\s]+", symbols)
    out: list[str] = []
    for symbol in symbols if isinstance(symbols, list) else []:
        symbol = str(symbol or "").strip().upper().lstrip("$")
        if SYMBOL.fullmatch(symbol) and symbol not in out:
            out.append(symbol)
    return out[:MAX_SYMBOLS]


def page(symbols: list[str], nonce: str = "") -> str:
    listed = html.escape(",".join(clean_symbols(symbols)), quote=True)
    report = f'<script nonce="{html.escape(nonce, quote=True)}">{REPORT}</script>' if nonce else ""
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>Ticker</title>'
            "<style>html,body{margin:0;background:transparent;overflow:hidden}</style>"
            '<script type="module" src="https://www.tradingview-widget.com/w/en/tv-ticker-tape.js"></script>' + report + '</head>'
            f'<body><tv-ticker-tape symbols="{listed}" theme="dark" transparent></tv-ticker-tape></body></html>')


class _Handler(BaseHTTPRequestHandler):
    server_version = "Producer"

    def do_GET(self) -> None:  # noqa: N802 (the library's name)
        parts = urllib.parse.urlsplit(self.path)
        host = (self.headers.get("Host") or "").split(":")[0]
        if parts.path != "/ticker" or host not in ("127.0.0.1", "localhost"):
            self.send_error(404)
            return
        symbols = clean_symbols(urllib.parse.parse_qs(parts.query).get("s", [""])[0])
        nonce = secrets.token_urlsafe(16)
        body = page(symbols, nonce).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP.replace("NONCE", nonce))
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


def serve(port: int) -> ThreadingHTTPServer | None:
    """Serve the ticker page on its own local address. It answers one address and nothing else."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError:
        log.warning("Couldn't open the ticker's address (port %s is in use), so the market ticker won't show.", port)
        return None
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="ticker", daemon=True).start()
    return server

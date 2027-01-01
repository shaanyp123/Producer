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
- TradingView publishes two versions of the widget; the older one is used, because the newer
  one's address refuses to load (see the script below).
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
# The one script of our own on the ticker page, allowed by a one-time code in the page. It does two jobs.
#
# 1. It puts TradingView's ticker on the page. TradingView publishes two: an older embed that works in
#    older browsers (such as the one built into OBS), and a newer "web component". The older one is
#    tried first, because it is the one seen working; if it doesn't appear, the newer one is tried.
# 2. It tells the overlay whether a ticker ended up showing, which of the two it was, and if not, why:
#    a file didn't load, the page's own safety rules blocked an address (and which), or nothing
#    happened in time. That is what the self-test shows. Nothing else leaves this page.
OLDER = "https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js"
NEWER = "https://www.tradingview-widget.com/w/en/tv-ticker-tape.js"
REPORT = """(function(){
var done=false,blocked=[],errs=0,firstWhy='';
function say(ok,why){if(done)return;done=true;parent.postMessage({type:'ticker',loaded:ok,why:why,blocked:blocked.slice(0,5),errors:errs},'*');}
document.addEventListener('securitypolicyviolation',function(e){try{var u=String(e.blockedURI||'');var h=u.indexOf('//')>=0?u.split('/')[2]:u;
blocked.push(String(e.violatedDirective||'').split(' ')[0]+' '+h);}catch(x){}});
window.addEventListener('error',function(){errs++;},true);
function newer(why){
if(done||firstWhy)return;firstWhy=why;
var old=document.querySelector('.tradingview-widget-container');if(old)old.remove();
var el=document.querySelector('tv-ticker-tape');if(el)el.style.display='';
var m=document.createElement('script');m.type='module';m.src='NEWER';
m.onerror=function(){say(false,firstWhy+'+newer_file_did_not_load');};
document.head.appendChild(m);
if(window.customElements&&customElements.whenDefined){customElements.whenDefined('tv-ticker-tape').then(function(){say(true,'newer');});}
setTimeout(function(){say(false,firstWhy+'+newer_timeout');},6000);}
function older(){
var el=document.querySelector('tv-ticker-tape');
var symbols=((el&&el.getAttribute('symbols'))||'').split(',').filter(function(x){return x;});
var box=document.createElement('div');box.className='tradingview-widget-container';
var inner=document.createElement('div');inner.className='tradingview-widget-container__widget';box.appendChild(inner);
var s=document.createElement('script');s.src='OLDER';s.async=true;
s.text=JSON.stringify({symbols:symbols.map(function(x){return {proName:x,title:x.split(':').pop()};}),showSymbolLogo:true,isTransparent:true,displayMode:'regular',colorTheme:'dark',locale:'en'});
s.onerror=function(){newer('older_file_did_not_load');};
box.appendChild(s);document.body.appendChild(box);
var tries=0,t=setInterval(function(){tries++;if(done||firstWhy){clearInterval(t);return;}
if(box.querySelector('iframe')){clearInterval(t);say(true,'older');}else if(tries>32){clearInterval(t);newer('older_timeout');}},250);}
if(document.body)older();else document.addEventListener('DOMContentLoaded',older);
})();""".replace("OLDER", OLDER).replace("NEWER", NEWER)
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
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>Ticker</title>'
            "<style>html,body{margin:0;background:transparent;overflow:hidden}</style></head>"
            f'<body><tv-ticker-tape symbols="{listed}" style="display:none"></tv-ticker-tape>'
            f'<script nonce="{html.escape(nonce, quote=True)}">{REPORT}</script></body></html>')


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

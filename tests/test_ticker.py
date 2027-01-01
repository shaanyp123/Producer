"""The market ticker: the one thing on the overlay that loads from the internet, kept in a box."""
import asyncio
import urllib.error
import urllib.request

import pytest

from producer.brain import tool_to_action
from producer.core import Core
from producer.obs import ObsClient
from producer.state import ActionError, Store
from producer.ticker import CSP, clean_symbols, page, serve


def test_only_real_looking_symbols_get_through():
    assert clean_symbols(["spy", " $nvda ", "NASDAQ:TSLA", "BTCUSD", "BRK.B", "spy"]) == ["SPY", "NVDA", "NASDAQ:TSLA", "BTCUSD", "BRK.B"]
    assert clean_symbols("aapl, msft  amd") == ["AAPL", "MSFT", "AMD"]
    for bad in (['"><script>alert(1)</script>'], ["A B"], ["javascript:alert(1)x" * 3], ["a" * 40], [None], None, 7, [""], ["NASDAQ:AAPL:X"], ["<b>"]):
        assert clean_symbols(bad) == [], bad
    assert len(clean_symbols([f"S{n}" for n in range(40)])) == 12


def test_the_page_holds_only_the_symbols_and_tradingviews_documented_widget():
    text = page(["SPY", '"><script>alert(1)</script>', "NASDAQ:TSLA"], nonce="abc123")
    assert '<tv-ticker-tape symbols="SPY,NASDAQ:TSLA"' in text and "alert" not in text
    assert text.count("<script") == 1 and '<script nonce="abc123">' in text          # one script: our own, allowed by its one-time code
    assert "https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js" in text      # TradingView's older embed, tried first
    assert "https://www.tradingview-widget.com/w/en/tv-ticker-tape.js" in text                      # and its newer one, as the fallback
    assert "type:'ticker',loaded:ok" in text and "http://" not in text


def test_the_ticker_page_is_served_alone_and_may_only_talk_to_tradingview():
    server = serve(0)
    port = server.server_address[1]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ticker?s=spy,%22%3E%3Cscript%3E,nvda") as answer:
            body, headers = answer.read().decode(), answer.headers
        assert 'symbols="SPY,NVDA"' in body
        policy = headers["Content-Security-Policy"]
        nonce = body.split('<script nonce="')[1].split('"')[0]
        assert policy == CSP.replace("NONCE", nonce) and len(nonce) >= 16 and "default-src 'none'" in policy and "127.0.0.1" not in policy and "'self'" not in policy
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ticker?s=spy") as again:
            assert nonce not in again.read().decode()                 # a fresh one-time code every time
        for directive in policy.split("; "):
            for source in directive.split()[1:]:
                assert source in ("'none'", "'unsafe-inline'", "data:", "blob:", f"'nonce-{nonce}'") or source.endswith((".tradingview.com", ".tradingview-widget.com")), source
        assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
        for path in ("/", "/panel", "/api/action", "/ticker/../panel", "/overlay"):
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(f"http://127.0.0.1:{port}{path}")
            assert err.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/ticker", data=b"{}", method="POST"))
        assert err.value.code == 501                                   # it only answers GET
        request = urllib.request.Request(f"http://127.0.0.1:{port}/ticker", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(request)
    finally:
        server.shutdown()


def test_the_ticker_pages_address_cannot_give_producer_orders(tmp_path):
    from test_server import PORT, client
    c = client(tmp_path)
    from_ticker = {"Origin": f"http://127.0.0.1:{PORT + 1}"}
    assert c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "PWNED"}, headers=from_ticker).status_code == 403
    assert c.post("/api/option", json={"name": "twitch_channel", "value": "x"}, headers=from_ticker).status_code == 403
    with pytest.raises(Exception):
        with c.websocket_connect("/ws/panel", headers={"Host": f"127.0.0.1:{PORT}", **from_ticker}):
            pass
    overlay = c.get("/overlay").headers["Content-Security-Policy"]
    assert f"frame-src http://127.0.0.1:{PORT + 1};" in overlay                 # the overlay may frame that one address...
    for path in ("/panel", "/"):
        assert "frame-src 'none'" in c.get(path, follow_redirects=True).headers["Content-Security-Policy"]   # ...the control panel nothing at all


def test_asking_for_a_ticker_makes_one_and_asking_again_changes_it():
    async def go():
        core = Core(Store(), ObsClient(port=1))
        did = await core.run(tool_to_action("market_ticker", {"symbols": ["spy", "nvda"]}))
        assert did == "Added ticker “Market ticker”"
        widget = next(w for w in core.store.widgets.values() if w["kind"] == "ticker")
        assert widget["symbols"] == ["SPY", "NVDA"] and widget["slot"] == "bottom-center"
        assert "now showing SPY, TSLA" in await core.run(tool_to_action("market_ticker", {"symbols": ["SPY", "tsla"]}))
        assert len([w for w in core.store.widgets.values() if w["kind"] == "ticker"]) == 1
        with pytest.raises(ActionError, match="which tickers"):
            await core.run(tool_to_action("market_ticker", {"symbols": ["not a symbol!!"]}))
        assert core.store.overlay_view()["widgets"][0]["symbols"] == ["SPY", "TSLA"]
        await core.run({"type": "undo"})
        assert widget["symbols"] == ["SPY", "NVDA"] or next(w for w in core.store.widgets.values() if w["kind"] == "ticker")["symbols"] == ["SPY", "NVDA"]
    asyncio.run(go())

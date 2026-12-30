# 11 — Market data, trade journaling and finance stream overlays

Research date: 30 Dec 2026. "Verified" means I opened the page myself. Star counts are as shown on the repo page; most repo pages did not show a last-commit date, and I say so rather than guess. Nothing here is legal advice; where I quote terms, I quote what the page says.

## Headline findings (read these first)

1. **Robinhood now has an official route, but it is not read-only and its terms forbid publishing quotes.** The official "Robinhood Trading MCP" (`https://agent.robinhood.com/mcp/trading`) has real-time stock and option quote tools. Connecting to it gives the connected program read access to every account, balance, position and order history, and write access to a dedicated "Agentic/MCP" account that must be opened. There is no quotes-only or read-only scope (the only published OAuth scope is `internal`). Separately, Robinhood's Customer Agreement (revised 18 Dec 2026), Market Data Addendum section 2, says you "must not provide, retransmit, redistribute or publish any Market Data to any other person or entity." That applies whichever route is used, official or unofficial.
2. **No free or cheap provider licenses real-time stock plus options quotes for display to the public.** Every retail plan I opened (Alpaca, Finnhub, Twelve Data, Tiingo, marketdata.app, Massive/Polygon, tastytrade, Tradier, Public.com, Yahoo via yfinance) is personal/internal use. The cheapest published plan with a display licence that includes options is marketdata.app Commercial at $333/month rising to $999. The one free thing explicitly allowed on video broadcasts is TradingView's own widgets and charts, with attribution visible, stocks delayed, no options.
3. **The journals agree on one data model: a position with a list of entry and exit fills.** Producer's current trade (one entry, one exit, one quantity) cannot express "sold half". Moving to fills fixes partial closes, scale-ins, and gives correct percent, win rate, expectancy and R.
4. **For the results curve, a hand-drawn SVG line or uPlot (MIT, about 48 KB) fits better than lightweight-charts**, which requires TradingView attribution on screen/app.

---

## A. Top picks

### A1. Robinhood Trading MCP (official) — https://robinhood.com/us/en/support/articles/trading-with-your-agent/ and https://robinhood.com/us/en/support/articles/onboarding-an-external-agent/ — verified
- **What it is:** Robinhood's hosted Model Context Protocol server for AI agents. Public beta; secondary sources give the launch date as 27 May 2026 (equities first); a Robinhood newsroom post dated 17 Dec 2026 says equities, options and crypto are now tradable through it.
- **How it works:** One URL, `https://agent.robinhood.com/mcp/trading`, HTTP transport. Standard MCP OAuth discovery: an unauthenticated request gets HTTP 401, the client discovers the authorization server and the user signs in. The protected-resource metadata I fetched lists one scope: `internal`. Robinhood's engineering post ("The Day We Let Agents Trade") says the gateway checks the token signature, expiry, an agent identifier and that the client is registered as an agent-access client; every tool declares whether it writes; write calls are authorised live every time; a cost-weighted token-bucket rate limit applies (reading a quote costs less than changing an order); orders carry an idempotency key; operators have kill switches.
- **Tools relevant to a ticker (names from the help page):** `get_equity_quotes` (real-time, up to 20 symbols), `get_option_quotes` (real-time), `get_option_chains`, `get_option_instruments`, `get_option_historicals`, `get_index_quotes`, `get_equity_historicals`, `get_earnings_calendar` (window up to 31 days), `get_earnings_results`, `search`, plus alert tools (`create_alert`, `get_alerts`...). The same server also exposes `get_accounts`, `get_portfolio` (total value, buying power), `get_equity_positions`, `get_option_positions`, `get_realized_pnl`, banking and credit-card tools, and write tools (`place_equity_order`, `place_option_order`, `exercise_option`, `cancel_*`, watchlist edits).
- **Access granted on connect (quoted from the onboarding page):** read access to "All your Robinhood accounts, including your account numbers", "All details about your positions and balances", "All details about your transactions, including order history". Trades can only be placed in the dedicated MCP account ("you must open a dedicated Robinhood MCP account"). "Trade approvals" can be switched on so the agent can only propose orders.
- **Terms (Customer Agreement, revised 18 Dec 2026, which I extracted and read):** section 29.7(d) API/MCP use is "solely for your own personal use"; 29.7(g) Robinhood may "terminate your account or disable your API/MCP connectivity for any reason, including ... excessive market data usage"; Market Data Addendum section 2: personal, non-business use, and "you must not provide, retransmit, redistribute or publish any Market Data to any other person or entity."
- **Lesson for Producer:** This is the honest answer to the owner's "check what Robinhood officially offers" request. It conflicts with three of the owner's limits as written: it is not the read-only access they asked for (write tools exist on the token), the token can read balances/positions/account numbers, and showing its quotes on stream is "publishing" under the addendum. If the owner still wants it for **private** use (control panel only), the safe pattern is: Producer's Python code is the MCP client, with a hard-coded allowlist of four or five quote tools; the brain (Claude) never sees the MCP server or any of its tools; only `{symbol, price, bid, ask}` leaves the client module; trade approvals ON and the MCP account left unfunded.
- **Use as:** (d) reference, or (c) private-only data source if the owner explicitly accepts the above.
- **Caveats / unverified:** I could not confirm whether an arbitrary local program (not Claude Desktop/Code, Cursor, Codex, ChatGPT) can register as a client; whether the MCP account can stay unfunded; the complete scope list. `docs.robinhood.com` rendered as an empty page for my fetcher, so the crypto API facts below come from Robinhood's support article instead.

### A2. Robinhood Crypto Trading API (official) — https://robinhood.com/us/en/support/articles/crypto-api/ — verified
- Crypto only. API key created in account settings; when creating it you "Select the specific API actions you want to enable", so a key limited to read actions (quotes, products) is possible. No stocks or options. Useful only if a crypto ticker is wanted. Same Market Data Addendum applies.

### A3. TradingView widgets + Terms of Use — https://www.tradingview.com/widget-docs/ and https://www.tradingview.com/policies/ — verified
- **What:** Free embeddable iframes (ticker tape, single ticker, mini chart, symbol overview) hosted by TradingView.
- **Terms I read (section 4 of the policies page):** permits "the display of TradingView charts during video broadcasts"; attribution must be "clearly visible at all times"; widget attribution "should remain as was originally designed"; if not visible, the video must say e.g. "Charts by TradingView". Widget FAQ: stock data in widgets is delayed, forex and crypto real-time, "Widgets can only display data provided by TradingView", options not covered.
- **Lesson:** The only free, explicitly broadcast-permitted price display found. Producer could offer a "market ticker" widget kind that is simply a TradingView ticker-tape iframe for the tickers the owner names, shown only on the Display scene. It will not match the green/black style beyond the widget's own dark theme and colour options, and it needs network access, so it must live outside the sandboxed custom-widget frame as a built-in widget.
- **Use as:** (a) embedded hosted widget. **Caveats:** delayed stocks, no options, TradingView branding stays on screen.

### A4. Tradr — https://github.com/madmatt112/tradr — 16 stars / Apache-2.0 / TypeScript, React, PostgreSQL / last-commit date not shown (353 commits) — verified, docs at docs.tradr.cloud read
- **What:** Self-hosted journal for options and equities traders. Small project, but the best-documented model and the licence is permissive.
- **How it works (from its schema and metrics glossary):**
  - `positions`: symbol, side, asset_type, status (`draft` → open → closed), target_price, stop_loss, opened_at, closed_at, group_id (multi-leg strategy group), notes.
  - `fills`: position_id, type (entry/exit), price, quantity, fees, filled_at, notes.
  - Options use OCC-style symbols, whole contracts only, contract size 100.
  - Average entry/exit = quantity-weighted across fills. Scale-in = another entry fill. Partial close = an exit fill; "Realized P&L does not wait for the close"; you cannot exit more than is open; the position closes automatically when exits equal entries.
  - Gross P&L = (avg exit − avg entry) × quantity exited × direction (+1 long, −1 short) × contract size.
  - Return % = net P&L ÷ (avg entry × quantity exited × contract size + allocated entry fees) × 100.
  - R multiple = (avg exit − avg entry) × direction ÷ |avg entry − stop|.
  - Win rate = wins ÷ (wins + losses); breakevens excluded. Profit factor = sum of wins ÷ |sum of losses|. Expectancy = total net P&L ÷ closed positions (breakevens count).
  - Equity curve = running total of net P&L, starts at zero, not at the account balance.
- **Lesson:** Adopt this model almost as is (see D, question 3). The "starts at zero, no balance" equity curve is exactly what the owner's no-balances rule needs.
- **Use as:** (b) pattern to re-implement in `producer/state.py`. **Caveats:** tiny project; "Tradr" name is trademarked; do not copy code wholesale without keeping the Apache notice.

### A5. LuxAlgo trade-journal — https://github.com/LuxAlgo/trade-journal — 732 stars / MIT / TypeScript, Next.js 15, SQLite (Drizzle) / date not shown — verified
- **How it works:** Everything starts as raw executions; a "round-trip engine" in a pure domain package (`journal-core`) turns fills into trades by FIFO, LIFO or weighted average; handles partial fills, scale-ins, flips; annotations survive a rebuild. Metrics: net/gross P&L, win rate and day-win rate, profit factor, expectancy, R multiples, streaks, drawdown and recovery, breakdowns by symbol/tag/mistake/time of day/weekday. Options that expire while held are closed at 0 at 4 pm New York on expiry. AI reflection uses the user's own Anthropic/OpenAI key for session recaps and "ask your journal" over aggregates. Voice notes use the browser's speech recognition, for journal text only, not for creating trades.
- **Lesson:** (1) keep the P&L maths in one pure module with its own tests; (2) "expired worthless → close at 0" as a Suggest-level prompt in the panel after expiry day ("NVDA 450C 1/17 expired. Close at 0?"); (3) day-win rate, streaks and weekday/time-of-day breakdowns for the private recap; (4) session recap from aggregates only.
- **Use as:** (b). **Caveats:** README says schema may still change before 1.0.

### A6. w4jnl/trading-journal — https://github.com/w4jnl/trading-journal — 0 stars / Apache-2.0 / Go + SQLite + HTMX / date not shown (833 commits) — verified
- **How it works:** FIFO builder for partial closes, scale-ins, flips. A **day plan** (bias, levels, a cap on decisions, a stop time, max loss) and a **guardrail** that re-reads the day as fills arrive and nudges once, quoting the trader's own earlier lesson. Rule checks: re-entry after a loss, sizing up, stop run through, winner cut short (thresholds not published). AI "suggests and never decides"; the model receives only the app's own measurements, not raw account data.
- **Lesson:** A private "session guardrail" in the control panel fits Producer's rules (tips are text only, panel only): "third trade after two losses", "past your usual stop time", each quoting what the owner previously told Producer. Also the principle of sending Claude only derived numbers.
- **Use as:** (b). **Caveats:** unknown single-author project.

### A7. polishquant/pq-journal — https://github.com/polishquant/pq-journal — 28 stars / MIT / React 19, Vite, Supabase, lightweight-charts / date not shown — verified
- **How it works:** Partial close is a tick-box plus "percent closed". R = P&L ÷ risk entered; trades with no risk are left out of R stats. Performance is time-weighted: daily return = day's P&L ÷ capital at start of day, compounded; ratios greyed out under 60 days of history. "Growth of 1 unit" chart vs S&P 500 and BTC.
- **Lesson:** "Percent closed" is the natural spoken form ("sold half", "trimmed a third"). Hide statistics until there are enough samples. Its true time-weighted curve needs account capital, which the owner forbids, so Producer should not copy that part.
- **Use as:** (b).

### A8. Alpaca Market Data (free "Basic" plan) + alpaca-mcp-server — https://docs.alpaca.markets/docs/about-market-data-api and https://github.com/alpacahq/alpaca-mcp-server (about 1.2k stars / MIT / date not shown) — verified
- **Facts from the docs page:** Free plan: equities real-time from the IEX exchange only, 30 websocket symbols, 200 REST calls/min; options via an "Indicative Pricing Feed", 200 option websocket quotes; history limited to data older than 15 minutes. $99/month plan adds full SIP and OPRA.
- **Terms:** Alpaca's Master Market Data Services User Agreement (updated 19 Oct 2026, via search summary, not read in full): individuals may use data only for personal, non-commercial purposes; redistribution (including via a website or app) is off unless expressly allowed; AI/algorithmic use is "Non-Display Use".
- **MCP server design:** 72 tools including order placement; `ALPACA_TOOLSETS` env var filters tool groups (`stock-data`, `options-data`, `news`...), but there is no read-only switch and some "account"/"watchlists" toolsets include writes.
- **Lesson:** Best free source for a **private** real-time-ish ticker with option quotes (API key only, no password, no funded account needed for data). Not licensed for the public overlay. The MCP server shows why Producer should call the data API directly from code rather than give the brain a finance MCP: toolset filters are not a safety boundary.
- **Use as:** (a) `alpaca-py` or plain HTTPS/websocket, private only.

### A9. tastytrade Open API + tastyware/tastytrade — https://developer.tastytrade.com/docs/guides/stream-market-data and https://github.com/tastyware/tastytrade (264 stars / MIT) — verified
- **How it works:** `GET /api-quote-tokens` with an OAuth access token returns a quote token (valid 24 h) and a `dxlink-url`. Websocket handshake: SETUP → AUTH → CHANNEL_REQUEST (service FEED) → FEED_SETUP (choose fields, COMPACT format) → FEED_SUBSCRIPTION; send KEEPALIVE every ~30 s (closed after 60 s silence). Events: Quote, Trade, Summary, Greeks, TimeAndSale, Profile, Candle. Use each instrument's `streamer-symbol` (e.g. `.SPY260821C360`), never build it by hand. Account must be fully onboarded. OAuth scopes seen in the official JS SDK: `read`, `trade` (so a read-only grant appears possible; unverified in the docs).
- **Terms (Open API Terms, which I extracted and read):** licence is personal; clause 2(11): "you are prohibited from distributing or making public all or any portion of Data in any way, including via any application, third party platform or service or any website."
- **Lesson:** Technically the best free streaming option quotes with Greeks, and it has a `read` scope, but the owner's rule is Robinhood-only for brokerage connections and the terms forbid making data public. Reference for how a streaming client should be built (token → websocket → keepalive → resubscribe).
- **Use as:** (d).

### A10. occ-symbol — https://pypi.org/project/occ-symbol/ (repo: github.com/chiefsmurph/occ-symbol, repo page not opened) — MIT / Python ≥3.8 / v0.1.1 released 2 Sep 2026 — PyPI page verified
- **How it works:** stdlib-only. `parse_occ_symbol`, `format_occ_symbol`, `is_occ_symbol`; `OccParts(underlying, expiration 'YYYY-MM-DD', right 'call'|'put', strike float)`. Format: root + YYMMDD (year read as 20YY) + C/P + strike × 1000 zero-padded to 8 digits (500 → `00500000`).
- **Lesson:** Store every option trade with a canonical OCC symbol as its identity, so "the NVDA 450 calls" resolves to exactly one position and any future quote lookup has the right key. The format is 15 lines of code; re-implementing it avoids a new install (the owner must approve installs).
- **Use as:** (b) or (a).

### A11. uPlot — https://github.com/leeoniya/uPlot — 10.8k stars / MIT / JS — verified
- About 48 KB minified, Canvas 2D, line and area styles, spline/stepped paths, deliberately no animations. Author's benchmark: streaming 3,600 points at 60 fps uses ~10% CPU vs ~40% for Chart.js and ~70% for ECharts.
- **Lesson:** If the results curve needs axes/labels, this is the small one. See D question 4 for why plain SVG is the first choice.
- **Use as:** (a) vendored single file, only if needed.

### A12. TradingView lightweight-charts — https://github.com/tradingview/lightweight-charts — 18.6k stars / Apache-2.0 / v5.4 docs — verified
- Series types include Area, Baseline, Line, Histogram, Candlestick. Licence "requires specifying TradingView as the product creator": add the NOTICE attribution and a link to tradingview.com; an `attributionLogo` chart option can satisfy it on the chart.
- **Lesson:** The **Baseline** series idea (green above zero, red below) is the right look for a results curve. But the attribution requirement means a TradingView logo/link on the overlay or in the app, and its strengths (pan/zoom, time axis, candles) are not needed for a 10 to 50 point curve.
- **Use as:** (d) for the curve; (a) only if Producer later draws real price charts. Transparent background: I did not find it on the page I opened (from prior knowledge it is done via `layout.background` with a transparent colour; unverified here).

### A13. desvon7/live-market-ticker — https://github.com/desvon7/live-market-ticker — 0 stars / no licence shown / TypeScript, Supabase Edge Functions — verified
- **What:** A broadcast-style stock ticker bar for OBS with a private dashboard; the closest existing thing to Producer's planned ticker.
- **How it works:** Overlay page (transparent 1920×1080) ↔ websocket relay ↔ one Finnhub websocket. Quotes batched every 400 ms. Prices older than 15 minutes are dimmed. "Live trades" label shown only if a trade arrived in the last minute. Unknown symbols show initials, never a guessed logo. Overlay key can only display; a separate dashboard key can change config. A 45-second lease stops two copies of the overlay opening two feeds. "Reconnecting" appears only if a hand-over takes more than 4 seconds. Config polled every 5 s and symbols resubscribed without reloading OBS. README tells the user to turn OFF "Shutdown source when not visible" and to confirm that their Finnhub plan allows display on a public stream. README states Finnhub free covers US trades over websocket for up to 50 symbols (Finnhub's own docs pages did not render for me, so that figure is second-hand).
- **Lesson:** Staleness dimming, honest "live/delayed/closed" labelling, never inventing a value, batching updates, resubscribe on config change. All apply to a Producer ticker whatever the data source.
- **Use as:** (b). **Caveats:** no licence file, so ideas only.

### A14. kevin1chun/robinhood-for-agents — https://github.com/kevin1chun/robinhood-for-agents — 76 stars / MIT / TypeScript (Bun) — verified
- **What:** A local MCP server with two modes: "standard" relays to Robinhood's official Trading MCP (stores the credential in an AES-256-GCM encrypted file); "web" uses the private web API with a captured browser session (unofficial; README says Robinhood "does not sanction it for agents").
- **Lesson:** Confirms a custom local program can sit in front of the official MCP (so Producer's Python could, too). Its own warnings are the useful part: encryption does not protect against an agent with shell access; refresh tokens are single-use, so run one process per token file; fund transfers and bulk cancel deliberately left out.
- **Use as:** (d).

---

## B. Also worth knowing

**Unofficial Robinhood libraries (all log in as you; none recommended)**
- **robin_stocks** — https://github.com/jmfernandes/robin_stocks — 2.1k stars / MIT / Python; last code commit 18 May 2025 (v3.4.0, "handle RH's new flow"), README-only commits Feb 2026; 295 open issues. I read `authentication.py`: OAuth password grant with a client_id copied from Robinhood's app, a random device token per login, `scope='internal'`, token valid 24 h by default, tokens (access, refresh, device) stored unencrypted with Python pickle at `~/.tokens/robinhood.pickle`; the verification step polls Robinhood's internal "pathfinder" endpoints for app-push, SMS or email approval for up to 120 s. Issue titles include "Robinhood Programmatic Login Unavailable" (26 Dec 2025), "No longer getting login verification request message in app" (May 2025, 24 comments), "400 Error while hitting /oauth2/token". Reads quotes, option market data with Greeks, positions, everything; can also trade.
- **pyrh** — https://github.com/robinhood-unofficial/pyrh — 1.8k stars / MIT; README says "maintenance mode"; email + password login.
- **pyhood** — https://github.com/jamestford/pyhood — 28 stars / MIT; password typed into a local window, approve in the phone app, refresh token saved at `~/.pyhood/session.json`; its docs state "Robinhood does not publish official API documentation for stocks/options" and that endpoints "may change without notice". Unofficial option quotes come from `/marketdata/options/`, about 17 instruments per request.
- **verygoodplugins/robinhood-mcp** — https://github.com/verygoodplugins/robinhood-mcp — 43 stars / MIT; "read-only" MCP built on robin_stocks; needs `ROBINHOOD_USERNAME`, `ROBINHOOD_PASSWORD`, optional TOTP secret in env; read-only only because no order tools are defined, the stored session can still do anything; exposes portfolio and positions tools.
- **open-stocks-mcp** — https://github.com/Open-Agent-Tools/open-stocks-mcp — 9 stars / Apache-2.0; Robinhood (password + MFA) and Schwab; includes order tools; has a circuit breaker (opens after 5 failures, 60 s cool-down) and a 30 s per-tool timeout, both good patterns.
- **zaydiscold/robinhood-cli-mcp-api** — https://github.com/zaydiscold/robinhood-cli-mcp-api — 12 stars / MIT; reuses the signed-in browser session; writes "gated".
- **robinhood-node**: not opened; unverified.

**Data providers and their terms (details in the table in D)**
- **Finnhub** — terms verified: all listed plans "strictly for personal use"; must not "redistribute or share access to data or derived results". Python client https://github.com/Finnhub-Stock-API/finnhub-python (1.1k stars / Apache-2.0) has `quote`, `earnings_calendar`, `market_status`, `market_holiday`, `company_news`, `general_news`.
- **Twelve Data** — pricing page verified: free = 8 credits/min, 800/day, "internal, non-display use only"; data shown to the public needs a business plan (a secondary source says from $149/month).
- **Tiingo** — verified: free and $30 plans "Internal Use Only", "may not display or share the data".
- **marketdata.app** — verified: free = 100 credits/day, 24 h delayed; $12 to $30/month for 15-min or real-time options, all "Internal Use" only; Commercial plan with display licence from $333/month.
- **Massive (Polygon.io, renamed 30 Oct 2025)** — pricing page verified in part: plans marked "Individual use only"; secondary source says display rights start at $2,499/month. MCP server https://github.com/massive-com/mcp_massive (405 stars / MIT): three tools only (`search_endpoints`, `call_api`, `query_data` over in-memory SQLite) instead of one tool per endpoint, a neat way to keep tool lists small.
- **Tradier** — docs verified: "Tradier is a brokerage, not a market data vendor"; "We do not offer data-only or read-only market data accounts"; sandbox is 15-min delayed. Also a brokerage, so outside the owner's rule.
- **Public.com API** — FAQ and June 2026 terms verified: currently free of charge, 10 requests/s, secret key → bearer token, no read-only keys mentioned ("anyone holding it can view the account and place trades"); data for personal applications only. A brokerage, so outside the owner's rule.
- **Schwab Trader API** (schwab-py: https://github.com/alexgolec/schwab-py, 509 stars / MIT): app approval takes days; quotes, chains, streaming. Developer page returned 403 to me. Brokerage; outside the rule.
- **yfinance** — https://github.com/ranaroussi/yfinance — 26.3k stars / Apache-2.0; README: "the Yahoo! finance API is intended for personal use only"; has WebSocket/AsyncWebSocket classes. **yahooquery** — https://github.com/dpguthrie/yahooquery — 944 stars / MIT. Both scrape unofficial Yahoo endpoints.
- **Alpha Vantage** — verified: free = 25 requests/day; real-time options "for personal use" on paid plans. MCP: https://github.com/alphavantage/alpha_vantage_mcp (235 stars / MIT), hosted at mcp.alphavantage.co, data-only.
- **Financial Datasets MCP** — https://github.com/financial-datasets/mcp-server — 2.3k stars / MIT; 10 `get_*` tools (statements, prices, news, crypto); no options.
- **IEX / exchange rules (secondary: marketdata.app licensing article and IEX fee filings):** historical data (older than one trading day) can be shown publicly with no exchange licence; 15-min delayed UTP data needs a $250/month display licence; IEX real-time TOPS is $500/month and displayable; real-time consolidated redistribution is five figures. **OPRA** (options): fee schedule excerpt says a redistribution fee ($1,500/month; $650 query-only) applies "whether on a current or delayed basis". So delayed option quotes are not a free loophole.
- **Databento** — Standard plan $199/month; display terms for the "Mini" equities bundle not clear on the page.
- **Cboe delayed quotes** — free to view on cboe.com; I found no grant of redistribution rights.
- **CoinGecko** (crypto): free Demo plan requires attribution; public-product display is listed under an Enterprise data licence (search summary, not read in full).
- **FRED** — terms verified: free key; must show "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis."; third-party series need the owner's permission beyond personal use.
- **OpenBB** — https://github.com/OpenBB-finance/OpenBB — 77.2k stars / README says Apache-2.0; "connect once, consume everywhere" layer over many providers, exposes Python, REST (FastAPI on 127.0.0.1:6900) and MCP. Heavy install; the provider-plug idea (one `get_quote(symbol)` interface, swappable source) is the part to copy.
- **ccxt** — https://github.com/ccxt/ccxt — 45.4k stars / MIT; unified crypto exchange REST + websocket; only relevant if crypto tickers are wanted.

**Journals / portfolio trackers**
- **TradeNote** — https://github.com/Eleven-Trading/TradeNote — ~1.0k stars / **GPL-3.0** / JS + MongoDB; import-from-broker journal; ideas only, no code.
- **Deltalytix** — https://github.com/hugodemenez/deltalytix — 167 stars / **CC BY-NC 4.0** / Next.js; futures and prop-firm focus; AI maps arbitrary CSV columns; calendar with daily stats; AI weekly recap. Ideas only.
- **Paulyang5049/trading-journal** — 0 stars / MIT; adds emotion, confidence and discipline scores, mistake tags, planned vs actual R.
- **Ghostfolio** — https://github.com/ghostfolio/ghostfolio — 9.9k stars / **AGPL-3.0**; activity types BUY, SELL, DIVIDEND, FEE, INTEREST, LIABILITY; its MCP has a "Restricted view" permission that reads the portfolio without monetary values. That is the percentages-only idea applied to AI access.
- **Wealthfolio** — https://github.com/afadil/wealthfolio — 10.1k stars / **AGPL-3.0** / Tauri + Rust + SQLite; local-first; addon permission system with user consent.
- **rotki** — https://github.com/rotki/rotki — 4.1k stars / **AGPL-3.0**; "Your privacy level controls which identifiers reach the assistant."
- **Portfolio Performance** — https://github.com/portfolio-performance/portfolio — 4.2k stars / EPL-1.0 / Java desktop; long-term investing, not trade journaling.
- **Maybe** — https://github.com/maybe-finance/maybe — 54.1k stars / AGPL-3.0; **archived 27 Jul 2025**.
- Found by search, pages not opened (unverified): jjournal (jeppo7712), Rand0x/Trading-Journal-Server, Tradenza (AGPL-3.0), gillani-hello/ai-trading-journal.

**Options maths, parsing, calendars**
- **py_vollib** — https://github.com/vollib/py_vollib — 459 stars / MIT; Black-Scholes prices, implied volatility, Greeks; v1.0.7 lists Python 3.9 to 3.12; pure-Python dependencies. Only needed if Producer ever shows Greeks. QuantLib and optlib: not opened; far heavier than needed.
- **text2num** — https://github.com/allo-media/text2num — 121 stars / MIT; `alpha2digit` turns number words inside a sentence into digits ("one hundred twenty five point four zero" → 125.40); Windows wheels for Python 3.12 listed.
- **dateparser** — https://github.com/scrapinghub/dateparser — ~2.9k stars / BSD-3; `PREFER_DATES_FROM: 'future'` resolves "March"/"the 17th" to the next occurrence; pass `languages=['en']` because auto-detection is slow and error-prone on short text.
- **exchange_calendars** — https://github.com/gerrymanoim/exchange_calendars — 711 stars / Apache-2.0; `get_calendar("XNYS")`, sessions, trading-minute checks, `ecal` command. **pandas_market_calendars** — https://github.com/rsheftel/pandas_market_calendars — ~1.0k stars / MIT; `schedule()` with early closes; mirrors exchange_calendars. Both pull in pandas.
- Price-alert scripts seen in search only (unverified): sadsfae/pricewatch (Finnhub, level and volatility alerts with a sound), s1de-walker/price_alert (Windows desktop pop-up via plyer), ndrewGele/yf_alerts.

---

## C. Looked at and rejected

- **Gami13/StockTicker** — https://github.com/Gami13/StockTicker — scrapes Bing search results with headless Chrome every 5 s; fragile and against the spirit of every terms page.
- **facebook/duckling** — https://github.com/facebook/duckling — Haskell HTTP server for parsing numbers, money and times; far too heavy for a non-programmer's Windows PC when Claude already does the extraction.
- **tedchou12/webull** — https://github.com/tedchou12/webull — 640 stars / MIT; unofficial, 81 open issues, login workarounds; and not Robinhood.
- **Unofficial Robinhood libraries as the ticker source** (robin_stocks, pyrh, pyhood, robinhood-mcp) — password login, full-account token on disk, breakage history, owner's rule says stop.
- **Generic finance MCP servers given to the brain** (Alpaca, tastytrade, Robinhood) — they mix read and write tools; tool filters are not a safety boundary. tastytrade's own MCP disclosure (Sept 2026) says it is for placing orders "in plain language".
- **Maybe** — archived. **Portfolio Performance** — Java, long-term investing. **TradeNote / Deltalytix / Ghostfolio / Wealthfolio / rotki as dependencies** — copyleft or non-commercial licences; ideas only.
- **investpy, pandas-datareader, Stooq, Nasdaq Data Link, IBKR market data, FMP pricing** — not verified this session (IBKR and FMP pages returned 403; the others I did not reach). IBKR and FMP are both personal-use/paid-display according to secondary sources. Do not treat as researched.
- **MaxTMcCoy/CryptoTickerWidget, imaarov/crypto-chart-obs-plugin, joeansteinbock/crypto-price-tracker** — seen in search only; tiny or stale.
- **A dedicated open-source "trading P&L overlay for OBS"** — searched several ways; none found. Likewise no open-source project that turns spoken or typed sentences like "bought NVDA 450 calls..." into structured trades. Producer's existing `trade_open` tool is already ahead of what is published.

---

## D. Cross-cutting findings

### Techniques several projects agree on
- **Fills, not trades, are the stored truth** (Tradr, LuxAlgo, w4jnl, Deltalytix). Positions and all statistics are derived and can be rebuilt.
- **Quantity-weighted average entry/exit; partial exits realise P&L immediately.**
- **Win rate excludes breakevens; expectancy includes them; profit factor is null with no losses.**
- **AI sees aggregates, not the account** (w4jnl, Ghostfolio restricted view, rotki privacy level).
- **Read/write separation at the tool level** (Robinhood's gateway makes each tool declare whether it writes; Alpaca's toolsets). For Producer the stronger version: quote fetching is ordinary code, never a brain tool.
- **Honest freshness labels** on any price: live / delayed / market closed / stale-dimmed (live-market-ticker).
- **Every unofficial client carries the same disclaimer**: unofficial, may break without notice, own risk.

### Pitfalls to avoid
- Building options symbols by hand for a streaming feed (tastytrade says use the instrument's own streamer symbol).
- Storing expiry as "1/17" with no year (Producer does this today). In late December "1/17" is next year; store an ISO date resolved to the next future occurrence.
- "Four fifty" is 450 as a strike and 4.50 as a premium. Decide by field, and echo the parsed trade back in the Activity line so a mishearing is visible.
- Summed trade percentages are not an account return. Label the curve as "sum of trade results" or use R; do not call it "account up X%".
- OBS "Shutdown source when not visible" kills websockets; a ticker needs it off, or must reconnect cleanly.
- pickle token files (robin_stocks) and env-var passwords (robinhood-mcp) are exactly what the owner's `.env`-only rule is meant to prevent from spreading.
- pandas-based calendar libraries add a large install for what is, for one exchange, a short list of holidays and early closes per year.

### Open question 1 — Does Robinhood officially offer a read-only way to get stock and options quotes today?
**No read-only way. Yes, an official way to read them, bundled with much more.** Pages opened: the two help articles in A1, the engineering post https://robinhood.com/us/en/careers/tech-blog/the-day-we-let-agents-trade/, the newsroom post https://robinhood.com/newsroom/robinhood-muse-chatgpt-grokbot/ (17 Dec 2026), https://robinhood.com/us/en/agents/external-agents/, the OAuth metadata at https://agent.robinhood.com/.well-known/oauth-protected-resource/mcp/trading, the crypto API article, and the Customer Agreement PDF (revised 18 Dec 2026) and Terms and Conditions PDF on cdn.robinhood.com.
- Official Crypto Trading API: crypto only; per-key selectable actions.
- Official Trading MCP: real-time stock and option quotes exist as tools, but connecting grants read access to all accounts, balances, positions, account numbers and history, plus order tools on a dedicated account you must open. No narrower grant is documented.
- No official equities/options REST API for individuals. Section 29.1 of the agreement says API use beyond what Robinhood provides needs "Robinhood's express written consent".
- I found no "Cortex API"; Cortex is Robinhood's built-in AI assistant with its own agreement.
- **Display:** Market Data Addendum section 2 forbids publishing market data to anyone else; the site Terms forbid content being "publicly displayed ... for publication or distribution" without written consent.

**Risk of the unofficial route, plainly:** it logs in with the account password (plus phone approval), then keeps a token on disk that can do everything the app can: see balances, trade, move money. In robin_stocks that token is an unencrypted pickle file in the user's home folder. It uses a client identity copied from Robinhood's own app against endpoints Robinhood does not publish; login has broken repeatedly (Feb 2025 flow change; Dec 2025 "Programmatic Login Unavailable" issue). Robinhood's agreement lets it close an account or cut access for any reason, and makes the customer responsible for losses from third-party access they allowed. I did not find a documented case of an account being locked for using these libraries in what I read; the libraries' own disclaimers say they accept no responsibility for "account restrictions".

**Recommendation to put to the owner:** do not connect Robinhood for the on-stream ticker. If they want Robinhood prices privately in the control panel, the official MCP with a code-side allowlist (A1) is the only route worth considering, and it needs their explicit yes because it exceeds "read-only" as they defined it.

### Open question 2 — Best free/low-cost provider for a live ticker of a few named tickers including options, with terms that allow public display

| Provider | Free limits | Delay | Options quotes | Auth | Cost | Public display allowed by its terms? |
|---|---|---|---|---|---|---|
| TradingView widgets | no key | stocks delayed; crypto/forex real-time | no | none | $0 | **Yes**, video broadcasts named, attribution must stay visible |
| Robinhood Trading MCP | rate-limited, 20 symbols/call | real-time | yes | OAuth, full-account read | $0 | No ("must not ... publish") |
| Alpaca Basic | 30 ws symbols, 200 calls/min | real-time IEX only | indicative feed | API key | $0 ($99 full) | No (personal, no redistribution) |
| Finnhub free | 50 ws symbols (second-hand) | real-time trades | not on free (unverified) | API key | $0 | No (personal; no sharing of data or derived results) |
| Twelve Data Basic | 8 credits/min, 800/day | real-time US equities stated | not listed | API key | $0; display from ~$149 business | No on individual plans |
| Tiingo | 50 req/h, 1,000/day | IEX | no | API key | $0 / $30 | No ("may not display or share") |
| marketdata.app | 100 credits/day | free 24 h; $12 = 15 min; $30 = real-time options | yes | API key | $0 to $30; **Commercial $333 → $999/mo** | Only on Commercial |
| tastytrade API | streaming | real-time | yes, with Greeks | OAuth (read scope), funded account | $0 | No ("prohibited from ... making public") |
| Tradier | sandbox | 15 min sandbox; real-time with account | yes | token | $0 | Data tied to trading there; not a data vendor |
| Public.com API | 10 req/s | stated real-time | yes, with Greeks | secret key (full account) | $0 currently | Personal applications only |
| yfinance (Yahoo) | unofficial | mixed | yes, delayed | none | $0 | "intended for personal use only" |
| Massive/Polygon | 5 calls/min (second-hand) | 15 min / EOD | paid | API key | $0 to $199; display $2,499 (second-hand) | No on individual plans |

**Answer:** nothing free meets all three of "live", "includes options" and "may be shown on a public stream". Options, in order of how well they respect the terms:
1. **On stream: TradingView ticker-tape/single-ticker widget** for the named stock tickers (delayed, branded, no options) plus **the trades and levels the owner speaks**, which need no licence. This is $0 and is the only combination with clear permission.
2. **Private, control panel only: Alpaca Basic** (key only, no password, no brokerage link) for near-real-time stock prices and indicative option prices to drive level alerts and reminders. Personal use is what its terms allow. Finnhub free is the fallback.
3. **Real-time options on the overlay with a proper licence:** marketdata.app Commercial, $333/month to start. Over the owner's $50/month line, so it needs their sign-off; I would not recommend it for a personal stream.
4. **Status quo:** screen-sharing the Robinhood/Legend window on the Display scene, which the owner already does. Strictly the same addendum clause covers it; many finance streamers do this (observation, not advice).
The provider choice is on the owner's "ask me first" list, so present 1 + 2 as the recommendation.

### Open question 3 — Best data model for trades told by voice
Drawn from Tradr (fields and formulas), LuxAlgo (pure engine, expiry handling) and pq-journal (percent closed):

```
position:
  id
  underlying          "NVDA"
  kind                stock | call | put
  side                long | short
  strike, expiry      expiry as ISO date "2027-01-17" (resolved to next future date)
  occ                 "NVDA270117C00450000"   (identity for matching "the 450 calls")
  multiplier          1 stock, 100 option
  stop, target        optional, per share/premium
  status              open | closed            (derived: open_qty == 0)
  fills: [ {type: entry|exit, price, qty, at, said: "<what I heard>"} ]
derived (never stored, always recomputed):
  avg_entry, avg_exit (quantity-weighted), open_qty
  result_pct  = (avg_exit - avg_entry) * dir / avg_entry * 100     on quantity exited
  result_usd  = (avg_exit - avg_entry) * dir * qty_exited * multiplier   (only shown if asked)
  r_multiple  = (avg_exit - avg_entry) * dir / |avg_entry - stop|  (null with no stop)
session stats (closed positions only):
  win rate = wins / (wins + losses); breakeven excluded
  expectancy = mean result (in % and, where stops exist, in R)
  profit factor, average win, average loss, streak
  curve = running sum of closed results, starting at 0
```
Voice specifics:
- `trade_close` gains `quantity` **or** `fraction` ("half", "a third", "all but one"); fraction × open quantity is rounded to whole contracts for options, and the brain is told to state the number it used.
- Add `trade_add` (scale-in = another entry fill) and let close target a specific position by strike/expiry when a ticker has more than one open.
- Existing trades migrate cleanly: one entry fill, plus one exit fill if closed.
- Keep extraction in Claude (it already works) and add code-side checks: strike within a sane band, premium far below strike, expiry in the future and on a weekday, quantity a whole number for options. Reject or ask in the panel rather than guess.
- Expired options: after expiry day, **Suggest** "close at 0?" in the panel (never automatic, because trades are only what the owner tells it).
- Hide win rate/expectancy until there are enough closed trades (pq-journal greys out below a threshold).

### Open question 4 — Best small charting library for the results curve
- **First choice: no library, an inline SVG path.** The curve is tens of points; the widget runs in a sandboxed frame with no network; SVG has a transparent background by nature, scales crisply at 1080p, and the designer can restyle it with CSS. Copy lightweight-charts' Baseline idea: one path, green stroke/fill above the zero line and red below (two clip regions), a dot and label on the latest value.
- **If axes, hover or many points are needed: uPlot** (MIT, ~48 KB, no dependencies stated, canvas, no animation overhead). Vendor the single file into `web/`.
- **lightweight-charts** only if real candlestick/price charts are added later; accept the TradingView attribution then.
- **Chart.js** (67.9k stars / MIT) and **ECharts** are larger and, by uPlot's benchmark, several times heavier on CPU for streaming; D3 is a toolkit, not a chart. Not needed.

### Open question 5 — Ideas from trader tools Producer has not planned
1. **Level alerts, private:** "tell me if NVDA crosses 142". Panel-only text; price from the private source; fires once, then re-arms after the price moves away by a set amount to avoid flapping.
2. **Market-clock routines:** pre-market checklist, opening bell, "power hour", close, and early-close days, each as an autonomy-level behaviour (e.g. offer to bring up the trades widget at 9:25 ET, offer the session recap at 16:05). The holiday list can be a small bundled table rather than a pandas dependency.
3. **Earnings reminders** for watchlist tickers ("AMD reports after close today"), private. Sources: Finnhub earnings calendar (free endpoint in its client) or Robinhood's `get_earnings_calendar`.
4. **Economic calendar note** (CPI, FOMC days) from FRED release dates or a hand-kept list, private.
5. **Session guardrail** (w4jnl): owner sets a max number of trades, a stop time or "two losses and I'm done"; Producer reminds privately, quoting the owner's own rule.
6. **Day plan card:** bias and levels spoken before the open, optionally shown on stream; the recap compares plan to what happened.
7. **Session stats strip:** trades today, W-L, best/worst in %, streak, average winner vs average loser, all in percent or R.
8. **R mode:** if the owner gives a stop, show results in R. It reveals no dollar size and is comparable across trades.
9. **Tags and mistakes by voice** ("tag that as chased"), feeding a private weekly pattern summary ("you lose most on trades after 3 pm").
10. **Expiry watch:** "your 1/17 calls expire Friday"; suggest close-at-zero afterwards.
11. **Freshness and source label** on anything price-like on stream ("delayed 15 min", "as told").
12. **Percent-closed ladder** on the trade row ("½ out at +40%, runner open").
13. **Standing disclaimer line** for the Display scene, toggled with the trades widget. Wording commonly seen on finance streams and in these projects' READMEs: "Not financial advice. For education/entertainment only. Trading involves risk of loss. Past performance does not guarantee future results." Twitch's Community Guidelines (via search summary, not read in full) list "financial damage or loss" within their definition of harm; I found no Twitch or Kick rule specific to trading streams. Report only, not advice.
14. **Privacy guard tie-in:** since Robinhood's pages show balances, the planned watcher check for "account page or balance visible" matters most on the Display scene; Ghostfolio's "restricted view" and rotki's privacy levels show the same instinct.

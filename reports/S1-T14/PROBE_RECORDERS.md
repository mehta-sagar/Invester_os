# PROBE_RECORDERS (S1-T14, Sat 5 Dec 2026, market closed)

Method: built-in browser pane on Sagar's Mac, own tabs (closed after), page-side `fetch()` with defaults (same origin), >= 1 s apart (NSE >= 2.6 s).
Not verifiable here: honest (non-browser) scripts. The cloud sandbox proxy answers 403 on CONNECT for nseix.com, fred.stlouisfed.org, stooq.com, so curl from here proved nothing. Browser-pane acceptance is NOT proof that a script is accepted.

## 1. NSE option chain (www.nseindia.in; about 16 NSE requests incl. page load, 3 more than asked for the stock check)
- Page https://www.nseindia.in/option-chain loads (200) and calls:
  - `GET /api/option-chain-contract-info?symbol=<SYM>` -> 200, ~2.8 KB JSON `{"expiryDates":[...18 for NIFTY...],"strikePrice":[...]}`. Stock (RELIANCE) has 3 expiries.
  - `GET /api/option-chain-v3?type=Indices&symbol=NIFTY&expiry=08-Dec-2026` -> 200, application/json, 289,972 bytes, 134 rows, 315 strikes. Top keys `records`, `filtered`. `records` keys: data, timestamp, underlyingValue, expiryDates, strikePrices.
  - `GET /api/option-chain-v3?type=Equity&symbol=RELIANCE&expiry=29-Dec-2026` -> 200, 118,927 bytes, 56 rows.
  - Without `expiry` the v3 endpoint returns `{}` (2 bytes). So ONE REQUEST PER (underlying, expiry); expiry list needs one contract-info request per underlying.
  - `GET /api/master-quote` -> 200, 2,212 bytes, JSON array of F&O stock symbols (about 200 names, "360ONE", "ABB", ...). Used as the stock list (no hard-coded list).
  - Other chains seen in the JS (not probed): `option-chain-currency`, `option-chain-irf`, `option-chain-com`.
- Evening/weekend content: `records.timestamp` = "04-Dec-2026 15:40:00" on Saturday, i.e. the LAST SESSION's chain (Fri). Underlying value NIFTY 25698.9 = Fri close. So an evening snapshot after 16:30 holds the day's closing chain; the in-file check is timestamp date == last trading day (not necessarily today: a Monday-holiday run shows Friday; recorded as is, key = timestamp date).
- Row `CE.underlying`/`PE.underlying` carry the symbol when the leg exists (first RELIANCE row had no CE).
- Cost: indices 4 x (1 + E) + stocks ~200 x (1 + E_s). With E=3 (indices), E_s=1 (nearest stock expiry): 16 + 400 = ~416 requests = ~17.5 min at 2.5 s. Worth ~ 40-70 MB/day raw (indices 290 KB x 12, stocks ~120 KB x 200 = ~27 MB).

## 2. GIFT Nifty (NSE IX, https://www.nseix.com)
- Home page calls (all 200 in the pane): `/api/nifty-market-rate` (204 B: `[{"OI_INDEX_NAME":"Nifty 50","CURRVALUE":"25,698.90",...,"FULLTIMESTAMP":"04-Dec-2026 15:30"}]`, the NSE Nifty spot shown on NSEIX), `/api/market-rate?type=derivatives` (1188 B JSON `{"data":[{INSTRUMENTTYPE:FUTIDX,SYMBOL:NIFTY,EXPIRYDATE,LASTPRICE,DAYCHANGE,PERCHANGE,CONTRACTSTRADED,TIMESTMP:"05-Dec-2026 02:44:30",...}]}`, the GIFT Nifty futures strip: 25871.00 for 29-Dec-2026, +35.5), `/api/derivatives-watch?inst_type1=IDX&inst_type2=STK&type=live`, `/api/daily-settlement-prices` ("published 04-DEC-26 16:18"), `/api/index-combined-oi` ("published 04-DEC-26 22:56"), `/api/market-status`, `/api/deep-intraday-graph`.
- Session 2 ran until 02:45 IST (page shows "Session 2 Market Closed - As on Dec 05, 2026 02:45 IST"), so the 08:45 IST snapshot shows the full overnight session. Timestamps are in IST (TIMESTMP 05-Dec-2026 02:44:30).
- Chosen endpoints: `market-rate?type=derivatives`, `nifty-market-rate`, `daily-settlement-prices` (not read for content, size unknown; recorded only if it parses as JSON).
- Honest script: UNVERIFIED (see note above). The collector is written `honest`; its `--smoke` reports `needs real browser` on a 401/403/429/451 and then the Orchestrator flips the config line to `real_browser` (already supported through the hosts list).
- Dropped: nothing; one 500 seen from the site itself (`/api/contents/page?url=/graph_note`), not ours.

## 3. Global closes
- FRED graph CSV (https://fred.stlouisfed.org/graph/fredgraph.csv?id=X), 200 for all 9 tried, header `observation_date,X`, whole history each time (blank values for holidays are "."/empty), no key:
  | id | what | rows | last obs seen |
  |---|---|---|---|
  | SP500 | S&P 500 | 2610 | 2026-12-03 7405.98 |
  | NASDAQCOM | Nasdaq Composite | 14565 | 2026-12-04 24186.78 |
  | NIKKEI225 | Nikkei 225 | 20236 | 2026-12-04 59944.73 |
  | VIXCLS | CBOE VIX | 9634 | 2026-12-03 18.46 |
  | DGS10 | US 10y yield | 16939 | 2026-12-03 5.08 |
  | DTWEXBGS | Broad USD index (NOT ICE DXY) | 5456 | 2026-11-27 123.9881 (weekly-ish lag) |
  | DCOILBRENTEU | Brent spot | 10316 | 2026-12-01 98.28 |
  | DEXINUS | USD/INR | 14061 | 2026-11-23 92.91 (lag about 1.5 weeks) |
  | DEXUSEU | USD/EUR | 7277 | 2026-11-23 1.0894 |
- FRED lags: each series updates on its own schedule (1 to 10 days). They are stored whole, so late revisions are caught on the next day's copy; history is a free backfill. Page-side fetch only; a script is unverified.
- Stooq (stooq.com/q/d/l/?s=...): every symbol answered HTTP 200 with the text "Access denied" (the free CSV download is now closed to this client). DROPPED, not worked around.
- Dropped (no free official stable download found/verified): DAX, FTSE, Hang Seng, other Europe/Asia indices, gold, ICE DXY, intraday GIFT. DCOILWTICO and other FRED ids were not tested (budget), so not included. Gold and Europe need another source; suggest a later look.

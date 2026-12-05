# PROBE niftyindices.com   (task S1-T15, Saturday 5 Dec 2026, built-in browser on Sagar's Mac, own tab)

Method: in-page `fetch()` from `https://www.niftyindices.com/reports/historical-data` (same origin, the page's own
cookies, 400 bytes of cookie set by the page). Requests used: 25 of 25 (page 1, page JS 5, API 12, CSV 1, IndexMapping 2,
index-listing pages 4). Spacing 2.6 s inside every loop. Saturday, outside the NSE weekday window. No block, no
challenge page, no CAPTCHA seen. The cloud sandbox and the Mac Linux VM cannot reach the host (egress proxy), so
**whether a plain script (honest Python GET/POST, no cookies) is accepted is NOT verified**; only the in-page fetch is.

## Verified (live)
| item | result |
|---|---|
| price history | `POST https://www.niftyindices.com/BackPage/getHistoricaldatatabletoString`, header `Content-Type: application/json; charset=UTF-8`, body `{"cinfo":"{'name':'NIFTY 50','startDate':'01-Jan-2024','endDate':'31-Jan-2024','indexName':'NIFTY 50'}"}` (cinfo is a JSON **string** holding a single-quoted pseudo-JSON object; dates `DD-Mon-YYYY`). Response 200, `text/html` content type but the body is a JSON array (newest first) of `{"RequestNumber","Index Name","INDEX_NAME","HistoricalDate":"31 Jan 2024","OPEN","HIGH","LOW","CLOSE"}` (all strings). |
| TRI history | `POST /BackPage/getTotalReturnIndexString`, same body. Rows `{"RequestNumber","Index Name","Date":"31 Jan 2024","TotalReturnsIndex","NTR_Value"}`; `NTR_Value` is `"-"` before it exists. |
| PE/PB/DY history | `POST /BackPage/getpepbHistoricaldataDBtoString`, same body. Rows `{"RequestNumber","Index Name","pe","pb","divYield","DATE":"31 Jan 2024"}`. |
| max range | **No limit seen: one request returned the whole history.** NIFTY 50, 01-Jan-1990 to 04-Dec-2026: price 8,857 rows (1.6 MB, first row 03 Jul 1990 with OPEN/HIGH/LOW `"-"`, CLOSE only), TRI 6,824 rows (966 KB, from 30 Jun 1999), PE/PB/DY 6,949 rows (917 KB, from 01 Jan 1999). Newest row was 04 Dec 2026 (the Friday close; today's own close appears only after the evening). |
| other indices | `NIFTY IT` 01-10 Jan 2024 gave 8 rows. Only NIFTY 50 and NIFTY IT were called; `name` for the others is the `Trading_Index_Name` of the page's own mapping upper-cased, `indexName` the long name; **not exercised for abbreviated names** (e.g. `NIFTY PVT BANK`). |
| index names | `https://liveindexsa.niftyindices.com/assets/json/IndexMapping.json` (GET, CORS open): 262 entries `{Trading_Index_Name, Index_long_name}`, e.g. `Nifty Pvt Bank` / `Nifty Private Bank`, `Nifty Fin Service`, `Nifty Low Vol 50`, `Nifty200Momentm30`, `Nifty500 Value 50`, `NIFTY200 QUALITY 30`, `NIFTY ALPHA 50`, `NIFTY SMLCAP 250`, `NIFTY MIDCAP 150`, `Nifty 500`. |
| constituents | `GET https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv`: 200, `application/octet-stream`, 3,344 bytes, header `Company Name,Industry,Symbol,Series,ISIN Code` (Industry column present). |
| cookies | Not needed by the page's own fetch beyond what the site set; whether the endpoints answer without them is untested. |

## Not verified / dropped
* Other constituent slugs: the index pages (`/indices/equity/broad-based-indices` etc.) are script-rendered, no `.csv` link is in the HTML or in the cached page JS. Only `ind_nifty50list.csv` is verified. The pattern `ind_<lowercase name without spaces>list.csv` (known from public use) is used for the rest and **each such slug is marked `pattern` in the code table**; the first run records a 404 as a gap for a wrong slug, nothing is invented silently.
* Methodology / reconstitution files: no stable listing found (pages render by script). Dropped for this task, recorded as next.
* Plain-script access (no browser): untested, see below.

## Method decision (POST)
The base Transport is GET only; the history APIs are POST. Choice: **smallest honest POST in the base transport** (private `_send(method, body)` in `UrllibTransport`, a new `post_json` is not exposed to other adapters), reached from the collector through a *logical GET URL* (`.../BackPage/<endpoint>?cinfo=<url-encoded cinfo>`) that `NiftyTransport` turns into the POST. Reason: the Collector, manifest, sidecars, limiter and caps all key on a URL; this keeps them unchanged and testable with the existing fake transport, and the real request is explicit JSON, honest User-Agent, no cookies, no Referer. The in-page browser route would need POST added to the `BrowserSession` protocol and the Playwright JS (touches existing fakes). If the Mac `--smoke` says `needs real browser` (403/challenge), the next task is that browser POST; nothing is worked around.

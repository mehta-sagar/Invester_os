# PROBE_GOV (S1-T11 STEP 0), Sat 5 Dec 2026

Method: Sagar's Mac built-in browser, own tab (tab-2), URLs found in the official pages' own JS (never invented). Budget 10 requests per site respected (static assets not counted). The browser shows what a browser gets; whether an honest script (no cookies, no Referer, true UA) is accepted is confirmed only by the install script smoke test (STEP 3). **Rule found for all four sites: only GET is available to the base `Transport`; every deep-history endpoint except AMFI is POST (ASP.NET viewstate or Struts form).**

## 1. AMFI (confirmed, GET, no cookies needed from the browser's side)
| Item | URL | Result |
|---|---|---|
| Daily snapshot | `https://portal.amfiindia.com/spages/NAVAll.txt` (also NAVOpen/NAVClose/NAVInterval.txt) | 200 text/plain, 258,791 bytes gzip / 1,534,868 decoded, CRLF, 18,330 lines. Header `Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date`, then category and AMC title lines, then `code;isin;isin;name;plan;option;nav;DD-Mon-YYYY`. File date = last NAV day (04-Dec-2026 on Sat 5 Dec). |
| History, one AMC, date range | `https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?mf=<mfId>&frmdt=DD-Mon-YYYY&todt=DD-Mon-YYYY` | 200 text/plain, `content-disposition: inline; filename=NAVHistoryReport051226.txt`. `mf=3` Sep 1 to Nov 30 2026 (91 days): 3.2 MB, 24,748 lines, header `Scheme Code;NAV Name;Plan;Option;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Net Asset Value;Date`, first/last row dates 01-Sep-2026 / 30-Nov-2026. |
| Depth | same | `mf=3` 01-Apr-2006 to 30-Jun-2006: 200, 935 KB, 8,333 rows, first row 03-Apr-2006 (first business day). History starts at least Apr 2006 (AMFI states 2006). |
| Max range | page JS: `More than 90 days` refused client side (inclusive count > 90); server accepted 91; a 402-day range made the connection fail (TypeError Failed to fetch). Use windows of at most 90 days. |
| Empty window | `mf=85` (Abakkus, launched later) for Apr 2006: HTTP 200, `text/html`, 7,970 bytes, the ASP.NET download form page (contains `ctl00_amfiHomeContent_`), no data. Must be classified empty, never stored as data. |
| AMC list | on `https://www.amfiindia.com/net-asset-value/nav-download`, in the Next.js payload (`self.__next_f`): 84 AMCs `{mfId, mfName}` (live and defunct), e.g. 62 360 ONE, 85 Abakkus, 3 ABSL, 77 Zerodha CASE, 29 Zurich India. Needed to build per AMC keys; frozen into the code table `AMFI_MF_IDS` (to be refreshed by hand from that page). `mf=all` only accepts a single date `frmdt` (page JS), not a range. |
| New JSON API (not used) | `https://www.amfiindia.com/api/nav-history?query_type=all_for_date&from_date=YYYY-MM-DD` (200 application/json, 3.4 MB for 2026-12-03, all schemes, from 2010-01-01); `query_type=historical_period&from_date&to_date&sd_id=<scheme code>` (per NAV class; range must be under 5 years, 400 otherwise). Rejected: all_for_date needs one request per business day (about 4,200) and 3 MB each as JSON; per scheme needs about 15,000 ids. Kept as fallback. |

## 2. NSDL FPI (GET for current, POST for archive)
| Item | URL | Result |
|---|---|---|
| Latest day | `https://www.fpi.nsdl.co.in/Reports/Latest.aspx` (menu: `/web/Reports/Latest.aspx`) | 200 HTML; table `Daily Trends in FPI Investments on 04-Dec-2026`: Equity (stock exchange / primary market / sub-total), debt (general limit, VRR, FAR), hybrid, MF, AIF; Rs crore and USD. |
| Current month, all days | `https://www.fpi.nsdl.co.in/web/Reports/Monthly.aspx` | 200 HTML, 99 KB, 146 table rows: one block per reporting date of the month (01-Dec-2026 ...). GET works (form is only for Excel export). |
| Calendar year monthly totals | `/web/Reports/Yearwise.aspx?RptType=6` (GET gives the current year; other years need POST `ddl`) | HTML, monthly INR crore by segment, 2002 to 2026. |
| Daily archive (history) | `/web/Reports/Archive.aspx` | **POST** only: form fields `txtDate` (`DD-Mon-YYYY`), `hdnDate`, plus ASP.NET `__VIEWSTATE`, `__EVENTVALIDATION` taken from a prior GET. Test POST for 03-Dec-2026: 200 HTML 118,799 bytes, returned the month's table (reporting date 01-Dec, "up to 03-Dec"). Not reachable with the GET-only `Transport`. |
Note the first "Reporting Date" row lags (confirmed trades up to the previous days), so the key is the fetch day, the in-file dates are checked against a window around it.

## 3. RBI (GET snapshots; archives POST)
| Item | URL | Result |
|---|---|---|
| Current rates box | `https://www.rbi.org.in/home.aspx` | 200 HTML 158 KB: policy repo 6.00%, SDF 5.75, MSF 6.25, bank rate 6.25, reverse repo 3.35, CRR, SLR; FBIL reference rates INR/USD 93.0431, GBP, EUR, JPY, AED, IDR, RUB "As at 1.00pm of December 04, 2026"; call money; G-sec yields (6.20% GS 2029 6.9706% ...). Daily snapshot, no history. |
| Weekly statistical supplement | `https://www.rbi.org.in/scripts/BS_NSDPDisplay.aspx?param=4` | 200 HTML 114 KB: weekly ratios, policy rates, 91/182/364-day T-bill yields, call rate. |
| Reference rate archive | `https://www.rbi.org.in/scripts/ReferenceRateArchive.aspx` | **POST** form (`txtFromDate`, `txtToDate`, currency check boxes, viewstate). Not reachable with GET. FBIL (fbil.org.in) is the publisher; not probed. |
| Policy repo history | no stable GET file found in the budget (`FS_ArchivesHistory.aspx?fn=9` is a link on home.aspx, not probed) | next |

## 4. SEBI (first page GET; paging POST)
| Item | URL | Result |
|---|---|---|
| Orders listing, newest 25 | `https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid=<n>` (n: 6 AO, 2 Chairperson/Members, 3 Settlement Board, 1 SAT, 133 ED/CGM, 7 Courts) | 200 text/html, 45 KB, 25 rows `<td>Dec 01, 2026</td><td><a href="https://www.sebi.gov.in/enforcement/orders/dec-2026/<slug>_<id>.html" title="...">`, "1 to 25 of 12029 records". The order PDF is on the linked detail page. smid=6 holds 12,029 records (481 pages). |
| Paging / history | `POST /sebiweb/ajax/home/getnewslistinfo.jsp` form `nextValue,next,sid,ssid,smid,fromDate,toDate,...`; the same URL by GET answers `Invalid Method`. A date filter (`fromDate`/`toDate`) exists. | **POST only**, not reachable with the GET-only `Transport`. |
RSS (`sebirss.xml`) already covers new items (collect_rss).

## Verdict
| Source | Daily (GET) | History | Needs |
|---|---|---|---|
| AMFI | NAVAll.txt | 84 AMCs x 90-day windows from 2006 (about 7,100 requests, ~2 h at 1 s) | honest script smoke test |
| NSDL FPI | Latest.aspx + Monthly.aspx | none by GET (archive is POST) | POST support in Transport (decision) |
| RBI | home.aspx + weekly NSDP | none by GET (reference-rate archive is POST) | POST support (decision) |
| SEBI | newest 25 per order type | none by GET (paging is POST) | POST support (decision) |
No source needed a real browser in the browser probe (all answered the in-page fetch). Whether Akamai (rbi.org.in, sebi.gov.in) or NSDL refuse a plain script is unknown until the Mac smoke test.

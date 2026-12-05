# S1-T16 probe: delisted-company lists (5 Dec 2026, Saturday, Mac built-in browser, own tab)

Requests made: BSE 3 (1 page load, 2 in-page fetches of the page's own API call), NSE 1 (page load). No block, no CAPTCHA.

## BSE "Delisted Companies" (https://www.bseindia.com/corporates/Delist_Comp -> /corporates/delist_comp)
- The page is an Angular app, not an ASP.NET postback. Its network log shows one data call, made on load:
  `GET https://api.bseindia.com/BseIndiaAPI/api/GetDelisted_ng/w?Scripname=&scrip_cd=&year=&reason_no=&STRING=&segment=&Securitype=&Fromdt=&to=`
  (all filters empty = the whole list). Other calls on the page: `Mkt_GetTicker_ng`, `GetSegments_ng`, `GetSensexDatanew` (not needed).
- The 690 pages x 25 rows in the brief is out of date: the page pages CLIENT-SIDE (20 rows a page, 1265 pages), and the API
  returns EVERYTHING in ONE response: HTTP 200, `application/json; charset=utf-8`, 11,453,622 bytes, `{"Table":[...]}`, 25,282 rows,
  newest first, dates 2013-10-01 .. 2026-12-04 (the list does not go back before 1 Oct 2013).
- Row fields: `Scrip_cd, scripname, scrip_id, GroupName, Effective_date ("04 Dec 2026"), Reason, shortname, t, Segment, SCRIP_SUB_TYPE_CODE,
  URL, DT (ISO), delisting_notice (PDF path /stockinfo/AnnPdfOpen.aspx?Pname=..., set on 385 rows), delisting_noticeUpd`.
- Mix (same response): all rows `Segment=Equity` (the label covers debt too). Reasons: REDEMPTION 21,115; FINAL REDEMPTION 1,586;
  Compulsory Delisting 1,298; AS PER MD NOTE 479; Maturity of Mutual Fund 353; VOLUNTARY DELISTING 178; AMALGAMATION/MERGER 158;
  WINDING UP 33; CONVERSION 26; PERMITTED SCRIPS 22; NOT FOUND 14; BUYBACK 7. So the equity-relevant rows are about 1,700; the rest are
  bonds, NCDs and mutual-fund units (kept raw; a later parse stage filters).
- Sort/page-size/export: no download button; the filter parameters (`year`, `reason_no`, `segment`, `Securitype`, `Fromdt`, `to`) exist but are not needed.
- Consequence: no paging, no history walk. Full history = 1 request (about 11.5 MB). Refresh = the same 1 request (weekly).
  Time of day: the date is a calendar date only (no time), so `known_at` for a later stage = end of the effective date IST.

## NSE "Orders of Delisting Committee" (https://www.nseindia.in/static/list/orders-of-delisting)
- Server-rendered static HTML (title "Orders of Delisting Committee - NSE India"), no listing JSON: the page's own calls are only
  `marketStatus`, `regulatorymodulestatus`, `eventnotification` (ticker widgets). A table `DATE | SUBJECT | LINK`, newest first
  (09-Oct-2026 SecUR Credentials, Suumaya Industries, Poddar Housing; 23-Mar-2026 Varanium Cloud; ...), 137 `.pdf` links such as
  `https://nsearchives.nseindia.com//web/mediaattachment/2026-10/Delisting_Order-SECURCRED_20261009185414.pdf`.
- PDFs are on `nsearchives.nseindia.com` (a host the NSE backfill transport deliberately refuses). Not downloaded here: recorded as NEXT.
- Collector: store the page HTML byte-exact (one request), parse the DATE/SUBJECT/PDF links only in the later parse stage.

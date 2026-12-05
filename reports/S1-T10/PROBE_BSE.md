# PROBE_BSE (S1-T10 step 0), live 5 Dec 2026 (Saturday), Sagar's Mac built-in browser, own tab

About 25 requests to BSE in all (page load and its assets, appConfig.json, 7 announcement calls, 4 more, 9 bhavcopy files), all
spaced 2.6 s, in-page `fetch()` from `https://www.bseindia.com/corporates/ann`. No captcha, no 403, no block. One identity
(Chrome, true UA); Referer and Origin are the browser's own, from being on the BSE page. No cookies were set by us.

## API host
`/assets/data/appConfig.json` (same origin, 200, 2902 bytes) names `https://api.bseindia.com/BseIndiaAPI/api` as the API base.
So the data host is `api.bseindia.com`, called cross-origin (CORS allowed) from a `www.bseindia.com` page. The bhavcopy files are
on `www.bseindia.com` itself (same origin). The announcements page did not call the API on load (the page needs a Submit click), so
the API URL and its params come from the research notes (deep_notes_d05) and were then confirmed by live calls.

## 1. Corporate announcements
URL: `https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno={n}&strCat=-1&strPrevDate={YYYYMMDD}&strScrip=&strSearch=P&strToDate={YYYYMMDD}&strType=C&subcategory=-1`

| Call | Status | Content-type | Result |
|---|---|---|---|
| 2026-12-04 p1 | 200 | application/json; charset=utf-8 | 57043 B, `{"Table":[50 rows],"Table1":[{"ROWCNT":n}]}`, TotalPageCnt 14 |
| p2 | 200 | json | 50 rows (57173 B) |
| p14 (last) | 200 | json | 8 rows (9991 B); 13*50+8 = 658 rows |
| p15 (beyond) | 200 | json | 38 bytes (empty Table, no rows) |
| 2018-06-04 | 200 | json | 50 rows p1 (66921 B) |
| 2010-06-04 | 200 | json | 50 rows p1 (76913 B) |
| 2002-06-04 | 200 | json | 28 rows (ROWCNT 28), oldest row 2002-06-04T10:39:38; data exists back to 2002 at least |
| Sat 2026-11-28 | 200 | json | ROWCNT 245, rows exist on a Saturday |
| range 2026-12-03..04, 2026-11-28..12-04 | 200 | json | `{}` (2 bytes): a multi-day range returns nothing with these params; windows must be ONE DAY (`strPrevDate == strToDate`) |

- Page size 50 (fixed). Total rows: `Table1[0].ROWCNT`; page count: `TotalPageCnt` on each row (`ceil(ROWCNT/50)`).
- Row fields: NEWSID, SCRIP_CD, XML_NAME, NEWSSUB, DT_TM, NEWS_DT, CRITICALNEWS, ANNOUNCEMENT_TYPE, QUARTER_ID, FILESTATUS,
  ATTACHMENTNAME, MORE, HEADLINE, CATEGORYNAME, OLD, RN, PDFFLAG, NSURL, SLONGNAME, AGENDA_ID, TotalPageCnt, News_submission_dt,
  DissemDT, TimeDiff, Fld_Attachsize, SUBCATNAME, BSENEWSID, INVESTOR_PRESENTATION, RECORDID, DataInsDate, AUDIO_VIDEO_FILE.
- Dissemination time field: `DissemDT` (ISO, IST, millisecond, e.g. 2026-12-04T23:54:36.833); `DT_TM` and `NEWS_DT` equal it in the samples;
  `News_submission_dt` is the submission time (seconds). Date column for the window check: `DissemDT` (fallback `NEWS_DT`).
  Times exist back to 2002 (2002-06-04T21:02:35), so date-only handling is not needed.
- Ordering: newest first. Empty day: the page 1 body is unverified (no holiday tested; the `{}` / empty-Table shapes seen are the two candidates).
  Ambiguity: `{}` (2 bytes) is returned for a wrong range, so a one-day window must treat `{}` as unreadable unless the probe proved it for a real empty day.
- Window plan: one calendar day per window (weekends have data), pages 1..N. This matches the existing paged-endpoint convention (G9) only
  partly: total is `Table1[0].ROWCNT` (a list, not a dotted object key), page size 50 is not in the URL (no `size=`), rows_path `Table`.
  A small code extension is needed (see BUILD.md).

## 2. Daily equity bhavcopy
Base: `https://www.bseindia.com/download/BhavCopy/Equity/` (same origin as the anchor page).

| File | Status | Content-type | Size | Note |
|---|---|---|---|---|
| `BhavCopy_BSE_CM_0_0_0_20261204_F_0000.CSV` | 200 | application/octet-stream | 858448 | plain CSV, CRLF |
| `..._20240701_F_0000.CSV` | 200 | octet-stream | 771471 | same format |
| `..._20240628_F_0000.CSV` | 200 | octet-stream | 746987 | new format already exists before NSE's UDiFF date |
| `..._20180104_F_0000.CSV` | 200 | text/html | 16612 | missing = SPA shell |
| `EQ_ISINCODE_280624.zip` | 200 | application/x-zip-compressed | 176541 | `PK` zip |
| `EQ_ISINCODE_040118.zip` | 200 | application/x-zip-compressed | 127056 | `PK` zip |
| `EQ_ISINCODE_040112.zip` (2012-01-04) | 200 | text/html | 16612 | not found under this name |
| `EQ_ISINCODE_040110.zip` (2010-01-04) | 200 | text/html | 16612 | not found |
| `EQ_ISINCODE_260126.zip` (holiday 2026-01-26) | 200 | text/html | 16612 | no file |

- New CSV header: `TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1..Rsvd4`; date column `TradDt` (ISO `2026-12-04`).
  The new CSV is served for 2024-06-28 and 2024-07-01 (before 2024-07-08); its first date is not found (not before 2018-01-04). The probe will find it.
- A missing file is NOT a 404: it is HTTP 200, `text/html`, 16612 bytes (the BSE SPA shell). The check must look at content (zip magic `PK` / CSV header), not status.
  The legacy zip start year is unknown: 2018-01-04 works, 2012-01-04 and 2010-01-04 do not under this name (older files may use another name or path; not found in budget).
  The legacy zip member (CSV inside) was not opened (needs a download; the existing zip reader handles one CSV; to verify in the first real probe).
- Legacy zip inner date column unknown (to verify by the probe: the row check will read the member header; planned date_field `TRADING_DATE`/`TIMESTAMP` is NOT assumed, see BUILD.md).

## 3. Results / corporate actions
Not probed (budget). Research notes list `api.bseindia.com/BseIndiaAPI/api/...` endpoints for corporate actions and results; not confirmed live, so none is in the shipped table.

## Facts for the design
1. API host `api.bseindia.com` (cross-origin from the www anchor page; CORS works with Chrome's own Origin/Referer).
2. Announcements: one-day windows, 50 rows/page, total in `Table1[0].ROWCNT`.
3. Bhavcopy missing-day response is 200 HTML (not 404): judge by body.

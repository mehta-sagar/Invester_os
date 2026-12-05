# S1-T9 STEP 0: archive URL probe (Sat 5 Dec 2026, built-in browser on Sagar's Mac)

Anchor tab: https://nsearchives.nseindia.com/content/RSS/Circulars.xml ; same-origin fetch(), credentials default. About 15 requests, 2.5 s apart, no 403/captcha.

| pattern | URL tested | status | content-type | bytes | notes |
|---|---|---|---|---|---|
| a legacy | /content/historical/EQUITIES/1995/JAN/cm02JAN1995bhav.csv.zip | 200 | application/zip | 4177 | member cm02JAN1995bhav.csv; header `SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,`; TIMESTAMP `2-JAN-1995` (day NOT zero padded) |
| a legacy | .../2015/JAN/cm02JAN2015bhav.csv.zip | 200 | application/zip | 58101 | zip uses data descriptor (local header sizes 0): read with a real zip reader (central directory) |
| a legacy | .../2024/JUN/cm03JUN2024bhav.csv.zip | 200 | application/zip | 106028 | same, data descriptor |
| b UDiFF | /content/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip | 200 | application/zip | 166236 | header starts `TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,...`; TradDt `2024-07-08` |
| b UDiFF | .../BhavCopy_NSE_CM_0_0_0_20261204_F_0000.csv.zip | 200 | application/zip | 208248 | member BhavCopy_NSE_CM_0_0_0_20261204_F_0000.csv |
| c MTO | /archives/equities/mto/MTO_02012003.DAT | 200 | application/octet-stream | 26589 | text; line 2 `Trade Date <02-JAN-2003>,Settlement No <2003002>,Settlement Date <07-JAN-2003>`; line 3 `10,MTO,02012003,...`; data lines `20,<n>,SYMBOL,EQ,traded,deliverable,pct` |
| c MTO | /archives/equities/mto/MTO_04122026.DAT | 200 | application/octet-stream | 131063 | starts `Security` (same layout) |
| a legacy, holiday 2026-01-26 | .../2026/JAN/cm26JAN2026bhav.csv.zip | 404 | text/html;charset=UTF-8 | 3815 | HTML error page |
| b UDiFF, holiday 2026-01-26 | .../BhavCopy_NSE_CM_0_0_0_20260126_F_0000.csv.zip | 404 | text/html;charset=UTF-8 | 3815 | HTML error page |

Findings
- All three patterns work as given. Missing day = HTTP 404 with an HTML body (3815 bytes); a good file is application/zip or octet-stream with `PK` / text.
- Legacy 1995-01-02 exists (earliest tested). The legacy last date (about 2024-07-05) and the 1994-11-07 start were not tested (request budget); a 404 is recorded as `empty`, so wrong edges are harmless.
- MTO date check: the second line `Trade Date <DD-MON-YYYY>`; the third line carries DDMMYYYY.
- Not tested: MTO 2026 holiday, legacy 2024-07-05. The Chrome one-off decode of 2015/2024 CSV headers was skipped (code reads them).

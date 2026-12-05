# S1-T13 probe: more NSE market-data files (live, Sat 5 Dec 2026)

Method: built-in browser (real Chrome, own tab), same-origin `fetch` from the anchor
`https://nsearchives.nseindia.com/content/RSS/Circulars.xml`, 2.5 s spacing, about 30 requests, no 403/429/captcha.
A missing day is HTTP 404 with an HTML page (3.4-3.9 KB, `text/html;charset=UTF-8`), as for the S1-T9 files.
One in-page error ("Failed to fetch") occurred while my own script post-processed a zip; the site answered the next
request normally (it was a script bug, not a block; those requests are counted in the 30).

## Verified (all on `https://nsearchives.nseindia.com`)

| endpoint | path | status / size / type | first line (header) | date field | earliest found | missing day |
|---|---|---|---|---|---|---|
| fo_bhav_udiff | `/content/fo/BhavCopy_NSE_FO_0_0_0_{yyyy}{mm}{dd}_F_0000.csv.zip` | 200, 1.21 MB (2026-12-04), 1.17 MB (2024-07-08), `application/zip`, one member `BhavCopy_NSE_FO_..._F_0000.csv` | `TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,...,Rsvd4`; rows `2026-12-04,2026-12-04,FO,NSE,STO,...` | `TradDt` (ISO) | 2024-07-08 ok | 2026-01-26: 404 |
| fo_bhav_legacy | `/content/historical/DERIVATIVES/{yyyy}/{mon}/fo{dd}{mon}{yyyy}bhav.csv.zip` | 200, 535 KB (2024-06-03), 145 KB (2010-01-04), `application/zip`, member `fo03JUN2024bhav.csv` | `INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP,` (trailing comma) | `TIMESTAMP` (`03-JUN-2024`) | 2010-01-04 ok (earlier not tested) | not tested for legacy (404 expected as UDiFF) |
| fo_part_oi | `/content/nsccl/fao_participant_oi_{dd}{mm}{yyyy}.csv` | 200, 0.9-1.0 KB, `text/csv` | line 1 is a title: `"Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Dec 04, 2026",,,...` (spelling varies: `Jun 03,2024` without space; one file had doubled quotes `""..""`), line 2 `Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short       ,...,Total Long Contracts,...` | in the title (`Mon DD, YYYY`) | 2015-01-02 ok, 2018-01-02 ok, 2024-06-03 ok | 2026-01-26: 404 |
| fo_part_vol (not added) | `/content/nsccl/fao_participant_vol_{dd}{mm}{yyyy}.csv` | 200, 987 B (2026-12-04) | same shape, title "Participant wise Trading Volume" | | only one day tested | not tested |
| fo_secban | `/archives/fo/sec_ban/fo_secban_{dd}{mm}{yyyy}.csv` | 200, 70 B (2026-12-04), 59 B (2013-01-02), `text/csv` | first line `Securities in Ban For Trade Date 04-DEC-2026:` (2013: `02-January-2013,`), then `1,AMBUJACEM` ... | first line | 2013-01-02 ok | 2026-01-26: 404. A day with no ban: not observed (file with only the first line, or 404) |
| equity_list | `/content/equities/EQUITY_L.csv` | 200, 186,564 B, `text/csv` | `SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE` | none (snapshot) | n/a | n/a |
| symbolchange | `/content/equities/symbolchange.csv` | 200, 70,440 B | `NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE` (rows go back to 2019-10 at least; first rows 30-OCT-2019) | `EFFECTIVE DATE` per row (history inside the file) | n/a | n/a |
| namechange | `/content/equities/namechange.csv` | 200, 241,811 B | `SYMBOL,OLD NAME OF THE COMPANY,NEW NAME OF THE COMPANY,EFFECTIVE DATE` (first rows 2016-03) | `EFFECTIVE DATE` per row | n/a | n/a |

Note: EQUITY_L, symbolchange and namechange are today's file only (no per-day history); symbolchange and namechange
carry their own effective-date history inside, so each nightly copy is a superset of the earlier ones.

## Dropped (not verified)

- `/content/nsccl/fo_secban_{dd}{mm}{yyyy}.csv` and `/content/fo/fo_secban_...`: 404 for 2026-12-04 (the working path is `/archives/fo/sec_ban/`).
- India VIX history file: one guessed path (`/content/indices/hist_vix_data_04122026.csv`) was 404; no real path was found, so no endpoint (VIX history is served by an API on www, not a file).
- FII/DII daily cash flows: no nsearchives/archive file path was found; `fiidiiTradeReact` is an API snapshot (record only, not built).
- ASM/GSM lists: no file path was verified; not built.
- F&O participant volume (`fao_participant_vol_`): exists (one day tested) but not requested; same code path as fo_part_oi would need its own title check. Left as a candidate.
- Legacy F&O before 2010-01-04 and participant OI before 2015, ban list before 2013: not probed (budget); the table floors are the verified dates, extendable by one edited cell.

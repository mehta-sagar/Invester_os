# PROBE_IND_CLOSE (S1-T17, live 5 Dec 2026, Saturday, Mac built-in browser)

Method: own tab, anchor `https://nsearchives.nseindia.com/content/RSS/Circulars.xml`, same-origin `fetch('/content/indices/ind_close_all_<DDMMYYYY>.csv', {credentials:'omit'})`, 2.5 s apart. 15 file requests + 1 anchor load, no captcha, no 403, no block. Budget (15) used up; the TRI question was not probed on NSE (see end).

| day (file) | status | content-type | bytes | lines (incl header) | first data row |
|---|---|---|---|---|---|
| 2026-12-04 | 200 | text/csv | 17749 | 170 | Nifty 50,04-12-2026,... |
| 2024-01-02 | 200 | text/csv | 10786 | 109 | Nifty 50,02-01-2024,... |
| 2019-01-02 | 200 | (csv, CRLF line ends) | 7607 | 79 | Nifty 50,02-01-2019,... |
| 2018-09-03 | 200 | | 7398 | 78 | Nifty 50,03-09-2018,... |
| 2017-01-02 | 200 | | 6426 | 70 | Nifty 50,02-01-2017,... |
| 2016-01-04 | 200 | | 5410 | 58 | Nifty 50,04-01-2016,... |
| 2014-01-02 | 200 | | 3434 | 36 | CNX Nifty,02-01-2014,... |
| 2013-01-02 | 200 | | 3174 | 34 | S&P CNX Nifty,02-01-2013,... |
| 2012-07-02 | 200 | | 2936 | 31 | S&P CNX Nifty,02-07-2012,... |
| 2012-04-02 | 200 | | 2928 | | S&P CNX Nifty,02-04-2012,... |
| 2012-02-01 | 404 | text/html | 3927 | | (HTML error page) |
| 2012-01-02 | 404 | text/html | 3927 | | (HTML error page; a weekday, normally trading) |
| 2010-01-04 | 404 | text/html | 3927 | | |
| 2026-01-26 (holiday) | 404 | text/html;charset=UTF-8 | 3927 | 104 | HTML page |

Findings
- The candidate URL is right and the file reaches back much further than the reported 2018: earliest verified day **2012-04-02**; 2012-02-01, 2012-01-02 and 2010-01-04 are 404. The true start is somewhere in 2012-02-02 .. 2012-04-02 (not bisected, budget).
- Header (identical on every day, 2012 to 2026), 13 columns: `Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield`.
- Date column `Index Date`, format `DD-MM-YYYY` (every row of a file carries the file day; checked first and last row only on the probe, full check is in the parser). Line ends are LF (2026, 2024, 2018) or CRLF (2019); the csv reader handles both.
- Row count (data rows) grows with time: about 30 (2012), 33 (2013), 35 (2014), 57 (2016), 69 (2017), 77 (2018-19), 108 (2024), 169 (2026). So an in-file minimum must be low: **20** rows (a 50-row floor would reject every day before about 2016).
- Missing days are HTTP 404 with an HTML page (3927 bytes), the same rule as the other nsearchives files. Some values are `-` (Nifty50 USD, rate indices, Volume/Turnover/P/E columns): the file is text with `-` placeholders, not numbers.
- Index names change (`S&P CNX Nifty` to `CNX Nifty` to `Nifty 50`); the file is stored byte-exact so this is a parse-time concern.
- Last data row: the file is not sorted by name; it ends with `Nifty50 USD` (2018-2026) or `Nifty 1D Rate Index` / `LIX 15` / `Nifty Composite G-sec Index` earlier.

TRI (total returns) file on nsearchives: NOT verified. No file name was found (a web search shows only the NSE page `https://www.nseindia.com/products-services/indices-total-returns-index`, which is on www.nseindia.com, and third-party code that scrapes niftyindices.com). Guessing names would be invention; the next step is a one-off look at the all-reports page network log in a later probe with its own budget. Not built.

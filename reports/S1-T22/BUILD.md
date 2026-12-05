# BUILD S1-T22: macro and public-data honest-GET collectors

Code: `src/investos/acquire/gov_macro.py` (new, sibling of `gov_mf.py`). Wiring: `gov.py` `main` (macro routing, smoke, default daily/history), one line in `registry.py`, appended blocks in `config/investos.example.toml`. Tests: `tests/unit/acquire/test_collect_macro.py` (49 cases, own file). No new launchd job: the existing gov daily (10:17) and hourly history jobs run these after the NAV and MF steps. Suite: root 3394 passed, 5 skipped. Non-root: 3396 passed, 1 failed = the known flaky `test_backfill_archives::test_night_downloads_every_weekday...` (passes alone as `claude`; TASKS.md backlog). No existing test edited.

## Sources (priority order)
Live probes on 5 Dec 2026 through the built-in browser (cloud proxy returned 403 for every gov host). At most 10 requests per host.

| # | source id(s) | what | URL shape (verified) | key | history |
|---|---|---|---|---|---|
| 1 | `mospi_cpi` | CPI index JSON, base 2012 (all-India and states, groups) | `api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year=YYYY` -> `{"data":[...]}`; future year -> `{"data":[],"msg":"No Data Found"}` | daily `cpi/<year>/<IST date>` (current year; previous year too in January); history `cpi/<year>` | years 2011 to last year, 15 requests |
| 2 | `oea_wpi` | WPI/PPI/SPPI monthly, yearly and old-series xls/xlsx; eight core industries xlsx | links read from `eaindustry.nic.in/download_data_{2223,1112,0405,9394,8182}.asp` (hrefs `indx_download_*/*.xls(x)`, `eight_core_infra/*.xlsx`), GET only | `oea/<path>` | every listed file |
| 3 | `cga_accounts` | monthly accounts HTML | `cga.nic.in/writereaddata/MonthAccount/<Mon><YYYY>/DATA<FY>.htm` (bare host) | `cga/<Mon><YYYY>` | Apr 2019 to two months ago |
| 4 | `ppac_consumption` | products-wise consumption xlsx | link `download.php?file=reports/<epoch>_PT Consumption.xlsx` read from `ppac.gov.in/consumption/products-wise` | `ppac/<epoch>` (a re-upload gets a new key) | whatever the page lists (1 file) |
| 5 | `coal_msg` | Monthly Statistics at a Glance PDFs | `coal.gov.in/public-information/monthly-statistics-at-glance` (the `/en/major-statistics/...` path in the brief is a 404); hrefs `/sites/default/files/YYYY-MM/msg-*.pdf` | `coal/<YYYY-MM>/<stem>` | 51 PDFs (Jul 2022+) on page 0 |
| 6 | `amfi_mcap` | half-yearly average market-cap (large/mid/small) workbooks | `www.amfiindia.com/otherdata/categorisation-of-stocks`; file names are irregular and hosted on `www.` and `portal.amfiindia.com` (`/Themes/Theme1/downloads/`, `/uploads/`, `/spages/`) | `amfi_mcap/<slug of file name>` | every xlsx/xls whose name has "market" and "cap" (PDFs skipped) |
| 7 | Grid-India | not built (see Skipped) | | | |
| 8 | `fada_press` | press-release PDFs (monthly retail data, festive data) | `fada.in/press-release-list.php` plus `?page=1..6` (pager read from page 0); hrefs `images/press-release/<14 hex><name>.pdf` (spaces, apostrophes) | `fada/<slug of file name>` | all pages listed in the pager |
| 9 | `ibbi_pa` | public-announcement table pages (HTML, 20 rows each) | `ibbi.gov.in/public-announcement`, `?page=N`, last page 756 read from the `>>` link | daily `p1..p3/<date>`; history `page/<N>` for N=2..last | about 755 pages |
| 10 | `eia_wti` | WTI spot daily workbook (1986+) | `www.eia.gov/dnav/pet/hist_xls/RWTCd.xls` (live GET: 200, OLE xls, 473 KB) | `wti/<IST date>` | none needed, each daily snapshot holds the full history |
| - | `macro_index` | the listing pages of 2, 4, 5, 6, 8 stored byte-exact each IST day | | `<code>/<page>/<date>` | |

Files are raw, content-addressed, manifest-listed, never parsed. `check_body` refuses HTML error pages, wrong magic (xls OLE, xlsx zip with workbook.xml, `%PDF`), tiny files, non-JSON CPI replies, CGA pages without a table (404 = "not published", recorded as missing, not an error), IBBI pages without rows (page 1 also needs a date within 120 days).

## Schedule and request counts
- Daily 10:17: 9 listing pages (OEA 5 series + 4) + CPI 1 + CGA 2 (previous and current month) + IBBI 3 + EIA 1 = 16 requests, plus each new file (cap 30 per source per day, `DAILY_FILE_CAP`). First day after install can fetch up to 30 per file source.
- Hourly history: listing pages are stored once per IST day (re-runs skip them), then 40 items per call (`MACRO_HISTORY_SLICE`), source priority order, newest first inside a source, resumable through the manifest and per-source `gov/<source>.windows.jsonl`. Approx total: CPI 15, CGA 79, OEA about 35, PPAC 1, coal 51, AMFI about 20, FADA about 90, IBBI 755 = about 1,050 items = about 27 hourly slices (a day and a bit). `--max-windows N` raises the slice.
- Smoke (`investos collect gov --smoke`): the 5 old sources, then 9 macro requests (listing page for file sources).

## Mac config (append to config/investos.toml; the host intervals are also in config/investos.example.toml)
```
[rate_limits.hosts]
"api.mospi.gov.in" = 1.0
"eaindustry.nic.in" = 1.0
"cga.nic.in" = 2.0
"ppac.gov.in" = 1.0
"coal.gov.in" = 1.0
"fada.in" = 1.0
"ibbi.gov.in" = 1.0
"www.eia.gov" = 1.0
# www.amfiindia.com and portal.amfiindia.com are already 1.0
[collect.access.macro_index]
mode = "honest"
daily_cap = 40
[collect.access.mospi_cpi]
mode = "honest"
daily_cap = 40
[collect.access.oea_wpi]
mode = "honest"
daily_cap = 80
[collect.access.cga_accounts]
mode = "honest"
daily_cap = 80
[collect.access.ppac_consumption]
mode = "honest"
daily_cap = 20
[collect.access.coal_msg]
mode = "honest"
daily_cap = 80
[collect.access.amfi_mcap]
mode = "honest"
daily_cap = 40
[collect.access.fada_press]
mode = "honest"
daily_cap = 120
[collect.access.ibbi_pa]
mode = "honest"
daily_cap = 900
[collect.access.eia_wti]
mode = "honest"
daily_cap = 10
```
(Access blocks are optional; honest mode runs without them. `ibbi_pa` needs a high cap for the first history run only.)

## Live checks still due (on the Mac)
1. `investos collect gov --source macro --dry-run`, then `--smoke` (9 requests): confirms the script (true UA, no cookies) is accepted. The browser probes ran in a real browser session; honest-script acceptance is untested for every host here.
2. CGA: the evidence URL shape could not be confirmed. `.../MonthAccount/Oct2025/DATA2526.htm` and four variants gave 404 and the CGA home page has no link to the files. The folder spelling (`Oct2025`, `Sep` vs `Sept`) and file name are taken from the sweep note; if smoke shows `cga_accounts: ok` only because 404 is recorded as "not published", check one real month by hand. Do not trust the CGA history until one month is stored.
3. PPAC, OEA, AMFI, FADA, coal: confirm each stores its first file (the first daily run fetches up to 30 per source).
4. IBBI deep pages: confirm `?page=2` works by GET (only page 1 was opened).

## Skipped / not built
- Grid-India daily PSP (priority 7): the list page `grid-india.in/en/reports/daily-psp-report` is a script-rendered page; its links come from `webapi.grid-india.in/api/v1/file` (GET gives 404, it is a POST API), which the GET-only transport cannot call. File URLs look like `webcdn.grid-india.in/files/grdw/2026/12/04.12.26_NLDC_PSP_864.xls` with a running suffix that cannot be guessed. Needs either a POST-capable honest transport (new decision) or the real-browser transport reading the rendered table.
- IBBI Export button (CSV): not located in the page HTML; the table pages are stored instead. IBBI PDFs of individual announcements are not fetched (7 MB each).
- CGA `DTL<n><FY>.HTM` detail tables (n unknown).
- Coal page 2+ (`?page=1`): page 0 already lists 51 months.
- MOSPI IIP/GDP endpoints.
- `registry/sources.csv` rows for these sources were not added (the file holds family-level lines such as `mospi`, `ppac`, `grid_india` already marked to_verify); the adapter registry line is in `registry.py`.

## Risks
- IBBI page numbers shift as announcements arrive, so deep pages fetched in different hours can overlap or leave a small gap; the daily pages 1 to 3 plus the manifest dates make the overlap harmless. A gap would need a re-run of history after a long pause.
- A file re-uploaded under the same name (OEA workbooks, AMFI lists) is skipped once stored; only PPAC (epoch in the name) and FADA (hash prefix) get a new key on re-upload.
- OEA monthly index files may be revised in place; there is no refetch rule.
- Listing regexes were written from the live HTML on 5 Dec 2026; a redesign makes the index `UNREADABLE` ("no file links"), nothing wrong is stored.
- The AMFI names filter ("market" and "cap") would miss a differently named list; the page also holds `1507291273374.pdf` style files that are PDFs and skipped by design.
- Grid-India, CGA unverified, see above.

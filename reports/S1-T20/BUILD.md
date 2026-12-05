# S1-T20 BUILD: daily snapshot recorders

History for these sources exists only from the day we start. Each recorder stores the raw response byte-exact, every day,
content-addressed with manifest entries (same base as the option chain, GIFT Nifty and FRED recorders). Zero LLM tokens at run time.

## What was built
New module `src/investos/acquire/snapshots.py` (sibling of `recorders.py`, imports its `_Recorder` and `_MarketGuard`; registered in
`registry.py`). Four adapters:

| source | transport | keys | URLs |
|---|---|---|---|
| `nse_snapshot` | real_browser, profile `chrome-profile-recorders` (shared with the option chain), market-hours guard | `fiidii/DATE`, `asm/DATE`, `gsm/DATE` daily; `holiday-master/YYYY-Www`, `fo-mktlots/YYYY-Www` weekly | `www.nseindia.in/api/fiidiiTradeReact`, `/api/reportASM`, `/api/reportGSM`, `/api/holiday-master?type=trading`; `nsearchives.nseindia.com/content/fo/fo_mktlots.csv` |
| `ccil_tenor_yields` | honest GET | `tenorwise/DATE` | `https://www.ccilindia.com/tenorwise-indicative-yields` |
| `fbil_daily` | honest GET | `refrates/DATE`, `ovnmibor-12m/DATE` | `https://www.fbil.org.in/wasdm/refrates/fetch?authenticated=false`, `/wasdm/ovnmibor/fetchgraphdata/12M` |
| `imd_rainfall` | honest GET | `rainfall/DATE` | `https://mausam.imd.gov.in/imd_latest/contents/rainfallinformation.php` |

CLI: `investos collect recorders --only nse_snapshots` and `--only india_public` (CCIL, FBIL, IMD). They are NOT in the default
no-`--only` run (an existing test pins that run to the three old sources), each has its own launchd job.
Weekly keys use the ISO week, so the job can run daily: the first run of a week asks, the rest skip through the manifest (zero requests).
NSE run is two stages in one Chrome session: api stage anchored on `/option-chain` (as the option-chain recorder), then
`set_anchor` to the nsearchives Circulars.xml page (same anchor as the archive backfill) before `fo_mktlots.csv`. A block in the api
stage stops the run before the archive stage. Bodies that are not the data (HTML, empty, wrong shape, non-2xx) are `unreadable` and not stored.

## IMD finding (no separate data URL)
The page is NOT script-loaded data. Its 234 KB server-rendered HTML holds about 761 district rows inline in a script
(`"balloonText": "NICOBAR : Departure : -90% Actual : 1.1 mm Normal : 10.7 mm"`) plus the heading "Daily (05-12-2026)". The only extra
request the page makes for the map is the district shapefile `district_shapefiles/DISTRICT_F-2.json` (geometry, no rainfall). So the
recorder stores the page itself (honest GET). Weekly/monthly/cumulative radios are not in the HTML (only the daily set is). Live probe
used about 5 requests on mausam.imd.gov.in via the built-in browser (cloud proxy refuses these hosts: HTTP 403 from the proxy).

## Live probes done (built-in browser, same-origin fetch)
- CCIL: HTML 145 KB, `<table id="dtTable">`, columns Date (DD-MM-YYYY), Tenor Bucket, Security, YTM (%); latest day 04-12-2026. 2 requests.
- FBIL refrates: JSON list of `{processRunDate, subProdName, displayTime, rate, comments}` (1.9 KB). FBIL ovnmibor: `{productName, benchMarkTrend:[{publishDate, rate}]}`
  (10.9 KB, about 250 days). Both `application/json`, no login. Note the unauthenticated feed lagged: newest date was 2026-11-27 on 5 Dec 2026,
  so the recorder does not insist on a fresh date. 2 requests.
- Not probed: all NSE and nsearchives URLs (rule 2). Their body checks are deliberately lenient (see risks).

## FBIL terms (private research only)
FBIL's terms mention a subscription for its benchmark data. Sagar is the account owner. These files are stored raw for private research only:
no redistribution, no publishing, no derived public datasets. Registry line says so.

## Schedule and requests per day
- `com.investos.recorders-nse`: Mon-Fri 18:25 IST, 10 minutes before the 18:35 option chain job, so the shared Chrome profile is free
  (about 5 requests at 2.5 s plus anchors, under a minute; the profile lock waits only 5 s). Steady state: 3 daily requests + 2 weekly
  ones on the first run of each ISO week = 5 requests on the first run of a week (plus up to 2 anchor loads), 3 otherwise.
- `com.investos.recorders-public`: every day 19:10 IST. Mon-Fri 4 requests (CCIL 1, FBIL 2, IMD 1); Sat/Sun only IMD (1).
- NSE market-hours rule (no requests Mon-Fri 08:30-16:30 IST) is checked before each request; weekend run makes none.

## Live checks still due (install time, Mac)
1. NSE: the five NSE URLs and their shapes (fiidii list rows with a date, ASM/GSM dict or list, holiday-master dict of segments, fo_mktlots.csv with a SYMBOL header). Body checks only demand non-empty JSON (or CSV with SYMBOL and 50+ lines), so a wrong guess shows as `unreadable`, never as wrong stored data. Confirm `fiidii` date equals the run day after 18:25 (if NSE publishes later, move the job).
2. Cross-origin: a fetch of the nsearchives file after the api stage re-anchors on nsearchives Circulars.xml; confirm it works in the shared profile.
3. CCIL, FBIL, IMD honest GET with the `InvestOS/` User-Agent from the Mac (cloud probes went through Chrome, not urllib). If one refuses the plain UA, record it and do not disguise: it then needs a decision.
4. `investos collect recorders --only nse_snapshots --dry-run` and `--only india_public` (4 requests) are in `ops/install_recorders.command`.

## Mac config blocks (add to config/investos.toml)
```toml
[collect.access.nse_snapshot]
mode = "real_browser"
daily_cap = 40

[collect.access.ccil_tenor_yields]
mode = "honest"
daily_cap = 10

[collect.access.fbil_daily]
mode = "honest"
daily_cap = 10

[collect.access.imd_rainfall]
mode = "honest"
daily_cap = 10

[rate_limits.hosts]          # keep existing lines, add these
"www.ccilindia.com" = 1.0
"www.fbil.org.in" = 1.0
"mausam.imd.gov.in" = 1.0
```
(`www.nseindia.in` 2.5 and `nsearchives.nseindia.com` 1.0 are already in the example.)

## Installer note (_transfer style)
Nothing was written to the Mac. To install, in the repo on the Mac after merge: copy the blocks above into `config/investos.toml`, then run
`ops/install_recorders.command` (idempotent: boots out and re-bootstraps all five jobs). It writes `com.investos.recorders-nse` and
`-public` next to the existing `-oc`, `-gift`, `-global`, lints each plist, smoke-tests (`--only global`, `--only india_public`
= 4 honest requests, dry runs for the NSE jobs), runs `investos check`, and logs to `data/ledger/.state/recorders-install-*.log`.
Examples for the plists: `ops/launchd/com.investos.recorders-nse.plist.example`, `-public.plist.example`.

## Shared files touched (small, appended)
`registry.py` (one module name), `recorders.py` (CLI: `ONLY_EXTRA`, two branches in `_execute`, access check covers `nse_snapshot`),
`config/investos.example.toml` (host lines + commented blocks), `registry/sources.csv` (6 lines), `ops/install_recorders.command`.
No existing test edited. One first attempt that put the new names into the default run broke `test_A11_cli_exit_codes`; fixed in code, not in the test.

## Risks
- NSE shapes unverified (rule 2): lenient checks, byte-exact storage, so recoverable.
- fiidii on a holiday returns the previous day: stored anyway (identical bytes dedupe by hash), the body carries its own date.
- IMD page is 6.7 MB after rendering but 234 KB as served; if IMD later moves the data to an XHR the "Departure :" count check fails loudly (unreadable), nothing wrong is stored.
- FBIL unauthenticated feed may lag or be withdrawn; terms note above.
- CCIL page shows only the latest day; a missed day is gone (hence daily).

## Tests
`tests/unit/acquire/test_collect_snapshots.py`: 41 cases (identity, keys and URLs, good/bad bodies, NSE run order and anchors, weekly skip, block, market hours, weekend, dry run, honest run, config, plists, installer).

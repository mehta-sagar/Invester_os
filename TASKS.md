# TASKS — Invest OS build board

Status values: open · brief · spec · tests · build · review · sample-run · merged · blocked
Rule: one task, one branch (`task/<id>`), one PR. Steps per roadmap §5. Builder ≠ Test writer ≠ Reviewer.

## Stage 0 — Foundation

| ID | Task | Agent | Output | Status | Blocked by |
|---|---|---|---|---|---|
| S0-T0 | Templates, task board, briefs | Orchestrator | briefs/, specs/, checkpoints/, TASKS.md, PROGRESS.md | merged | — |
| S0-T1 | Repo from skeleton, folder layout from taxonomy | Builder | repo `investos`, first commit | merged (main; reports/S0-T1/REPORT.md; branch protection not possible, decision 0001) | — |
| S0-T2 | Config, logging, DuckDB setup | Builder | src/investos/core/ | merged (main 766aa26) | — |
| S0-T3 | Manifest writer: sha256, URL, fetch time, read-only raw files | Builder | src/investos/acquire/manifest.py | merged (main 2e84408) | — |
| S0-T4 | Collector base class: rate limit, retries, body check, 4 outcomes, run sidecar | Builder | src/investos/acquire/base.py | merged (main 12c834e) | — |
| S0-T5 | Check runner (`investos check`) + planted-failure harness | Builder | src/investos/check/ | merged (main 8070522) | — |
| S0-T6 | Trial registry + decision log, append-only, hash-chained | Builder | src/investos/registry/ | merged (main 788d3f1) | — |
| S0-AUD | Stage 0 audit against exit gate | Independent auditor | checkpoints/S0-AUD.md, defect list | merged (main d883bae): PASS WITH CONDITIONS | — |
| S0-FIX | Fix all stage-0 audit defects A1–A17 | Test writer → Builder | reports/S0-FIX/REPORT.md | merged | — |

### Stage 0 exit gate
1. A collector fetches one file (manifest row written, raw file read-only).
2. A deliberately broken file is rejected (body check, outcome = `rejected`).
3. A re-run fetches nothing (manifest hit → outcome = `skipped`).
4. Editing a past registry row breaks the hash chain (`investos check registry` fails).
Then: Independent auditor (strongest model, fresh context) → Sagar approves layout + start of stage 1.

## Stage 1 — Acquisition (audit condition C2 and C4 first)

| ID | Task | Agent | Output | Status | Blocked by |
|---|---|---|---|---|---|
| S1-SPEC1 | Spec change for decisions 0002/0002a: collect amendment, manifest schema v2, roots routine | Spec writer | specs/collect_base.md, specs/core_manifest.md, specs/ops_roots_routine.md, briefs/S1-T1..T3.md | merged (main e72fa38; questions resolved in each spec) | S0-FIX |
| S1-T1 | Collector amendment: access_mode, UrllibTransport, BrowserTransport interface, block policy, cross-process limiter, daily caps, per-host blocks, notifier | Test writer → Builder | src/investos/acquire/{base,access,transport}.py, core/config.py | merged (main 284fa68) | S1-SPEC1, S1-T2 |
| S1-T2 | Manifest schema v2: access_mode, request_headers, final_url, fetch_host, schema; version-aware reader | Test writer → Builder | src/investos/acquire/manifest.py | merged (main 7f61fbd) | S1-SPEC1 |
| S1-T3 | Daily roots routine: write roots, commit, push (`investos routine roots`) | Test writer → Builder | src/investos/routine/roots.py | merged (main 7824395) | S1-SPEC1, S1-T1 |
| S1-SPEC2 | Spec change: trading calendar (closing-price eras), in-file date check (outcome `rejected`), DuckDB caps for the 16 GB Mac | Spec writer | specs/trading_calendar.md, specs/collect_base.md (R34-R41), specs/core_config_log_db.md (R20-R25), briefs/S1-T4..T5.md | merged (main 9449f0f) | S1-SPEC1 |
| S1-T4 | Trading calendar: confirmed trading days, versioned closing eras, `market_close_ist`, `after_close_public_at`, `investos check calendar` | Test writer → Builder | src/investos/calendar/, config/calendar/*.csv | merged (main b4ebfe8) | S1-SPEC2 |
| S1-T5 | Date check in the collector base (`rejected`, `date_mismatch`) + `[duckdb]` config caps applied by `open_db` | Test writer → Builder | src/investos/acquire/base.py, core/config.py, core/db.py | merged (main d3b055c) | S1-SPEC2, S1-T1 |
| S1-SPEC3 | Spec: RSS poller (first real adapter), item extractor, freshness check | Spec writer | specs/collect_rss.md, briefs/S1-T6.md | merged (main 98f753d; answers 1a 2a 3a 4a) | S1-SPEC2 |
| S1-T6 | RSS poller, base `unchanged_body` hook, item extractor, adapter registry, `investos check rss` | Test writer → Builder | src/investos/acquire/{rss,registry}.py, src/investos/parse/rss_items.py, src/investos/check/rss_check.py, config/rss_feeds.csv | open | S1-SPEC3 |

| S1-SPEC4 | Spec: real-Chrome transport for the NSE feeds (Playwright, installed Chrome), per-host routing, host-down rule, smoke test | Spec writer | specs/collect_browser.md, briefs/S1-T7.md | merged (main 8277051; answers 1a-6a) | S1-T6 |
| S1-T7 | Real-Chrome transport `RealBrowserTransport`, `RssNseFeedCollector` (source `rss_nse`), host-down rule, alert coalescing; phase B re-enables the 23 NSE rows after the Orchestrator's Mac check | Test writer → Builder | src/investos/acquire/browser.py, src/investos/acquire/rss.py, config/rss_feeds.csv (phase B) | merged (review PASS WITH MINOR, D1 fixed; phase B on; live Mac 25/25) | S1-SPEC4 |

| S1-SPEC5 | Spec: real-browser history backfill (endpoint table, probe stage, window planner with adaptive splitting, resumable ledger, nightly runner, status and check) | Spec writer | specs/collect_backfill.md, briefs/S1-T8.md | spec (branch task/S1-SPEC5; 5 open questions for Sagar) | S1-T7 |
| S1-T8 | Backfill runner: `src/investos/backfill/`, browser amendments C1-C3, `investos backfill probe/plan/run/status`, `investos check backfill`, launchd plist; Mac probe and supervised night after the build | Test writer -> Builder | src/investos/backfill/, src/investos/check/backfill_check.py, config/backfill_endpoints.csv | merged (review PASS WITH MINOR; D7 fixed; D1-D6/D8-D12 next) | S1-SPEC5 |
| S1-T8G | Backfill fix round 2 G1-G9: probe session refresh, no demotion on inconclusive probe, shareholding submissionDate + G3b date-field check, capped-day inclusivity, pit end_date, results end search, block_deals cap 70 + effective cap, pit_gg/results_integrated config, integrated-filing results with paging | Test writer -> Builder -> Reviewer | src/investos/backfill/, src/investos/check/backfill_check.py, config/ | merged 5 Dec (review PASS WITH MINOR; D1-D4 fixed; D5 Low open) | S1-T8 |
| S1-T9 | NSE price archives as backfill file endpoints: bhav_legacy 1994-2024-07-05, bhav_udiff 2024-07-08+, mto 2003+; 404 = empty day; in-file date check; run after the API endpoints | One agent (light) -> short Reviewer | src/investos/backfill/archives.py + backfill, config | merged 5 Dec (review PASS WITH MINOR; D1 flake, D2 4 test gaps, D3/D4 nits open) | S1-T8G |
| S1-T11 | Government data (honest GET, daytime): AMFI NAVAll daily + NAV history 2006+ (84 AMCs x 90-day windows), NSDL FPI latest/monthly, RBI home rates + weekly supplement, SEBI newest orders; launchd daily 10:17 + hourly history; installer with smoke test | One agent (light); Orchestrator test fixes | src/investos/acquire/gov.py, ops/, config | merged 5 Dec (no separate review: additive, smoke test on install); POST archives (NSDL 2002+, SEBI paging, RBI ref-rate) next | - |
| S1-T10 | BSE as a parallel backfill group: config/backfill_endpoints_bse.csv (announcements 2002+, bhavcopy new 2024+ and legacy EQ_ISINCODE), per-group state/ledger/profile/lock, --group CLI (default nse unchanged), launchd 18:07, BSE hosts share one 2.5 s limiter key | One agent (light) -> short Reviewer -> fix agent | src/investos/backfill/, acquire/access.py, acquire/browser.py, ops/ | merged 5 Dec (review PASS WITH MINOR; D1-D3 fixed) | S1-T9 |
| S1-T12 | MF monthly portfolios (SBI, Nippon, HDFC, Mirae; links read from each AMC page) + AMFI monthly note (Apr 2018+), honest GET, byte-exact, in the gov jobs | One agent (light) | src/investos/acquire/gov_mf.py, gov.py | merged 5 Dec (Orchestrator diff check; live check = next hourly gov run); next: ICICI (real browser), UTI, Kotak, ABSL, Axis, DSP + 48 AMCs | S1-T11 |
| S1-T13 | NSE file endpoints: fo_bhav_legacy 2010+, fo_bhav_udiff 2024-07+, fo_part_oi 2015+, fo_secban 2013+, equity_list/symbolchange/namechange nightly snapshots (@oi_csv, @ban_txt, @csv_snapshot) | One agent (light) -> short Reviewer | backfill/, config | merged 5 Dec (review PASS; Low: failed snapshot not retried until next weekday; OI header test gap) | S1-T9 |
| S1-T14 | Day-one recorders: NSE option chain EOD 18:35 Mon-Fri (real Chrome, own profile, ~420 req), GIFT Nifty nseix 08:45/15:40/23:05, FRED global closes 07:50 | One agent (light) -> short Reviewer | src/investos/acquire/recorders.py, ops/ | merged 5 Dec (APPROVE WITH FIXES: D1 market-hours check only at start, D2 dry-run traceback, D3 frozen clock, T1/T2 test gaps -> S1-T14F) | - |
| S1-T16 | Delisted lists: BSE GetDelisted_ng (one call, 25,282 rows 2013-10+, about 1,700 equity delistings) + NSE delisting-orders page (137 PDFs, download next); weekly Saturday 17:20 | One agent (light); Orchestrator schedule fix | src/investos/acquire/delisted.py | merged 5 Dec | - |
| S1-T15 | niftyindices: 55 indices (broad, sectoral, factor) price 1990+, TRI 1999+, PE/PB/DY 1999+ via the site's JSON POST (NiftyTransport, honest); daily constituents with Industry; daily 18:43 | One agent (light) | src/investos/acquire/niftyindices.py | merged 5 Dec (Orchestrator diff check; smoke on install decides script vs browser) | - |
| S1-T17 | NSE ind_close_all daily all-index file (2012-04+, OHLC, PE/PB/DY; about 30-169 indices a day) as backfill file endpoint @ind_close | One agent (light) | backfill/archives.py, config | merged 5 Dec (replaces niftyindices, which stalls automated Chrome; TRI file not found) | S1-T13 |

Order: S1-T2 first (v2 reader before any v2 writer), then S1-T1 (also builds core/notify.py), then S1-T3. C3 done (reports/S0-AUD/mac_run.txt: 688 passed, ALL CLAIMS PASS). Still open: C5 (before raw passes a few GB).
| BACKLOG | Flaky test test_backfill_archives::test_night_downloads_every_weekday... (failed 3 times in full-suite runs on 5 Dec, passes alone): find the timing/order cause | Test writer | tests | open | - |

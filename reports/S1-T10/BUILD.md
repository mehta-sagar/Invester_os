# S1-T10 BUILD: BSE history as a second, parallel backfill group

Branch task/S1-T10 on task/S1-T9 66f5c15. Evidence: PROBE_BSE.md (live, 5 Dec 2026, about 25 requests, no block).

## Design (spec addendum "S1-T10 groups and BSE", J1-J6)
- Smaller, safer choice: the BSE rows are a separate table `config/backfill_endpoints_bse.csv`; the group of an endpoint is a property derived from its anchor host (not a column). No NSE row changes, so every old `row_hash` holds (the S1-T9 test pins them, and a new test pins them again).
- `with_group(cfg, "bse")` is a config view: `backfill.group = "bse"` and Chrome profile `chrome-profile-backfill-bse`. All path helpers read `cfg.backfill.group`: `state_dir` (`.state/backfill` vs `.state/backfill-bse`, so the night counter, ramp markers, block marker and clean-night marker are per group), `ledger_dir` (ledger, plan, probe.json), probe report dir, access source `backfill_probe` vs `backfill_probe_bse`, block hosts (`group_hosts`), block title. Group `nse` returns the same config object and the same paths as before: NSE keys and files are unchanged, no migration.
- Run lock: the Chrome profile lock of the group (`chrome-profile-backfill-bse.lock`).
- CLI: `--group G` on probe, plan, run, status; absent = nse. Unknown group or missing value exits 2.
- Transport: `BackfillTransport` picks hosts by group (BSE: www and api only; NSE: unchanged). New additive `page_for` option in `RealBrowserTransport` (default none): the api origin counts as served from the www page, so the cross-origin API fetch does not re-anchor on every request.
- Endpoints: `bse_announcements` (paged JSON, one calendar day per window, `{page:Table1.0.ROWCNT/50}`, `YYYYMMDD`, `DissemDT`), `bse_bhav_new` (`@csv`, `TradDt`), `bse_bhav_legacy` (`@zip_csv_named`: day from the member name, as the csv has no date column). Missing bhavcopy = HTTP 200 + BSE site page, recognised by content (`bse.is_missing_page`), stored as evidence, `empty`.
- Probes: file probe reused (origin BSE, site page = clean missing day); new `probe_daily_json` for the announcements (6 sampled days, page 1 only).
- Ops: `ops/launchd/com.investos.backfill-bse.plist.example` (18:07, caffeinate, probe then run, `--group bse`), `ops/install_backfill_bse.command` (template: real paths, bootstraps only the BSE job, prints status), example-toml access blocks.

## Files
New: `src/investos/backfill/bse.py`, `config/backfill_endpoints_bse.csv`, `ops/launchd/com.investos.backfill-bse.plist.example`, `ops/install_backfill_bse.command`, `tests/unit/acquire/test_backfill_groups_bse.py`, `reports/S1-T10/{PROBE_BSE,BUILD}.md`.
Changed: `core/config.py` (`group`, `with_group`), `backfill/{endpoints,collector,archives,planner,probe,ledger,runner,status,cli}.py`, `acquire/browser.py` (`page_for`, additive), `config/investos.example.toml`, `specs/collect_backfill.md`.
No existing test file was edited.

## Live-state effects on the Mac
NSE: none. Tonight's `com.investos.backfill` job runs `investos backfill run` with no flag = group nse = same config object, same state dir, ledger dir, probe.json, profile, hosts, block title. BSE writes only under `.state/backfill-bse`, `ledger/backfill-bse`, `reports/backfill-bse`, the raw manifest (sources `backfill_bse_*`; probe bytes in `backfill_probe` like NSE probes) and Chrome profile `chrome-profile-backfill-bse`. Before it runs: add the four `[collect.access.backfill_bse_*]`/`backfill_probe_bse` blocks to `config/investos.toml` (uncomment in the example), then run the installer.

## Request estimates (BSE history, 2.5 s)
Announcements about 40,000-60,000 (8,200 days since 2002-06-04, avg 5-7 pages), i.e. 5-8 nights at the 8,000 ramp; bhavcopy about 2,800 (under half a night); probe about 20. Because group budgets are separate, BSE does not slow NSE.

## Risks and open points
1. Empty announcement day shape is unverified (only `{}` for a range and a 38-byte page beyond the last page were seen). Handled: empty `Table` = empty; `{}` = failed (needs_review after 5). Real first night will show.
2. Legacy zip member name is assumed to carry DDMMYY (not opened live: zip not downloaded in STEP 0). If not, the probe says needs_review; fix = table row.
3. Start dates (new bhavcopy before 2024-06-28; legacy before 2018) and legacy end are unknown: floors; empty days cost one request each (about 450 wasted requests worst case).
4. 2.5 s spacing is per host (as NSE); the first request after an endpoint switch (www anchor after api fetches) is paced only by the post-anchor wait. Not a burst on one host.
5. `investos check backfill` checks the NSE group only; BSE ledger is not scanned by it (a ghost check of BSE needs a follow-up task).
6. Results/financials and corporate actions of BSE were not probed (budget); not in the table.
7. BSE announcements are all categories, not only results; row volume is large (about 14 pages on a normal day in 2026).
8. Shared `[backfill]` window means both jobs run in the same window, which is the aim; two Chrome windows run at once on the Mac (separate profiles).

## Review fixes (REVIEW D1-D3)
- D1: `acquire/access.py` gets `LIMITER_GROUPS = {www.bseindia.com, api.bseindia.com -> "bseindia.com"}`, `limiter_key(host)` and `limiter_interval(host, interval, interval_for)`. `HostLimiter.acquire` maps the host to its key first (stamp `ratelimit/bseindia.com.{last,lock}`, new files). Callers (`browser.py` `_interval` = transport/runner `pace`, `backfill/collector.py` page gate) pass `limiter_interval(...)` = max of both BSE hosts' configured intervals and 2.5 s; for every other host it returns the interval unchanged and the key is the host, so NSE, nsearchives, RBI, SEBI, AMFI, NSDL and the RSS poller keep their stamp files and timings. Item 4 of "Risks" above (pacing per host) is superseded for BSE.
- D2: the 404 reason keeps the `http 404: ` prefix (`http 404: no file for this day`); only the BSE HTTP 200 shell page says plain `no file for this day`.
- D3: test pins that rows with no `Table1` total are failed, not an empty day.
- Tests: `tests/unit/acquire/test_backfill_bse_review.py` (7).
- Scope note: `acquire/base.py` is deliberately NOT changed (guard test A37 pins it to main). Its page-1 gate still passes the host's own max(configured, 2.5) interval, but the limiter maps both BSE hosts to the one stamp, so the 2.5 s floor holds on every path; only a configured BSE interval above 2.5 s on one host would not carry to the other on that one path (the transport and the page 2..N gate use the group maximum). The one guard edit: `test_A33_base_access_and_manifest_are_not_touched` no longer lists `access.py` (changed on purpose).

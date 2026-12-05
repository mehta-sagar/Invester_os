# BUILD S1-T11: government / industry collectors

Spec `specs/collect_gov.md`, probe `reports/S1-T11/PROBE_GOV.md`, code `src/investos/acquire/gov.py` (+ one registry line, a `gov` dispatch in `cli.py`). All five sources are honest GET adapters on the base collector (byte-exact raw, run sidecar, access state, daily cap, per-host spacing).

## Built
| source | what | history depth / size | requests |
|---|---|---|---|
| `amfi_navall` | daily NAVAll.txt snapshot (1.5 MB decoded, 258 KB gzip) | forward from install day | 1/day |
| `amfi_navhist` | per AMC 90-day windows of NAV history, 84 AMCs, from 1 Apr 2006 to the last complete window | 83 complete windows now, about 6,970 requests, 1 s spacing: ~2 h of requests, run in hourly slices of 5 window groups (~420 requests) so about 17 slices (a day). Size: 3 MB for a big AMC window, much less for small and old ones: estimate 1 to 2 GB raw text | resumable (manifest + window ledger) |
| `nsdl_fpi` | `Latest.aspx` (newest day) + `Monthly.aspx` (whole month so far) | month of daily rows each day, so the daily run rebuilds history going forward only | 2/day |
| `rbi_rates` | `home.aspx` current-rates box (policy rates, FBIL FX, G-sec yields) + weekly statistical supplement `BS_NSDPDisplay.aspx?param=4` (T-bill yields, once per ISO week) | forward only | 2/day |
| `sebi_orders` | newest 25 orders of 4 listings (AO, Chairperson/Members, Settlement Board, ED/CGM) | forward only (RSS already covers new items) | 4/day |
CLI `investos collect gov [--source S] [--daily|--history|--smoke] [--dry-run] [--max-windows N]`; jobs `ops/launchd/com.investos.gov{,-history}.plist.example`; installer `ops/install_gov_job.command` (smoke test first, then plists, bootstrap, `investos check`, log under `data/ledger/.state/`).

## Not built, needs a decision (POST)
The base `Transport` is GET only. These history endpoints are POST (see probe): NSDL daily archive (`Archive.aspx`, viewstate + `txtDate`), RBI reference rate archive (`ReferenceRateArchive.aspx`), SEBI order paging and date filter (`getnewslistinfo.jsp`, answers `Invalid Method` to GET). A form POST is an honest request, so allowing `Transport.post` (still no cookies/Referer; viewstate is the page's own hidden field read by the adapter from a prior GET) looks consistent with decision 0002/0002a, but it changes the base contract: Orchestrator decides. Rough sizes if allowed: NSDL archive one POST per day since 2002 (about 6,000 business days) or one per month if the page returns the month (the probe suggests it does: asking 03-Dec returned the month's rows); SEBI AO listing 481 pages of 25 (12,029 orders) plus the other types; RBI reference rate one POST per date range. Also next: AMFI monthly portfolio disclosures (per-AMC files, findings only, not built), RBI policy repo rate history (no stable GET file found; `FS_ArchivesHistory.aspx?fn=9` not probed), FBIL (fbil.org.in) as the proper reference-rate publisher, AMFI history tail (the open window after the last complete one: up to 89 days; the daily NAVAll covers it forward from install, run history again after 90 days, or add a tail pass).

## Needs a real browser
Unknown until the Mac smoke test (`investos collect gov --smoke`; or run the installer). In the browser probe all four sites answered in-page requests. Likeliest to refuse a script: `rbi.org.in` and `sebi.gov.in` (Akamai style fronts) and `fpi.nsdl.co.in`. A block is final for the host for the IST day (base R24); do not work around it, mark the source "needs real browser".

## Risks
- Body checks were written from the probe (text seen in a browser), not from raw script responses: e.g. the RBI "As at ... of Month DD, YYYY" text, the SEBI `<td>Mon DD, YYYY</td>` cell shape and the NSDL page titles. A first-day UNREADABLE with a `check:` reason means the pattern needs adjusting (nothing wrong is stored).
- AMFI AMC table is frozen in code (84 ids from the 5 Dec page); a new AMC needs a table refresh (a new id would be silently missed).
- AMFI empty window is recognised by the ASP.NET form page marker; any other HTML is `unreadable`, so an AMFI outage never looks like "no data".
- History size on disk (1 to 2 GB) and a 3 MB window per big AMC; raw is content-addressed so identical bodies are stored once.
- The Mac must be awake: a sleeping Mac skips the daily slot (launchd coalesces to wake).
- The 5-group default per `--history` start is a CLI default; a manual full run needs `--max-windows 100`.

## Tests
`tests/unit/acquire/test_collect_gov.py` (56 tests). Four of them have bugs in the TEST file (not the code), found after the tests commit when the permission classifier blocked editing it (rule: never edit existing tests after the tests commit): (1) `run_one` runs every key of a multi-key source but scripts only one URL (A5 nsdl, A6 rbi, A7 sebi cases: 11 tests); (2) A11 counts raw files with `raw_files() == 3` but identical bodies are stored once (should be 2); (3) A14 retry test scripts only window W1 though the run also covers W2; (4) A19 calls `load_config(..., env={})`, which hides `git` from PATH, and ALSO expects active `[collect.access.*]` blocks in the example TOML, which contradicts existing tests (`test_browser_hygiene R13`, `test_collect_s1_limiter A50`, `test_rss_cycle A24`, `test_rss_hygiene R17`: the access table may only be a comment there), so the blocks are comments and A19 stays red. With corrections (1) to (3) and A19 dropped or rewritten to expect comments, a copy outside the repo (`/tmp/gp/test_gov_patched.py`) passes 55 of 56. The corrected lines are listed in the final report for the Orchestrator to fold into the tests commit.

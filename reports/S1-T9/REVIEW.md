# S1-T9 REVIEW (fresh, light pattern)

Head 66f5c15, base 79f0cc6, worktree clean before and after. Verdict: PASS WITH MINOR (no blocker, no major).

## 1. Wiring (evidence)
- Plain `investos backfill probe` (run_probe, runner.py ~799-870) loops over every endpoint with an api_path; the three new rows have one, so they are probed with `probe_file` (probe.py:739 dispatch, archives.py:probe_file). Under the same _admit/window/gate/block rules as any endpoint. About 18 extra requests.
- Plain `run`: `ordered()` (runner.py:414) = CORE_IDS then table order; the 3 rows are last in the CSV, so they run after all API endpoints. Same RunGate budget counter (killed by M7), same window, `pace` 2.5 s floor (collector uses `_FLOOR_INTERVAL_S`), same `_block`/`_mirror_block`, F10 refresh unchanged (no edits there).
- Block on nsearchives: collector records on that host, `_mirror_block` mirrors to both www hosts, `_admit` then stops the next run. Probe `on_block` records the www hosts only (consistent with `_admit`).
- BUILD.md risk 1 ("the nightly job does not probe") is stale given the real job is `probe; run`; harmless. The example plist still runs `run` only (not changed by this task).

## 2. Live safety (checked in scratch envs; the real Mac ledgers/probe.json are not reachable from this machine)
- Old rows: recomputed `row_hash()` of all 10 old rows on main vs HEAD: identical. Header unchanged; the diff only appends 3 rows.
- Old endpoints: planner change is behind `ep.is_file`, collector/probe changes behind `is_file`; `window_rows` too. No plan, ledger or manifest path changes for the old kinds. Whole old suite passes with only the 5 expectation changes.
- The 5 changed expectations (test_backfill_config 1, test_backfill_endpoints 2 (+ anchor host tuple), test_backfill_fix_round 1: 10 -> 13 rows): each reflects only the 3 added rows / nsearchives allowed. Note: the config test now wraps the nsearchives fetch in `try/except TransportError` with no else, so it would pass silently if the fetch returned (minor, D3).
- status/check: ran a scratch night with all 3 archive endpoints (one holiday 404) then `check_backfill`: ok, "3 endpoints, 0 failures, 0 warnings"; `build_status` ran without error. Check's R16 forbidden-word scan now also covers archives.py (source_files globs the package): clean. `window_rows` of a stored 404 page = 0, matches the ledger `empty` rows 0 (no rows_mismatch).
- Judging: 404 = fetched_empty + body stored as evidence (M1 killed); 401/403/429/451 are caught by the base `_block_reason` before `_judge` (M5 killed); 200 HTML or wrong-date file = unreadable/failed, not stored (tests param over 3 kinds; M2 killed); zips stored byte-exact (test compares bytes).
- Date formats (run against real shapes): "2-JAN-1995" and "02-JAN-1995" -> 1995-01-02; "2024-07-08"; MTO "Trade Date <02-JAN-2003>" with LF and CRLF; zip written to a non-seekable stream (data descriptor, flag bit 3) parsed by `safe_unzip` fine.
- Performance: planning 6,242 mto windows = 8 ms; one batch overhead (make_plan + survey + 2 ledger reads) with 3,000 ledger lines = 0.27 s per 25-window batch (about 62 s of paced requests): linear, not O(n^2). Ledger append is O(1). Survey is a dict walk.
- 0002a: grep of the diff (src, config) for stealth/webdriver/user-agent/jitter/random/impersonat/proxy/captcha/socks/mouse/keyboard/click/extra_http/init_script: no hits. URLs in the diff are only the three verified path patterns, the anchor `https://nsearchives.nseindia.com/content/RSS/Circulars.xml`, and the two origins in the anchor check. No new headers.

## 3. Mutations (scratch copy /tmp/mut, never committed)
Tests run: test_backfill_archives, _config, _endpoints.
| # | mutation | result |
|---|---|---|
| M1 | 404 no longer empty (becomes failed) | KILLED |
| M2 | in-file date check off | KILLED |
| M3 | weekend days planned | KILLED |
| M4 | archives ordered before API endpoints | KILLED |
| M5 | 403 not treated as block | KILLED |
| M6 | zip "exactly one .csv member" check off | SURVIVED |
| M7 | budget not counted for archive host | KILLED |
| M8 | extra foreign host allowed in transport | KILLED |
| M9 | MTO data line prefix wrong | KILLED |
| M10 | halted check uses www host instead of nsearchives | SURVIVED |
| M11 | `{mon}` lower/title case in URL | KILLED |
| M12 | probe confirms with 0 valid files | SURVIVED |
| M13 | HTML-200 early guard off | SURVIVED (near-equivalent: HTML then fails the zip/MTO check, only the reason prefix for the HTML streak differs) |
| M14 | zip with zero data rows accepted | SURVIVED |
| M15 | plan includes today | KILLED |
10 killed of 15 incl. 1 near-equivalent survivor; 4 real test gaps (M6, M10, M12, M14).

## 4. Suites
- Root: 3 runs. Run 1: 1 failed, 2982 passed, 5 skipped (test_night_downloads_every_weekday_byte_exact_records_a_holiday_as_empty_and_never_asks_for_a_weekend; the failure text was not captured). Run 2: 2983 passed, 5 skipped. Run 3: 2983 passed, 5 skipped.
- Non-root (su claude): 2986 passed, 2 skipped.
- The one root failure did not reproduce: that test file alone 12 times, 6 times under CPU stress, that test alone 30 times under stress: all pass. Cause unknown (see D1).

## Defects
- D1 (minor, unreproduced flake) tests/unit/acquire/test_backfill_archives.py:195 `test_night_downloads_every_weekday_...`: failed once in the first root full-suite run, passed in 50+ later runs. The run itself logged complete/7 of 7, so the failing assert was after the run (candidates: `e.assert_counter()`, or the second-night `n_fetch == n` check). Fix: run the full suite a few more times in CI with `-x --tb=long`, capture the trace if it recurs. Not a production defect as far as seen.
- D2 (minor, test gap) archives.py:39, :58, :121 and runner.py:736: no test kills M6 (a zip with 2 members or a non-csv member), M14 (zip with header and zero rows), M12 (probe must not confirm with fewer than 2 files and still not on 0), M10 (halted state on nsearchives stops only file endpoints). Scenario: a later edit weakens these checks unnoticed. Fix: 4 small tests (two-member zip -> unreadable; header-only zip -> unreadable; probe where every day 404s -> needs_review; AccessState halted on ARCHIVE_HOST -> file endpoint "halted", API endpoint not).
- D3 (nit) tests/unit/acquire/test_backfill_config.py ~85-95: `try: t.fetch(nsearchives) except TransportError: assert ...` has no failure branch if no exception is raised. Fix: `with pytest.raises(TransportError, match="fake site has no endpoint")`.
- D4 (nit, docs) reports/S1-T9/BUILD.md risk 1 says the nightly job does not probe; the real job runs `probe; run`, which does probe the new rows. Update the sentence; the manual one-off probe is then optional. BUILD risk 5 (6 failures) is stale as well: the suite is now green.
- Known and accepted (not defects): weekend-only special sessions and exchange holidays cost nothing/nothing (404 empty or not requested); legacy edges 1994-11-07 and 2024-07-05 were not live-tested (a 404 is `empty`).

No change to src or tests was made by this review.

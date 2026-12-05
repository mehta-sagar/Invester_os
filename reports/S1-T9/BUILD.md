# S1-T9 BUILD: NSE archive files in the nightly backfill

Design: specs/collect_backfill.md, section "S1-T9 archives" (H1-H8). URL facts: reports/S1-T9/PROBE_ARCHIVES.md.

Files
- config/backfill_endpoints.csv: 3 rows appended (bhav_legacy, bhav_udiff, mto). Header and the 10 old rows unchanged (old row_hash values asserted in the new tests).
- src/investos/backfill/archives.py (new): file reading/validation (zip via safe_unzip, MTO text), weekday helper, probe of a file endpoint.
- endpoints.py: opt-in file kind (`rows_path` starting `@`), day placeholders `{yyyy}{mm}{dd}{mon}`, nsearchives anchor/page accepted, `build_url` for files.
- planner.py: file endpoints plan one window per weekday.
- collector.py: `_check_file`, 404 stored as evidence and judged `fetched_empty` (ledger `empty`), `window_rows` for files.
- probe.py: `probe_endpoint` dispatches file rows. runner.py: transport allows nsearchives host; halted-check host for file endpoints.
- config/investos.example.toml: 3 commented access blocks (real_browser, daily_cap 9000).

Live-state effects: none until the three endpoints have a confirmed probe. Existing endpoints, ledgers, probes: unchanged. Archive rows come last in the table, so they run after all API endpoints.
Request estimate: about 7,900 bhav weekdays + about 5,900 MTO weekdays = about 13,800 requests (about 2 nights at 8,000), plus about 18 for the probe.

Risks
1. The nightly job does not probe. Before 18:05 run once: `investos backfill probe --outside-window --endpoint bhav_legacy --endpoint bhav_udiff --endpoint mto` (about 18 requests). Without it the run says "refused: probe not confirmed" for these three (harmless).
2. Table dates: legacy 1994-11-07 and its end 2024-07-05, MTO 2003-01-02 start (tested only 1995-01-02 / 2003-01-02 / 2024-06 / 2024-07-08). Wrong edges cost 404 `empty` days only.
3. Holidays and weekend-like special sessions (Muhurat Saturday, special Saturday sessions) are not requested (weekdays only): a possible small gap, not a failure.
4. Single anchor per endpoint (Circulars.xml on nsearchives); a block on nsearchives is mirrored to the www hosts like any block.
5. Test status: see the final report (6 failures: 2 expectation errors in my new tests, 4 old tests that assert pre-S1-T9 facts).

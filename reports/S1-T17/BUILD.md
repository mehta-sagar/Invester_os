# S1-T17 BUILD: daily all-index close file

- Probe: `reports/S1-T17/PROBE_IND_CLOSE.md`. File exists 2012-04-02 .. 2026-12-04 (not "from 2018"); 404 for holidays and for 2012-02-01 and earlier.
- Table: one row `ind_close_all` appended to `config/backfill_endpoints.csv` (21 rows; the 20 old row hashes asserted unchanged).
- Code: new file kind `@ind_close` in `src/investos/backfill/archives.py` (header, usable `Index Date` on every row, at least 20 rows); the day-equals-window rule is the existing collector rule.
- Config: commented access block in `config/investos.example.toml`. Spec: addendum S1-T17 (M1-M5).
- Tests: `tests/unit/acquire/test_backfill_ind_close.py` (red first, own commit). Four existing expectations updated in the red commit for the appended row (20 -> 21): test_backfill_fix_round.py, test_backfill_groups_bse.py, test_backfill_nse_files.py, test_backfill_endpoints.py.
- TRI file: not found, not built.
- Estimate: about 3,700 requests for the history (under half a night), then 1 per weekday.

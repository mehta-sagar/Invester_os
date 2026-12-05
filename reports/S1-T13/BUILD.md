# S1-T13 BUILD: more NSE files in the nightly backfill

Table: 7 rows appended after the 13 (20 total); every old row_hash unchanged (asserted). Day files: fo_bhav_legacy, fo_bhav_udiff (existing `@zip_csv`), fo_part_oi (`@oi_csv`), fo_secban (`@ban_txt`). Snapshots: equity_list, symbolchange, namechange (`@csv_snapshot`, `Endpoint.is_snapshot`, one window per night = last completed weekday, probe = 1 request).
Code: archives.py (3 parsers, snapshot probe), endpoints.py (`is_snapshot`), planner.py (snapshot plan), collector.py (no day check for snapshots). Spec addendum K1-K6. Evidence: PROBE_NSE_FILES.md.

Known test defect (mine; not editable after the tests commit): 5 cases in `tests/unit/acquire/test_backfill_nse_files.py` fail because of wrong fixtures, not code. Exact change:
1. `snap_body`: for `symbolchange` and `namechange` change `range(2 + v)` to `range(3 + v)` (so 4 rows at v=1, 5 at v=2 like equity_list).
2. `test_snapshot_plan_...`: replace the two lines using `date(2026, 12, 4)` as today (and Dec 3 as the window) by
   `assert got(date(2026, 12, 5)) == [(date(2026, 12, 4), date(2026, 12, 4))]` and
   `assert plan_windows(ep, P, date(2026, 12, 5), done=[WindowKey("equity_list", date(2026, 12, 4), date(2026, 12, 4))]) == []`
   (equity_list starts 2026-12-04, so Dec 3 is before the start).
Verified on an untracked copy with both changes: 44 of 44 pass.

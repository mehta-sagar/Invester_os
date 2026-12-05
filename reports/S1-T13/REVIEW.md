# S1-T13 review (light)

Head reviewed: bac9ea5 (base main ce55695). Reviewer: fresh review agent.

## Verdict: PASS (merge-ready), 2 low findings, none block tonight's run

## Checks
1. Existing behaviour: the 13 old rows are untouched (7 rows appended, header unchanged; the S1-T9 and BSE tests that assert the old row hashes pass). `collector.py` diff is one condition (`not ep.is_snapshot and days != {w.start}`), `planner.py` adds a snapshot branch ahead of `is_file` only for `@csv_snapshot`, `archives.py` adds three kinds and a snapshot-only branch in the probe; `@zip_csv`/`@mto_dat`/API paths and the BSE group are not edited. The new rows share the NSE group (same host, so same night budget, spacing and block state as the old NSE rows) and come after the old ones in the table.
2. Orchestrator test fixes (bac9ea5): only expectation edits (row counts 13 -> 20, the table-order slice, the id catalogue, snapshot plan dates and a fixture row count). No assertion was weakened for the old rows.
3. `@oi_csv`: regex reads "as on Dec 04, 2026", "Jun 03,2024" and the doubled-quote title; requires the `Client Type` line and at least one data row; day must equal the window day. `@ban_txt`: reads "04-DEC-2026:" and "02-January-2013,"; counts `<n>,<SYMBOL>` lines; zero rows valid; 404 is `empty` via the existing file path; HTML/empty body is unreadable. `@csv_snapshot`: header column and at least one row; the day check is skipped in collector and probe. All match PROBE_NSE_FILES.md.
4. Snapshot plan: one window (last completed weekday, stepped back over a weekend); no explosion; skipped when the day is already in the ledger; a changed night is stored as a new body; probe is one request.

## Defects
- LOW, `src/investos/backfill/planner.py:93-97`: the snapshot is skipped when its day has ANY non-`planned` ledger line, including `failed`/`blocked`. A snapshot that failed or was blocked on Sat for window Fri is not retried on Sun or Mon (same window day Fri); the next copy is Tue's. Harm is small (a snapshot is today's file, superset history). Fix: treat only `fetched`/`empty` (DONE_EVENTS) as done for the snapshot skip.
- LOW, same lines: Sat, Sun and Mon nights all map to the window Fri, so only one copy is stored over a weekend (spec K3 says this, so not a bug; noted for the nightly change-diff expectation).

## Mutations (scratch copy in /tmp, never committed; run on nse_files + archives + groups_bse tests)
| mutation | result |
|---|---|
| OI regex requires space after comma | killed |
| OI skip `Client Type` header check | SURVIVED (low: no test with a missing header and otherwise valid body) |
| OI accept no data rows | killed |
| ban month mapping wrong | killed |
| ban reject zero rows | killed |
| snapshot header-column check off | killed |
| snapshot accept zero rows | killed |
| snapshot plan no weekend step-back | killed |
| snapshot plan ignores ledger | killed |
| collector day check skipped for everything | killed |
| collector day check applied to snapshots | killed |
| probe snapshot not limited to the last day | SURVIVED (equivalent: URL has no day, still one request; only the filed day differs) |
| old row text changed (row_hash) | killed |
11 of 13 killed; the 2 survivors are minor.

## Suites
- root: 3126 passed, 5 skipped.
- non-root (claude, HOME=/tmp): 3129 passed, 2 skipped (3 more run as non-root: permission-dependent tests).
- worktree clean before this file.
- `git merge-tree --write-tree origin/main HEAD` (main with S1-T10 BSE and S1-T11 gov): clean, rc 0, tree 71cccbdd8b6ee7f27585f34aa024e963ad39111c, no conflicts.

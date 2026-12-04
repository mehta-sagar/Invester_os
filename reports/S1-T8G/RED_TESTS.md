# S1-T8G red tests (test writer)
Branch task/S1-T8G. File: `tests/unit/acquire/test_backfill_fix_round2.py` (52 tests) + spec addendum "Fix round 2 (G1-G9)" in `specs/collect_backfill.md`.

## Numbers
- Current code: new file 33 failed, 19 passed (passing ones are regressions that pin existing behaviour: G1 403 block, G2 no-previous / old-needs_review / edited-row / real-evidence / block, G3 probe takes the table field + the retry of failed windows, G4 real ambiguity, G5 probe finds pit_gg's first date, G6 no-data, G7 effective-cap-absent safety net, G9 malformed placeholders are refused (today by the unknown-placeholder rule), G3b "table field still wins"). Full suite: 33 failed, 2909 passed, 5 skipped (all failures in the new file).
- Reference implementation (scratch only, patch `/home/claude/scratch/S1-T8G-ref.patch`, tree `/tmp/ref`): full suite 2940 passed, 7 skipped, 0 failed (7 skipped there vs 5 in the worktree: a copy without a git checkout; not investigated).
- Deliberate breakages (all caught): identical-pages check removed, rows==totalCount check removed, G2 keep-confirmation disabled, session_stale streak disabled, G3b "table field wins only if it passes" weakened.

## Changed existing tests
1. `test_backfill_fix_round.py::test_F1g_the_shipped_table_carries_pit_gg_and_results_integrated`: `assert ri.api_path == "" and ri.status == "to_probe"` became `assert ri.status == "to_probe"` (G9 fills the api_path; the new test pins the exact path).
2. `_backfill_helpers.py` (helper, additive): `EpData` gets `page_size`, `page_ignored`, `total_hook`, `page_log`; `World.handle` passes `page=`; `rendered_access()` also lists `pit_gg` and `results_integrated`.
No other existing test changes were needed with the reference implementation.

## Diagnoses
- **G7 block_deals "inconsistent rows in an audit".** The message is the F11 "missing" verdict (runner `_audit`): a row of one of the two audit halves (`.../a`, `.../b`, fetched right before) is not in the whole window, i.e. the whole was silently truncated. block_deals has `row_cap` empty in the table and the probe's single reference month shows no repeated count, so `probe.row_cap` is None; with no cap known the collector never marks a window `incomplete` (F4 only guesses at round counts >= 100; 70 is not one), so a 7-day window of an older, dense period that the API cuts at 70 is stored as `fetched`, and the audit (triggered for any window with rows >= half of `max_safe_rows` when no cap is known) then finds half rows missing. It is a code gap, not a data inconsistency: bulk_deals on the same API has a cap of 70 (table), block_deals' note says "cap of about 70". The reproducing test (`G7_a_window_at_the_cap...`) uses a hidden cap of 70 with 12 rows a day; it fails today with exactly `needs_review: inconsistent rows in an audit`. Fix: effective cap = probe cap else table cap (+ `block_deals.row_cap=70`, assumed). Unproven without the Mac's block_deals ledger; if the live audit still fails after the fix the cause is another query-dependent row field (open question 1).
- **G6 results "no data after 2014-12-21".** `last_date_with_data` takes ONE 7-day window per year at the start date's anniversary (1-7 Jan), and stops at the first empty one (`hi`), then bisects months/weeks inside the previous year. Results are filed in seasons (Feb, May, Aug, Nov), so 1-7 Jan of 2015 is empty while Aug 2015 has 315 rows: the walk stops at 2014 and returns Dec 2014. With no January data at all it fails with "last date unknown". Tests: seasonal rows (January weeks full only to 2014), an isolated single day in 2019, a sparse day-of-month pattern. Fix: backward scan from today in contiguous 92-day windows (spec G6).

## Readings (see the spec for the full text)
G2 inconclusive = only reason is a transport stop; probed_at is not refreshed. G4 capped = table row_cap. G3b candidates are checked on the three inclusivity windows. G9: `{page:<total path>}` + literal `size=N` in api_path (no new CSV column, hashes of other rows unchanged), pages 2..N stored under `<window key>/p<n>` before page 1, ledger `rows = totalCount`. G9 CSV `date_field` empty, `to_inclusive` empty, `params` is `from_date={from}&to_date={to}`.

## State touched (for the Builder's BUILD.md)
CSV edits change the row_hash of shareholding, pit, block_deals and results_integrated: their stored probe entries stop matching and the 18:05 probe re-measures them (G2 keeps a confirmation only for the SAME hash, so these four are refused until re-probed, by design). No ledger/plan schema change; paged windows add manifest keys `.../p<n>`. `ProbeResult.inconclusive` must not be written to probe.json.

## Questions
1. block_deals cap: is 70 right? (inferred from the shared API; the live audit decides.)
2. results_integrated: will NSE accept windows of 14 and 31 days (the probe ladder asks)? Untested per the Orchestrator; the probe reports needs_review if not.
3. Should the evening probe also be skipped when 3 session failures happened the night before? (not in scope; G1 stops within a probe run only.)

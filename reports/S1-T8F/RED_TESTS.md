# S1-T8F red regression tests (28 Nov 2026)

Spec: `specs/collect_backfill.md`, section "Fix round S1-T8F" (F1-F9). New file: `tests/unit/acquire/test_backfill_fix_round.py` (70 test items, 47 functions). Run: `PYTHONPATH=src python -m pytest -q -p no:cacheprovider`.

## Counts (run as root, the worktree at the test commit)
- Before the fix (this commit): 211 failed + 65 errors, 2578 passed, 5 skipped. Of these, 57 are new tests, 219 are older backfill tests that go red only because the table header now has the `end_date` column (`HEADER` in `_backfill_helpers.py`); they turn green when the Builder adds the column to `endpoints.py` and `config/backfill_endpoints.csv`. 13 new tests already pass: the planted-refusal tests (bad `end_date`, empty `api_path` with a non-probe status) pass only because the old loader rejects the 17-column header.
- Reference fix (throwaway, `/home/claude/scratch/S1-T8F-ref`, never committed): 2851 passed, 8 skipped (root, includes the 32 git-hygiene tests, which need a git repo). As `claude`: only 3 git-ownership failures of the scratch dir, none in backfill.

## New tests, by defect
| defect / rule | tests (name prefix) | red before |
|---|---|---|
| D1 F1 end_date, empty api_path, last date, eras, status, shipped rows | `test_F1a/b/c/d/e/f/g/h` | yes |
| D2 F2 floor 1990, 1995 start, walk-back stops, month-before check | `test_F2_*` | yes |
| D3 F3 one refresh, second 401/403 is a block, anchor refused, first response after anchor, renewal, 429/451, probe unchanged | `test_F3_*` | yes (hook-driven) |
| D4 F4 round counts without a cap: unsplittable, split, other counts stored, status max rows | `test_F4_*` | yes |
| D5 F5 `--endpoint`, `--dry-run`, unknown id | `test_F5_*` | yes |
| D6 F6 ramp only after a clean night | `test_F6_*` (2 red, 1 guard) | yes |
| D8 F7 no-progress stop, hang guard fixture | `test_F7_*` | yes |
| D11 F8 window vs market hours | `test_F8_*` | yes |
| D9 F9 (a) one done line, (b) no manifest row, (c) 60 request limit and wiring, (d) audit less marks probe, (e) ledger lock | `test_F9a..e` | (a), (b), (e) pass on current logic (gap tests); (c), (d) red only through the header change |

Mutation check on the reference (each run against the new file): M41 (done line without a manifest row), N05 (limit 60 off), N06 (audit less no mark), N07 (flock removed) and the F7 no-progress guard removed are all caught (the F7 mutation by the 60 s alarm). M07 (repair appends duplicates) survives: the state check in `_repair` is redundant, windows in a batch never have a done line, so F9a stays as a regression test only. D10 and D12 not touched, `--headless` not added.

## Existing tests changed (each required by a fix)
- `_backfill_helpers.py`: `HEADER`/`COLS` gain `end_date` after `start_date` (F1a); `table_row` default `end_date`; `EpData.latest` (additive).
- `test_backfill_endpoints.py`: shipped table test now expects the ten rows (F1g); shipped path test allows an empty `api_path` for to_probe/disabled rows (F1c); row-hash test adds the `end_date` cell (F1a); plant `start_date_1999` becomes `start_date_before_1990` (F2).
- `test_backfill_collector.py::test_A15_without_a_cap_a_big_window_is_stored`: 500 rows becomes 501 (500 is a round count, untrusted without a cap, F4).
- `test_backfill_runner_events.py`: `test_A30_a_block_on_the_5th_window...` for 401/403 injects two 403 in a row and expects 6 fetches and 2 anchors (429/451 unchanged); `test_A30_a_block_on_the_com_host...`, `test_A38_null_notifier...`, `test_A38_a_notifier_failure...` inject the 403 at fetches 2 and 3 (F3).
- `test_backfill_hygiene_cli.py::test_CLI_run_returns_3_on_a_block` and `test_backfill_runner.py::test_S1_a_block_on_night_one_keeps_the_low_step...`: 403 at two fetches in a row (F3).
- `tests/unit/acquire/conftest.py`: autouse SIGALRM guard (60 s) for modules named `test_backfill*` (F7).
- Spec changes outside the addendum: none. `config/backfill_endpoints.csv` and `src/` untouched (Builder's job).

# Review S1-T8F (fix round for S1-T8) - fresh reviewer, 28 Nov 2026

Tests 6ca90c6, build ec2a0a5. src/ and tests/ unchanged by this review. (GRAPH_REPORT.md does not exist in the worktree; skipped.)

## Verdict: PASS WITH MINOR
F1-F9 are all implemented and each has named tests (`test_F1..F9` in `tests/unit/acquire/test_backfill_fix_round.py`). No critical or medium defect. Two Low gaps (D1 spec gap, D2 test gap). 26 of 28 mutation probes caught; the 2 survivors are boundary tests, plus one equivalent mutation.

## Suites
- Root: `2854 passed, 5 skipped` (104 s). Skips: 2 Mac smoke tests (INVESTOS_BROWSER_SMOKE) and 3 root-mode tests (chmod/dir modes do not restrict root).
- Non-root (claude): `2857 passed, 2 skipped` (111 s). Only the 2 Mac smoke skips.
- 5 vs 8 skips against the reference: 8 + 2851 = 5 + 2854 = 2859 tests in both. The reference ran in a non-git scratch dir, where 3 git-work-tree tests (`test_browser_transport.py:800`, `test_browser_hygiene.py:228` and a third of the git-hygiene group) skip with "not a git work tree"; here (a git worktree) they run and pass. Benign, no test lost.

## F1-F9 trace
- F1a end_date column after start_date, in `cells()`/row_hash, validated (ISO, >= start): endpoints.py. F1b planner.py:84. F1c empty api_path only for to_probe/disabled (endpoints.py:107), `requestable` property, run refuses (runner.py:678), probe skips (runner.py:774), CLI dry-run skips it. F1d `last_date_with_data` (probe.py, year steps, months, weeks; only after `_NoRecentRows` and no end_date; reason "no data after <date>"), ProbeResult/probe.json/status. F1e `self.today = min(now_ist, end_date + 3d)`. F1f status JSON and `end <date>` text. F1g shipped CSV: ten rows, all to_probe, `pit_gg` start 2025-01-01, `results_integrated` empty path (no URL invented).
- F2 MIN_START 1990, corporate_actions at 1995-01-01, walk-back 39 steps stopping at the first empty year or the floor, `_confirm_before` floor 1990.
- F3 runner.py RunBrowser.fetch/_get: one refresh via `set_anchor` (gated, counted, spaced), `_first` flag from the gate's anchor counter makes a 401/403 right after any anchor a block; the second response is final; 429/451 are not in the refresh condition; probe path unchanged.
- F4 collector.py:67 per-window `page_limit`; status `max_window_rows`.
- F5 cli.py `--endpoint` (repeatable, unknown id exit 2 with known list), `--dry-run` (no browser, no write; skips non-requestable).
- F6 runner.py:717 marker only on clean status and no stopped/error endpoint.
- F7 runner.py no-progress check (request counter and ledger line count); conftest SIGALRM guard.
- F8 config.py:287.
- F9 gap tests a-e present.

## Defects
- **D1 Low (spec gap): a wrap-around window that covers market hours is accepted.** core/config.py:287 tests `ws < "16:30" and we > "08:30"`, which is literally the spec rule but only right when ws <= we. `window_start=20:00, window_end=09:00` (overnight, covers 08:30-09:00 every day) and `16:30-23:00`-style wraps are accepted; verified with `_parse_backfill({"window_start":"20:00","window_end":"09:00"})`. Also, whether the runtime nightly check honours a wrapping window is not exercised here. Fix: if ws > we, refuse when `we > "08:30"` or `ws < "16:30"`. Regression test: config with 20:00-09:00 raises ConfigError naming market hours; 22:00-06:00 still loads.
- **D2 Low (test gap): two boundaries unpinned** (mutations P4c and P9c below). No test has data back to the 1990 floor (the `c < MIN_START: break` in probe.py:441 is never reached), and no test uses a window start between 15:30 and 16:30. Regression tests: probe with rows in every year back to 1989-12-31 must stop at 1990-01-01 without error; config 16:00-23:00 must be refused and 16:30-23:00 accepted.
- Note (not a defect): `unusable_reason` already refuses a row without a confirmed probe, and an empty-path row can never be probed, so the explicit `requestable` check in `_Run` (runner.py:678) is defence in depth (mutation P2a equivalent). The probe-side skip and the zero-request tests are real.

## row_hash and the earlier probes
Adding the `end_date` cell changes `row_hash()` for every row: e.g. announcements `f4b21108` (cdd784f) becomes `2fbb1573`, bulk_deals `a5463faf` becomes `17472929`. `probe.json` is bound to the hash (probe.py:125), so the five confirmed probes of 28 Nov (announcements, shareholding, bulk, block, board_meetings) are all invalid and `run` refuses them. Expected (F1a, R3). **The Mac must re-probe all rows** (`backfill probe`, about 320 requests, or per endpoint with the new `--endpoint ID`), then a human copies `last_date_with_data` into `end_date` for `pit` and `results` and re-probes those two.

## Mutation table (28 probes; each run against `tests/unit/acquire/test_backfill_*.py`, -x)
| id | mutation | result |
|---|---|---|
| P1 | planner plans past end_date | caught F1b |
| P2a | run uses the unusable check for all rows (requestable check dropped) | survived, equivalent (see note) |
| P2b | probe requests an empty-path row | caught F1c |
| P2c | loader accepts empty path for any status | caught F1c |
| P3 | results_integrated URL invented in the CSV | caught F1g |
| P4 | start floor back to 2000 | caught A1 shipped table |
| P4b | `_confirm_before` floor 2000 | caught F2 |
| P4c | walk-back floor break removed | SURVIVED (D2) |
| P5a | refresh repeated up to 3 times | caught F3 second 401/403 |
| P5b | 429 refreshed | caught F3 429/451 |
| P5c | refresh also right after an anchor | caught F3 first response |
| P5d | no refresh at all | caught F3 |
| P5e | 401/403 after the refresh turned into a non-block (500) | caught F3 |
| P6 | F4 guard off | caught F4 |
| P6b | 50 treated as round | caught F4 |
| P6c | 1001 treated as round | caught F4 |
| P7 | ramp marker written on any night | caught F6 |
| P7b | ramp marker ignores `stopped` | caught F6 |
| P8 | no-progress guard removed | caught F7 (via the 60 s alarm, no hang) |
| P9 | window overlap accepted | caught F8 |
| P9b | window end threshold 09:30 | caught F8 |
| P9c | window start threshold 15:30 | SURVIVED (D2) |
| P10 | end_date left out of row_hash | caught A1 row-hash test |
| P11 | probe "recent" not relative to end_date | caught F1e |
| P12 | last_date probe skipped | caught F1d |
| P13 | unknown `--endpoint` accepted | caught F5 |
| P14 | status `max_window_rows` zero | caught F1f |
| P15 | end_date before start accepted | caught F1a |
Worktree restored after every probe (`git status` clean).

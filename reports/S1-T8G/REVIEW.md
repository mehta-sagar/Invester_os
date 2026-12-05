# S1-T8G review (fresh reviewer, 4 Dec 2026)
Head reviewed 7c62a36 (tests base adcb401). Worktree clean when the suites ran; mutations were done in a scratch copy `/tmp/rev` (tar of the worktree without .git), nothing committed.

## Verdict: PASS WITH MINOR
Every G item (G1-G9, G3b) is implemented as the spec says and reaches the production path. `investos backfill probe|run` (`cli._run`) builds `make_transport()` (a `BackfillTransport`, which has `set_anchor`, `pace`, `page_origin`, `api_origin`) and hands it to `run_probe` / `run_backfill`; `probe_endpoint` gets that same object, so `_Probe._refresh_and_retry` finds `set_anchor` and `pace` there and does not silently skip the refresh (the past "not wired into the CLI" failure). The runner path gets the paged collector through `make_collector_class` -> `RunBrowser` -> transport -> `_GatedSession.fetch` -> `RunGate.hit()`, so pages 2..N count against the night budget; `RunStop` is a BaseException and passes through `_judge`'s `except Exception`. The tests drive the real `make_transport` with a fake driver (`_backfill_helpers.tr()`), not a stub. No High defects; the Medium and Low items below are a follow-up and a test-hardening list, none blocks the 18:05 IST run.

## Defects
- **D1 Medium. G7 not applied everywhere the cap is read; already-stored capped windows are not reopened.** `src/investos/backfill/planner.py:53` (`cap = probe.row_cap`) and `src/investos/check/backfill_check.py:150-153` (`cap_window_trusted`) still use only the probed cap; the table cap (block_deals 70) is applied only in the collector `page_limit` and the runner audit trigger. Scenario: the CSV note says two stored block_deals windows hold exactly 70 rows; they are `fetched` in the ledger, are never re-fetched, and the nightly check cannot flag them because `probe.row_cap` is None for block_deals. Truncated rows stay as "complete" data. Fix: effective cap `probe.row_cap or ep.row_cap` in `check` and `planner`, and a one-off pass that re-opens (or at least fails in check) `fetched` windows with `rows >= cap`.
- **D2 Low. Tests do not cover several guards (mutation survivors, section below).** The code is right in each case; the tests would not notice a regression: pages 2..N date check, `MAX_PAGES`, daily cap / access state on pages (`_gate`), `_calls` count, G4 "any of the three requests capped", G6 floor, G2 "entry must be confirmed" (a `needs_review` entry + inconclusive would report `confirmed`), G2 "an earlier real reason makes it conclusive", `_is_page` in the check module (no test with `/p<n>` keys and no ledger line), G3b "unparsed value counts as outside", F4-guess table-cap exemption. Fix: add one test each (list in the table).
- **D3 Low. `_fetch_page` swallows the gate's `_Stop`.** `collector.py` `_fetch_page`: on daily cap or access-state refusal for page n it returns UNREADABLE, so the window gets a `failed` ledger line (counts toward MAX_FAILED) instead of the clean abort the base gives for page 1. No request is sent; the next window's page 1 aborts properly. Fix: re-raise the `_Stop` (or set `_deny_reason`) so the run stops without a failed line.
- **D4 Low. Probe retry not counted in `_Probe.n`.** `probe.py` `_refresh_and_retry` does not increment `self.n`, so the per-endpoint limit of 60 undercounts the retry (the night budget counts it, via the gate). Worst case 3 extra requests an endpoint. Fix: `self.n += 1` before the retry fetch.
- **D5 Low. Pages 2..N skip two base checks.** No `content-encoding` check and no 5xx retry (a flaky page n fails the window, and the retry on a later night re-fetches pages 1..n-1; bounded by MAX_FAILED, not hammering). Fix (optional): same encoding check as the base; document the amplification.
- **D6 Info. First night after deploy** shareholding, pit, block_deals, results_integrated have a new row_hash, so G2 protects none of them: if the 18:05 probe hits network errors on them they become `needs_review` and are refused (as BUILD says). G1 should make this unlikely. Not a code defect.
- **D7 Info. Deviations.** (1) `backfill_check.py` edit: acceptable and necessary (otherwise every paged window fails `rows_mismatch`/`unrecorded_fetch`); logic read and correct, only its test coverage is thin (D2). (2) `MAX_PAGES = 200`: acceptable (a bad total costs 0 extra requests, at most 200 per window); untested. (3) private imports `_Stop`, `_FLOOR_INTERVAL_S` from `acquire.base`: acceptable (same package family), but a rename in base breaks it at import time; the suite would catch that. (4) separate probe refresh helper: acceptable, leaves the F10 path untouched; it differs in not setting a dead-url/streak (the streak is in `run_probe`).

## Live-safety review
- Re-fetch of completed windows: none. Done windows are skipped by key as before; shareholding's 1,033 `failed` windows are retried by the existing survey rule once the probe (submissionDate) confirms.
- Overwrite of stored data: none. The manifest is append-only; a crash after pages 2..N and before page 1 leaves orphan `/p<n>` entries and a re-run appends again (no error). The check could report those orphans as `unrecorded_fetch` until the window is fetched (Info).
- Old state: probe.json schema, ledger and plan are unchanged; `ProbeResult.inconclusive` is popped in `to_json`; `load_probe_file` entries written by the old code load as before. A paged window only adds `/p<n>` keys. No crash path found on old state.
- 4x retries / hammering: G1 is one anchor + one retry then `_TransportStop`; 3 in a row stops the probe (`session_stale`, exit 0). Pages go through the gate, limiter (2.5 s floor), `RunGate.hit` and the collector's cap counter. 401/403/429/451 take the old block path with no refresh (mutation "refresh on block" killed).
- Night budget: honoured for every page (see wiring); a budget stop in the middle of a window discards pages 2..k (nothing stored, re-fetched next night): a waste, not a hazard.
- Block misclassification: a block status on page n is recorded by the base `_record_block` and returned as `blocked http N`; the runner classifies on that prefix (runner.py:555) and raises `_block`, so it is a block, not a `failed` window.
- Probe on the new endpoint: the ladder will ask 14 and 31 day windows of results_integrated; a non-block error status gives `needs_review`, not a block (spec says so).
- 0002a: `git diff ae97cd9..HEAD -- src config | grep '^+'` for jitter/random/stealth/user-agent/impersonat/webdriver/fingerprint and any `http(s)://` literal: no hits. Only one NSE URL was added (results_integrated), copied from the Orchestrator's network-log findings; no invented URLs, no timing change.

## Mutation probes
42 single-line breakages, one at a time in `/tmp/rev`, tests run: `tests/unit/acquire/test_backfill_*.py` and `tests/unit/check` (605 passed, 4 skipped clean). First pass used an incomplete copy (the A35 plist test failed on the baseline) and was discarded; the table is the clean rerun. **27 killed, 15 survived.**

| # | Mutation | Result |
|---|---|---|
| 0 | G2 drop row_hash match | killed |
| 1 | G2 drop `status == confirmed` | SURVIVED |
| 2 | G2 inconclusive for any stop (not only transport) | killed |
| 3 | G2 inconclusive even with an earlier reason | SURVIVED |
| 4 | G2 never inconclusive | killed |
| 5 | G1 two retries | killed |
| 6 | G1 no refresh | killed |
| 7 | G1 no re-anchor | killed |
| 8 | G1 refresh on a block status | killed |
| 9 | G1 streak 4 instead of 3 | killed |
| 10 | G1 streak never resets | killed |
| 11 | G1 streak always reset | killed |
| 12 | G4 cap skip off | killed |
| 13 | G4 only the (d,d) window checked | SURVIVED |
| 14 | G4 `>` instead of `>=` | killed |
| 15 | G4 ignore `to_inclusive` | killed |
| 16 | G6 stop at first empty window | killed |
| 17 | G6 no floor | SURVIVED |
| 18 | G6 window 30 days | killed |
| 19 | G6 return hit end, not last week | killed |
| 20 | G7 collector ignores table cap | killed |
| 21 | G7 F4 guess ignores table cap | SURVIVED |
| 22 | G7 audit trigger ignores table cap | killed |
| 23 | G7 table cap overrides probe cap | killed |
| 24 | G9 rows == totalCount off | killed |
| 25 | G9 identical pages off | killed |
| 26 | G9 MAX_PAGES huge | SURVIVED |
| 27 | G9 pages skip `_gate` | SURVIVED |
| 28 | G9 `_calls` not counted | SURVIVED |
| 29 | G9 page interval 0 | SURVIVED (the transport's own 2.5 s floor still holds; equivalent in practice) |
| 30 | G9 pages 2..N not stored | killed |
| 31 | G9 page dates unchecked | SURVIVED |
| 32 | G9 block on page n not recorded by the collector | SURVIVED (the runner's `_block` records it too; redundant) |
| 33 | G9 audit not skipped for paged | SURVIVED |
| 34 | G9 repair recount `len(rows)` | killed |
| 35 | G9 check rows from `len(rows)` | killed |
| 36 | G9 check reports `/p<n>` as unrecorded | SURVIVED |
| 37 | G9 `_is_page` ignores ledger base | SURVIVED |
| 38 | G9 probe count = `len(rows)` | killed |
| 39 | G3b table field wins unconditionally | killed |
| 40 | G3b no stop when no candidate passes | killed |
| 41 | G3b unparsed value counted inside | SURVIVED |

Not mutable by a one-line change: storage order (pages before page 1). The code does it (`check_body` stores 2..N, the base stores page 1 afterwards) and test `...p2` asserts the keys exist; the order itself has no failing probe. Pages-count-against-night-budget is structural (transport gate) and was checked by reading, no mutation exists for it.

## Suites (worktree clean, `git status --short` empty)
- Root: 2942 passed, 5 skipped.
- Non-root (`su claude`): 2945 passed, 2 skipped.

# S1-T8G — backfill fix round 2 (4 Dec 2026)

Base: main 954a475. Spec: specs/collect_backfill.md (add an addendum "Fix round 2 (G1-G7)"). Pattern: Test writer (red first,
reference impl NOT committed) -> Builder (may not edit tests) -> fresh Reviewer. Read /home/claude/repo_graph/graphify-out/GRAPH_REPORT.md
if present, the spec, src/investos/backfill/{probe,runner,endpoints,collector}.py and tests/unit/acquire/test_backfill_*.py first.
Rules: 0002a (no stealth/impersonation/jitter); never guess an NSE URL; a semantics change to state or keys must migrate existing state.

## Live evidence (Mac, nights 28 Nov-4 Dec, 0 blocks)
- Nights 3-6 were near idle (400-800 req): the evening PROBE gets "network error" (stale Chrome session, same cause as night 1)
  and marks announcements/pit/pit_gg/corporate_actions/shareholding needs_review, so the RUN refuses them. F10's one-refresh-on-
  transport-error exists only in the run path (runner.py), not in probe.py.
- shareholding: 1,033 windows failed "date outside window: 2026-12-02 not in 2026-12-01..2026-12-01". The probe picked
  date_field=broadcastDate. Measured on all stored shareholding rows (probe + backfill raw, 36,778 rows): submissionDate inside
  the requested from/to window 36,778/36,778; broadcastDate 35,098/36,778; date 1,651/36,778. So the API filters on submissionDate.
- bulk_deals probe: needs_review "ambiguous inclusivity: day 2026-12-01 has 70 rows alone, 0 in the window ending on it and 70 in
  the window starting on it". 70 = row_cap; a capped day cannot decide inclusivity.
- pit (old /api/corporates-pit): "no data after 2026-05-07"; pit_gg covers after. pit_gg start 2025-01-01 in the CSV: check
  against the probe's earliest date logic (no change if the probe already finds the first date itself).
- results: probe says "no data after 2014-12-21", but a browser test on 28 Nov got 315 rows for an Aug 2015 week. The end-date
  search is suspect (e.g. it gives up on the first empty window / Quarterly period param / week sampling).
- block_deals (4 Dec run): needs_review "inconsistent rows in an audit" right after split windows ".../a", ".../b" were fetched.
  Not yet diagnosed: find the cause in code (audit of split parts vs whole? F11 superset rule only applied to some path?).
- The repo config/investos.example.toml lacks [collect.access.backfill_pit_gg] (the Mac config has it by hand:
  access_mode real_browser, daily_cap 9000, like the other backfill_* blocks).

## Items
- G1 Probe session refresh: on a transport/network error the probe does ONE anchor refresh (same mechanism as F10 in runner.py,
  reuse it, no 4x retries) and retries that request once. Stop the probe for the night after 3 consecutive session failures
  (session_stale), like F10.
- G2 No demotion on inconclusive probes: if an endpoint's probe result is only network errors (inconclusive), it must NOT
  become needs_review when a previous confirmation exists whose row_hash still matches the current CSV row: keep the last
  confirmation (status stays confirmed, log probe_inconclusive with the reason). With no previous matching confirmation it
  stays needs_review as now. Real evidence (no data, ambiguity, a block) still demotes.
- G3 shareholding: date_field=submissionDate in config/backfill_endpoints.csv (the probe must use the CSV value when present in
  the rows). Failed "date outside window" windows must be retried automatically (they are failed, not done): verify.
- G4 bulk/block inclusivity: days whose row count equals row_cap are skipped by the inclusivity check; choose another
  uncapped day; if none, inconclusive (not ambiguous) and use the CSV to_inclusive if set.
- G5 pit end_date 2026-05-07 in the CSV (F1d: the Orchestrator copies probed last_date_with_data; this is that copy). Check
  pit_gg start.
- G6 results end-date search: write a test that reproduces "no data after 2014-12-21" when data exists in 2015 (e.g. a gap of
  empty weeks then data), fix the search so a run of empty windows does not end it early (bounded, documented rule).
- G7 block_deals audit "inconsistent rows": diagnose, write a red test reproducing it, fix if it is a code bug (record if it is
  real data inconsistency).
- G8 Example toml: add [collect.access.backfill_pit_gg] like the other backfill_* blocks; a test checks every endpoint in the
  CSV with an api_path has its access block in the example toml.
- State: if any change alters row_hash or state keys, existing state on the Mac must keep working (probe re-runs nightly at
  18:05 anyway); write which state the change touches in the report.

Out of scope: results_integrated api_path (identified separately from the NSE page network log; leave api_path empty).

## Deliverables
Test writer: spec addendum, red tests (tests/unit/acquire/test_backfill_fix_round2.py), reports/S1-T8G/RED_TESTS.md,
checkpoints/S1-T8G-TESTS.md. Builder: src + config only, reports/S1-T8G/BUILD.md, checkpoints/S1-T8G-BUILD.md.
Suite: `PYTHONPATH=src python -m pytest -q -p no:cacheprovider` (baseline main: 2890 passed, 5 skipped as root).

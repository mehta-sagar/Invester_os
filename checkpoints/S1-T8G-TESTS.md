# Checkpoint S1-T8G-TESTS (4 Dec 2026)
Done: spec addendum G1-G9 in `specs/collect_backfill.md`; 52 tests in `tests/unit/acquire/test_backfill_fix_round2.py` (33 red, 19 pin existing behaviour); helper additions (paged fake site, access blocks); one assertion changed in `test_backfill_fix_round.py` (F1g); `reports/S1-T8G/RED_TESTS.md` (diagnoses G6/G7, readings, state touched) and `RESULTS_INTEGRATED_FINDINGS.md`.
Reference (not committed): `/home/claude/scratch/S1-T8G-ref.patch`, full suite 2940 passed. Mutation checks: 5 breakages caught.
Next: Builder implements G1-G9 (src and config: CSV rows shareholding/pit/block_deals/results_integrated, example toml blocks pit_gg and results_integrated) until the suite is green; may not edit tests.

# Checkpoint S1-T8G-BUILD (4 Dec 2026)
Done: G1-G9 implemented in src/investos/backfill/{endpoints,collector,probe,runner}.py, src/investos/check/backfill_check.py, config/backfill_endpoints.csv, config/investos.example.toml. Tests untouched. Suite: root 2942 passed / 5 skipped, non-root 2945 passed / 2 skipped. Report: reports/S1-T8G/BUILD.md.
Next: fresh Reviewer; Orchestrator deploys to the Mac. After deploy, the 18:05 probe must re-measure shareholding, pit, block_deals, results_integrated (new row_hash) before the night run uses them.

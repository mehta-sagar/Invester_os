# S1-T8G ready to merge (Orchestrator, 4 Dec 2026 ~21:15 IST)

- Branch head before this file: efbbe8d. Tests base adcb401; review fixes tests 9100226.
- Review: PASS WITH MINOR (85b1c7a). D1 Medium, D3, D4 and main D2 gaps fixed (9100226 tests, 5094a1c code); D5-D7 accepted.
- Orchestrator checks: `git diff adcb401..7c62a36 -- tests` empty; `git diff 9100226..5094a1c -- tests` empty.
- One test assertion corrected by the Orchestrator (efbbe8d), approved by Sagar by pop-up: D1 halves carry their own dates.
- Non-root suite 3x on efbbe8d: 2959, 2959, 2959 passed (2 skipped).
- Merge with origin/main 954a475: clean (merge-tree).
- After the merge, the Mac's local config needs [collect.access.backfill_results_integrated] (copy from the example; pit_gg exists locally since 29 Nov).
- Live effect: the 18:05 probe re-measures shareholding, pit, block_deals and results_integrated (row_hash changed). Two block_deals windows stored at 70 rows are re-fetched as halves (about 4-10 requests); nothing stored is rewritten.

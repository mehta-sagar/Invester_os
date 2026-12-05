# S1-T16 BUILD: official delisted-company lists

- Probe: PROBE_DELISTED.md. Key finding: BSE serves the whole list in ONE call (25,282 rows, 11.5 MB), so no page walk.
- Code: `src/investos/acquire/delisted.py` (two Collector subclasses on the base, `run_delisted`, `main`), `src/investos/cli.py` (`collect delisted`), example-toml access blocks, `ops/launchd/com.investos.delisted.plist.example`, spec addendum L1-L5 in `specs/collect_backfill.md`.
- Tests: `tests/unit/acquire/test_collect_delisted.py` (26). Two defects in my own new tests (a wrong attribute name, a placeholder contact in the CLI test) were fixed in a separate commit; no other test file was edited.
- No installer script (one weekly job, installed by hand per the plist comment).

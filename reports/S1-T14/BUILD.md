# S1-T14 BUILD: day-one recorders

Files: `src/investos/acquire/recorders.py` (4 collectors, `run_option_chain`, `run_gift`, `run_global`, CLI), `registry.py` (+1 module), `cli.py` (`collect recorders`), `specs/collect_recorders.md`, `tests/unit/acquire/test_collect_recorders.py` (53 tests, red-first commit), `config/investos.example.toml` (2 host intervals live, 4 access blocks as comments), `ops/launchd/com.investos.recorders-{oc,gift,global}.plist.example`, `ops/install_recorders.command`, `reports/S1-T14/PROBE_RECORDERS.md`.

Decisions
- Option chain needs one request per (underlying, expiry); the v3 endpoint returns `{}` without `expiry`. Stored: 4 indices x nearest 3 expiries, about 200 stocks x nearest 1 expiry, plus master-quote and each contract-info (the expiry lists), all byte-exact. About 420 requests = about 17.5 min at 2.5 s, 18:35 IST Mon-Fri. Constants `INDEX_EXPIRIES`, `STOCK_EXPIRIES` are tunable in code.
- Indices run first so a late block only loses stocks. A holiday (all index chains stale) ends the run (`no_session`), nothing stored.
- Own Chrome profile `chrome-profile-recorders` (the backfill job holds `chrome-profile-backfill-nse`); the host limiter files are shared, so the 2.5 s floor holds across backfill, RSS poller and this job.
- The anchor page `/option-chain` itself fires about 10 page API calls when Chrome loads it (not counted by the limiter), once per run.
- GIFT Nifty: honest script UNVERIFIED (cloud proxy blocks the host). If the Mac's smoke says blocked, change the access mode and use the browser (not built, see open items).
- Dropped: Stooq (Access denied), Europe indices, gold, ICE DXY; FRED has broad USD index only.

Open items for the Orchestrator
1. If NSE IX or FRED refuse the honest UA on the Mac, GIFT/global need a real-browser variant (a small subclass; spec allows).
2. The Project doc `research/DATA_COVERAGE_AUDIT.md` was not readable from this session (no Projects tool).

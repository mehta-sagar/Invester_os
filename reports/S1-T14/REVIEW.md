# S1-T14 REVIEW (light, fresh) of 041f6c1

Verdict: APPROVE WITH FIXES. No safety defect against NSE or the live jobs found. Two low/medium defects and two test gaps; merge needs a trivial manual conflict resolution (two files).

## 1. Option chain safety (evidence)
- Real Chrome only: `OptionChainMetaCollector` and `OptionChainCollector` are `REAL_BROWSER`; the base refuses a real_browser class without `browser=` and a daily_cap block in config. `_execute` opens `RealBrowserTransport(allowed_hosts={www.nseindia.in}, profile_name="chrome-profile-recorders")` with the profile flock; the backfill uses `chrome-profile-backfill` (core/config.py), and the reaper matches the exact `--user-data-dir`, so it cannot kill the other job's Chrome. Honest UA applies to honest sources; no stealth/jitter/random in the module (A16 test, plus read).
- Time rule: `run_option_chain` returns `weekend` / `market_hours` before any browser or request (08:30 <= t < 16:30 Mon-Fri, same `market_hours` as the backfill). Mutation removing it fails A6. Checked only at start: see D1.
- Block: base `_block_reason` stops on 401/403/429/451, writes the block to the HOST file (`AccessState.record_block`), aborts the run; `run_option_chain` ends on `aborted` at every stage. Verified in a scratch root: after `nse_optionchain` recorded a 403 on www.nseindia.in, `AccessState(<backfill source>).status("www.nseindia.in")` gives `blocked_today=True`; the backfill `_admit` and its gate read that same host file, so the backfill sees it, and the reverse also holds (recorders refuse when the backfill blocked). Halt (3 blocked days in 7) is per source, as for the others.
- Limiter: base and `RealBrowserTransport` both use `HostLimiter` with the shared `ratelimit/www.nseindia.in.{lock,last}` files; interval floored at 2.5 s for real_browser. Retries only on 5xx/transport, max 4 attempts, each through the limiter and the cap: no retry storm.
- Budget: stage 1 = 5, stage 2 = 12, stage 3 about 200, stage 4 about 200: about 417/day. Caps in the example (600 meta, 450 chains) are separate per source and above each source's need (about 205 and 212); retries count against them. OK. Without those config blocks the collector refuses to start (see D2).
- Stale/holiday: `ts < today` gives `MISSING_HOLIDAY`, nothing stored; all index chains stale gives `no_session` and stages 3 and 4 never run (cost on a holiday: 5 + 12 requests). In-file checks present: timestamp format and date (future also refused), `underlyingValue` numeric, non-empty data, every row expiry equals the request, leg `underlying` equals the symbol. Expiries come from the stored contract-info, re-run same day makes zero requests (A7).
- Anchor page: `set_anchor(/option-chain)` navigates once per run (through the limiter, plus again after a Chrome restart). The page itself fires about 10 uncounted API calls to www.nseindia.in. Acceptable: it is what any human page view does, once a day, outside market hours, and the backfill anchors the same way. Note the combined total on the host is therefore about 427 + backfill, not exactly the counted number.

## 2. Interaction with the 18:05 backfill
Both processes call `HostLimiter.acquire` which holds `flock(LOCK_EX)` on the host lock while it sleeps out the remainder of the interval, then writes the stamp and releases (read at access.py 386-427). So: no deadlock (single lock, held at most one interval, no nested lock; the profile locks are different files); no combined rate above 1 request / 2.5 s (request STARTS are spaced by stamp; the stamp is taken just before the call); flock is not FIFO so one process could win several rounds, but each round costs the winner 2.5 s sleep inside the lock, so the loser waits at most a few intervals and both progress about half speed each. Expect the recorders run to take about 35 min instead of 17 while the backfill is active. Request durations may overlap (start spacing is the guarantee, same as before). Two Chrome processes and the anchor bursts are the only unthrottled traffic.

## 3. GIFT Nifty and FRED
Honest GET via `UrllibTransport`, UA `InvestOS/<ver> (personal research; <contact>)`, host intervals 1.0 s (config), caps optional (example 40 / 30). A 401/403/429/451 is recorded against the host and aborts the run at the first key (no further requests); 5xx retried max 4 times with 1/2/4 s back-off through the limiter. Per run 4 and 9 requests. FRED check (header, >= 100 rows, newest within 21 days and not after today) mutation-tested. Honest access to nseix.com / FRED is unverified (BUILD says so); the fall-back is a human decision, not a built workaround, which is right.

## 4. registry.py / cli.py
Additive: one module added to `_ADAPTER_MODULES`; one new `if args[0] == "recorders"` branch and a usage line. `rss`, `gov`, `check`, `backfill` untouched. `investos check registry` passes in a scratch root. (Full `check` in my scratch root fails manifest/migrations/backfill only because the scratch has no raw data or DB; not related.)

## 5. launchd and installer
`plistlib` loads all three examples; each sets INVESTOS_ROOT and INVESTOS_CONFIG; no `--` inside any XML comment. I rendered the installer's heredoc writer in bash with fake paths and loaded the three results with plistlib: valid, env set, schedules 5 / 15 / 1 entries as spec. `bash -n` OK. Installer boots out and bootstraps only `com.investos.recorders-{oc,gift,global}`, lints each plist with plutil (exits on failure), smoke-tests, logs through `tee` to `data/ledger/.state/`. plutil itself not runnable here (Linux). The gift job at 15:40 runs in market hours but only touches nseix.com, not the NSE host: fine.

## 6. Mutations (scratch copy, 12 run, not committed; recorders test file)
Killed (test fails): remove market-hours refusal; remove weekend refusal; remove stale = MISSING_HOLIDAY; drop row-expiry check; drop `no_session` stop; drop stage-1 abort; FRED upper date bound loosened; leg-underlying check dropped; GIFT weekend refusal dropped.
SURVIVED (no test fails): (a) `PROFILE_NAME` changed to the backfill's profile; (b) `ANCHOR_URL` changed to `/`; (c) timestamp-in-the-future check removed. (a) and (b) matter: `_execute` wiring (profile, anchor, allowed host, headless) has no test at all (the tests never reference PROFILE_NAME or ANCHOR_URL). Using the backfill profile would make both jobs fight over one profile lock at 18:35.

## 7. Suites and merge
- Root: `3135 passed, 5 skipped` (112 s).
- Non-root (user claude): `3138 passed, 2 skipped` (114 s).
- `git merge-tree --write-tree origin/main origin/task/S1-T14` (main b24dee7): CONFLICTS in `config/investos.example.toml` (host-interval list: main added six MF hosts, branch adds nseix/fred) and `src/investos/acquire/registry.py` (`_ADAPTER_MODULES`: main added `gov_mf`, branch adds `recorders`). Both are adjacent-line conflicts, resolution = keep both sides.

## Defects
- D1 (low/medium): market hours are checked only at start. A manual CLI run at e.g. 08:15 would run about 17 min into 08:30+ (and longer when the backfill shares the limiter). The scheduled 18:35 start is safe. Fix: re-check `market_hours` between stages (or in the loop) and stop.
- D2 (low): `--only option_chain --dry-run` on a weekday outside 08:30-16:30 builds collectors with `browser=None`, which the base refuses: it dies with a raw `ValueError` traceback. The installer's smoke test hits this when run on a weekday evening (it only prints WARNING). Same traceback, instead of exit 1 with a message, when the nse_oc_meta / nse_optionchain / config blocks are not uncommented in config/investos.toml. A9 passes only because it injects a fake browser.
- D3 (low): `run_option_chain` freezes `clock=lambda: now` for all collectors, so block events, fetched_at and the daily-cap date use the start time, not the real time (a run crossing 00:00 IST would count against the wrong day; not an issue at 18:35 with 17-35 min).
- T1 (test gap): `_execute` wiring (own profile, anchor, allowed host) is untested; mutations (a) and (b) survive.
- T2 (test gap): future-timestamp refusal untested.
- M1: merge conflicts as above (trivial).

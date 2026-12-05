# S1-T10 REVIEW (fresh, light pattern)

Branch task/S1-T10 @ 9abd69b (on 66f5c15 = S1-T9, merged to main as 140e161). Reviewer: fresh agent, 5 Dec 2026.

## Verdict: PASS WITH MINOR

NSE tonight (18:05 `probe; run`, no flags), the RSS poller and the nightly roots push are not affected. One MEDIUM defect (D1, BSE pacing) is real and should be fixed before the first BSE run; it does not touch NSE or RSS. Merge onto origin/main (011031b) is clean (`git merge-tree --write-tree` gave a tree, no conflicts).

## Defects

| # | Sev | Where | Scenario | Fix |
|---|-----|-------|----------|-----|
| D1 | MEDIUM | `acquire/access.py:366` `HostLimiter.acquire` keyed by host; used at `acquire/base.py:549` (collector gate), `acquire/browser.py:433,492` (transport), `backfill/runner.py:201` (`pace`) | BSE has two hosts, each with its own 2.5 s stamp file. An api.bseindia.com request followed at once by a www.bseindia.com request waits 0 s. Proof (scratch, real `HostLimiter`, fake clock): `acquire(api)`, +0.2 s, `acquire(www)` slept `[]`. Proof through the real `BackfillTransport` with the test fake driver: `pace/fetch` api, www, api, www gave fetch times 5.0, 5.0, 7.5, 7.5, i.e. two BSE requests per 2.5 s when alternating. In the real run the hosts alternate only at endpoint switches (announcements api pages, then bhavcopy on www, then re-anchor on www) and at anchor then first api fetch, so the sustained rate is about one per 2.5 s with a double request at each switch (and the www anchor navigation itself loads many sub-requests). The test named `..._the_hosts_share_one_2_5_s_spacing` only runs one endpoint (all api), so it never alternates: it is vacuous for what its name says. | Pace per group: map both BSE hosts to one limiter key (e.g. `HostLimiter` takes an alias map `{api.bseindia.com: www.bseindia.com}` used by both the transport and the collector gate). NSE unchanged (no alias). Add a test that alternates api/www and asserts every gap >= 2.5 s. |
| D2 | LOW | `backfill/collector.py:155` | NSE behaviour change: S1-T9 archive 404 reason was `"http 404: no file for this day"`, now `"no file for this day"` for NSE too (ledger/manifest reason text of an empty NSE bhav/MTO day, first used tonight). Outcome and stored evidence are the same; no test pins the text; nothing parses it. | Keep the `http 404:` prefix when `resp.status == 404`, new text only for the BSE 200 page. |
| D3 | LOW (test gap) | `backfill/collector.py:171` | Mutation M8 survived: dropping `and not rows` (rows present but no `Table1` total would read as an empty day, losing pages 2..N) is not caught by any test. The code as written is correct (rows without a total = UNREADABLE). | Add a test: `Table` with rows and no `Table1` is `failed`, not `empty`. |

No other defects found. Not verified: real BSE responses (only PROBE_BSE.md evidence and fakes), the Mac launchd/Chrome behaviour of two simultaneous headful Chromes.

## Checks by the brief's points

1. NSE no-flag paths. Scratch comparison, same scratch repo root, main 140e161 `src`+`config` vs this branch: Python probe of profile name, state dir, ledger dir, night counter path, table path, row hashes of all 13 NSE rows, `NSE_HOSTS`, block title, per-endpoint access source, night budget printed identical (diff empty). `investos backfill status`, `plan`, `status --json` on the empty scratch state: identical output and identical file tree afterwards (diff empty). The NSE csv is byte-identical (only `backfill_endpoints_bse.csv` and example-toml comments are new in config/). Exception: D2 (reason text). `group` is not a toml key (`_parse_backfill` rejects unknown keys), so config cannot flip a group; `with_group(cfg,"nse")` returns the same object.
2. `page_for` and `core/config.py` are additive. `page_for` default `{}`: `self._page_for.get(origin, origin) == origin`, so the RSS poller (which never passes it, `profile_name` default `chrome-profile`) behaves as before; no other acquire file changed. `BackfillConfig.group` defaults to "nse"; `with_group` is new. RSS/browser tests ran in the full suites and in each mutation run (`-k "backfill or browser or rss"`).
3. Concurrency (NSE 18:05, BSE 18:07, RSS). Separate per group: Chrome profile dir and `<profile>.lock` (exact `--user-data-dir=` match with `(?=\s|$)` in `PsReaper`, so the NSE profile name being a prefix of the BSE one is not a reaper collision), `.state/backfill-bse/` (night counter, markers), `ledger/backfill-bse/`, `reports/backfill-bse/`, access source `backfill_probe_bse`, launchd logs `.state/backfill-bse.{out,err}.log`. Shared but locked: manifest per source (`<source>.jsonl.lock`, flock), access-state files (flock), per-host `ratelimit/<host>.lock`, daily counters (flock); the hosts differ between NSE and BSE and RSS. Shared and not group-split: raw store and manifest source `backfill_probe` (BSE probe bytes, NSE too): appended under the per-source flock, safe. Night counter write (`RunGate.hit`) is an unlocked read-modify-write but per group and per single process (the profile lock allows one run of a group). Run ids are `backfill-<UTC second>`; a manual NSE and BSE start in the same second would share a run_id on `backfill_probe` only (cosmetic, not tested). No profile or lock collision found.
4. Pacing: D1. Block marking is correct: `_mirror_block` and the probe `on_block` mark every host of `group_hosts(group)` (both BSE hosts, never NSE), the admission check reads the group's source, mutation M6/M6b killed.
5. Judging (read code and tests): HTTP 200 + HTML with the site title in the first 4096 bytes = `empty` for bhavcopy (stored as evidence; BSE group only); any other HTML, empty or broken file = failed (M10 killed); announcements: empty `Table` with no total = empty, rows with a total require rows received == ROWCNT (M5 killed), rows without a total = failed (D3), `{}` = failed (a multi-day `{}` is never an empty day, tested), rows dated another day fail the window; 401/403/429/451 = block on either host (parametrized test, both hosts marked).

## Mutation table (scratch copy, never committed; subset `tests/unit/acquire -k "backfill or browser or rss"`, `-x`)

| # | Mutation | Result |
|---|----------|--------|
| M1 | CLI default group `nse` -> `bse` | killed (`test_F5_probe_endpoint_probes_only_the_named_endpoint`) |
| M2 | `with_group` keeps the NSE profile name (shared profile and lock) | killed (`test_group_config_gives_each_group_its_own_...`) |
| M3 | `page_for` ignored (re-anchor on every api fetch) | killed (`test_one_anchor_serves_cross_origin_api_fetches...`) |
| M3b | `page_for` misused on the NSE transport (archive host mapped to www) | killed (`test_backfill_archives`) |
| M4 | `is_missing_page` always False (HTML shell treated as data) | killed (`test_new_bhavcopy_downloads_byte_exact_and_the_html_shell_is_an_empty_day`) |
| M5 | ROWCNT check (`rows_n != total`) off | killed (`test_G9_a_page_count_mismatch...`) |
| M6 | block on one host does not mark the other (runner) | killed (`test_F3_...`) |
| M6b | probe block marks only the blocked host | killed (`test_R4_a_block_during_the_probe...`) |
| M8 | rows present but no total read as empty day (BSE) | SURVIVED (D3) |
| M9 | BSE group hosts include NSE hosts | killed (`test_group_hosts_and_the_bse_transport_allows_bse_hosts_only`) |
| M10 | any HTML = empty (not only the BSE shell) | killed (access-denied HTML case) |
| M7 | pacing per host | this is the current code, not a mutation: the existing "share one spacing" test passes on it (D1) |

## Suites (once each)

- root: `PYTHONPATH=src python -m pytest -q -p no:cacheprovider` -> 3019 passed, 5 skipped.
- non-root (`su claude`): 3022 passed, 2 skipped.
- worktree clean before this file; only `reports/S1-T10/REVIEW.md` committed. No src or test change.

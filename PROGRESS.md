# PROGRESS — Invest OS build

Current stage: 1 (Raw acquisition), in progress. Stage 0 DONE 2026-11-21 (audit PASS WITH CONDITIONS, all defects fixed in S0-FIX)
Next task: first live RSS poll on the Mac (`investos collect rss --once`) and launchd job; spec for the real-browser backfill runner; remaining Mac probes (holiday lists, shareholding depth, results window, mcp.nseindia.in, TLS, BSE XBRL). Session process log: Plan Project claude/SESSION_LOG.md

## Log
- 2026-11-21 S0-T0 done: TASKS.md, PROGRESS.md, templates (briefs/_TEMPLATE.md, specs/_TEMPLATE.md, checkpoints/_TEMPLATE.md, reports/_TEMPLATE.md), briefs S0-T1..T6.
- 2026-11-21 S0-T1..T6 merged (see TASKS.md for commits).
- 2026-11-21 S0-AUD (Opus, fresh): PASS WITH CONDITIONS; 4/4 exit-gate demos; 41 rules traced; 36 mutations.
- 2026-11-21 S0-FIX: all audit defects A1-A17 fixed; 685 tests; demo ALL CLAIMS PASS.
- 2026-11-22..27 S1-SPEC1, S1-T2 (manifest v2, main 7f61fbd), S1-T1 (collector amendment, 284fa68), S1-SPEC2 (9449f0f), S1-T4 (trading calendar, b4ebfe8), S1-T3 (nightly roots routine, 7824395) merged. (Back-filled 27 Nov: this file was not updated for these tasks at the time.)
- 2026-11-27 S1-T5 merged (main d3b055c): in-file date check (outcome `rejected`, date_mismatch/date_missing) + `[duckdb]` caps in open_db. Review PASS WITH MINOR, 66/77 mutants killed, D1-D4 fixed. Suite 1912 passed non-root x3 (1909 + 3 skipped as root). One approved line outside the brief in check/runner.py. Open questions for Sagar in reports/S1-T5/REPORT.md.
- 2026-11-28 S1-T6 merged (main d5f7ec8): RSS poller for 25 feeds (22 NSE corporate + Circulars + RBI + SEBI, all confirmed by the 27 Nov Mac probe), dedup on a content digest that ignores <lastBuildDate> (Sagar), item extractor (first_seen_at = our fetch time, pubDate read as IST), adapter registry, `investos check rss`. Review PASS WITH MINOR, 90/102 mutants; D1-D5 fixed; D6-D10 Info open. Suite 2257 passed non-root x3. Mac suite on f42b672: 1912 passed (macOS 27.2.1, Python 3.14.7).
- 2026-11-28 S1-SPEC4 + S1-T7 merged: real-Chrome transport (Playwright on the installed Chrome, in-page fetch, no stealth, 2.5 s), source rss_nse, host-down rule; live Mac check 25/25; 23 NSE feeds enabled (quiet feeds: 10-year content window). Review PASS WITH MINOR, D1 (404 anchor) fixed. Non-root 2455 x3.
- 2026-11-28 S1-SPEC5 + S1-T8 merged: history backfill runner. Mac probe: 5/8 endpoints confirmed (announcements back to 2002); PIT/results need endpoint eras, corporate_actions an earlier start (next fix round). Non-root 2787 x3.
- 2026-11-29 S1-T8F merged: backfill fix round F1-F11 (eras, pit_gg, corporate_actions 1995, anchor refresh, truncation guard, clean-night ramp, hang guard, session refresh on transport errors, audit superset rule). Night 1: 4,000 requests, no block; announcements 528 / bulk 830 stored. Non-root 2869 x3.
- 2026-12-05 S1-T8G merged: backfill fix round 2 (G1-G9). Probe refresh + no demotion on network errors (nights 3-6 were near idle), shareholding submissionDate, capped-day inclusivity, pit end 2026-05-07, results back-scan, block_deals cap 70 (2 capped windows re-fetched as halves), integrated-filing results with paging. Non-root 2959 x3. First live run 5 Dec 18:05.
- 2026-12-05 S1-T9 merged: NSE end-of-day price archives (bhavcopy 1994+, UDiFF 2024-07+, MTO delivery 2003+) as nightly file endpoints, about 13,800 files. URLs verified live 5 Dec. Root 2983, non-root 2986.
- 2026-12-05 S1-T11 merged: government data collectors (AMFI NAV history 2006+ about 7k requests, daily NAVAll, NSDL FPI, RBI rates, SEBI orders), honest GET; installed via ops/install_gov_job.command with a smoke test. Root 3012.
- 2026-12-05 S1-T10 merged: BSE backfill group, parallel to NSE (own launchd 18:07). Announcements about 40-60k requests, bhavcopy about 2.8k. Non-root 3085.
- 2026-12-05 S1-T12 merged: mutual-fund portfolio files for 4 AMCs (SBI 2023+, Nippon 2012+, HDFC and Mirae latest month) and the AMFI monthly note 2018+. No consolidated source exists (58 AMC pages). About 480 files first, then about 170 a month.
- 2026-12-05 S1-T13 merged: NSE F&O bhavcopy, participant OI, ban list and identity snapshots (20 NSE endpoints). About 10,800 history requests, about 2 nights.
- 2026-12-05 S1-T14 merged: day-one recorders (option chain, GIFT Nifty, FRED). Non-root 3220. Install via ops/install_recorders.command.
- 2026-12-05 S1-T16 merged: official delisted lists (BSE 25,282 rows from Oct 2013 incl. about 1,700 equity delistings; NSE orders page). Weekly job Saturday 17:20 (moved from 18:20: the night jobs hold the Chrome profiles).
- 2026-12-05 S1-T15 merged: niftyindices, 55 indices with full history in one request each (about 165 POSTs) + constituents with sector. Root 3300.
- 2026-12-05 S1-T15B merged: niftyindices moved to real Chrome (site refuses scripts); additive in-page POST (GET JS pinned by sha256); own profile chrome-profile-niftyindices. Non-root 3325.
- 2026-12-05 S1-T17 merged: NSE all-index daily file 2012-04+ (about 3,700 requests, under half a night). niftyindices paused: it stalls automated Chrome (no stealth); index history now from NSE archives.

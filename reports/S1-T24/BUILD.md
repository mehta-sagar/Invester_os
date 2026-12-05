# S1-T24 BUILD: news RSS feeds

## Built
- `config/rss_feeds_news.csv`: 17 rows, same header and loader as `rss_feeds.csv`. Business Standard x6 (markets-106, latest, india-news-216, industry-217, auto-21701, banking-21703), Mint x3 (markets, companies, economy), Hindu BusinessLine x3 (markets, economy, companies `/feeder/default.rss`), Moneycontrol x2 (latestnews.xml, business.xml), Economic Times x3 (markets, top stories, industry).
- Why a second file: existing tests pin `rss_feeds.csv` to exactly 25 rows (test_rss_feedtable A5, test_browser_hygiene A35, test_browser_rss A23). Adding rows there would break them and I may not edit other tests. `load_feed_set(path)` (rss.py) loads the main table plus the sibling `rss_feeds_news.csv` when it exists, rejects duplicate ids/urls across the two, and is used by `poll_cycle`, `investos collect rss` and the `rss` check. `load_feeds` is unchanged.
- Transport: news hosts already route to `RssFeedCollector` (honest GET, source `rss`, true UA) because they are not in `BROWSER_HOSTS`. No new transport, no new access table (spec R1: no `[collect.access.rss]`).
- Interval rule: `NEWS_HOSTS` (code constant) and `feed_interval_min(feed)` = 30 for news hosts, 15 otherwise. In `_Cycle.process` a feed is skipped (counted `not_due`, no request, no state write, no gap) when the slot minute is not a multiple of its interval. `_scheduled_between`, `latest_due_slot` and `judge_feed` take the interval (default 15) so missed-slot gaps and `poll_missed` follow the 30-minute grid. NSE, RBI and SEBI paths use the default 15 and are unchanged (tests: odd-quarter polling of RBI, default helper equality, interval table).
- ET rows: `enabled=no`, `status=to_confirm`, note "personal use only, no redistribution; ...".
- `config/investos.example.toml`: five news hosts added to `[rate_limits.hosts]` (1.0 s).

## Tests
`tests/unit/acquire/test_rss_news.py`, 15 tests. Root suite: 3359 passed, 1 failed, 5 skipped. Non-root: 3362 passed, 1 failed, 2 skipped.

### One existing test fails, by design (not edited)
`test_backfill_collector.py::test_A33_base_access_and_manifest_are_not_touched` runs `git diff 9cd4fb7 -- ... rss.py` and demands it empty. Editing `rss.py` is what this task asks for, so it fails. Needs a decision: drop `rss.py` from that pin (it is now a legitimately changed file) when merging.

## ET and live checks (NOT done)
- ET: the built-in browser refused `economictimes.indiatimes.com` ("not allowed due to safety restrictions"), so I could not read rss.cms. The three ET URLs (markets/rssfeeds/1977021501.cms, rssfeedstopstories.cms, industry/rssfeeds/13352306.cms) are from memory, unverified, rows disabled. Sagar's Chrome confirmed rss.cms loads; read the real Markets / Top Stories / Industry URLs there, fix the rows, confirm XML, then set enabled=yes, status=confirmed.
- Other news hosts: the cloud proxy answered 403 on CONNECT for all eight probed URLs (0 requests reached the hosts). One built-in browser attempt on livemint landed in a tab that another agent had pointed at cga.nic.in, so I stopped rather than interfere. So NONE of the 14 non-ET news URLs is live-verified tonight; URLs and hosts (`www.` prefix assumed) come from VERIFY_SWEEP_C.md only. Smoke test at install: one `investos collect rss --force` and check each news feed returns `fetched` (a 403/anti-bot response shows as unreadable).

## Schedule and volume
Existing launchd job every 15 minutes, no change. News feeds poll at :00 and :30 inside the existing slots (07:00-23:45 plus 01/03/05): 14 enabled feeds x about 36 slots = about 500 requests a day, spread over 4 hosts (BS 6, Mint 3, BL 3, MC 2 feeds per slot). Raw bodies stored only when the content digest changes (existing R8a). Mac config: no new access table is needed (honest, source `rss`). Add the five host lines to the Mac `[rate_limits.hosts]` (see example toml). Valid modes if anything is added: none.

## Follow-up (out of scope)
Google News per-company search RSS (`news.google.com/rss/search?q=<company>+when:7d&hl=en-IN&gl=IN&ceid=IN:en`) needs the company list; build as a separate generated feed table later. Reuters RSS is dead (use Google News).

## Risks
- Anti-bot blocks on honest UA at Moneycontrol/ET/BS are possible; the poller records failures and gaps, no workaround (decision 0002a).
- Items are rolling 35-60 feed windows; 30-minute polling is safe for them, but BS "latest" and Moneycontrol latestnews may roll faster in busy hours (watch for gaps in content).
- Terms: ET personal use only; other publishers' terms not reviewed here, treat as private storage only.
- Stale windows set to 720 min, scope always.

# BUILD S1-T15 niftyindices   (5 Dec 2026)

Spec `specs/collect_niftyindices.md`; probe `reports/S1-T15/PROBE_NIFTYINDICES.md`.

## Built
* `src/investos/acquire/niftyindices.py`: `NiftyHistoryCollector` (`nifty_index_history`: price/OHLC, TRI+NTR, PE/PB/dividend yield), `NiftyConstituentsCollector` (`nifty_constituents`, with the Industry column), `NiftyTransport` (logical `/BackPage/` GET URL sent as the site's JSON POST, honest headers, no cookie, no Referer; `transport.py` untouched because a pinned test forbids it), the 55-index table (15 broad, 22 sectoral, 16 factor), `run_daily`, `run_history`, `run_smoke`, `main`, market-hours refusal, history ledger (gov `WindowLedger`).
* CLI `investos collect niftyindices [--daily|--history|--smoke] [--dry-run] [--max-indices N]` in `cli.py`; registry line.
* `config/investos.example.toml`: host intervals 2.5 s (www and liveindexsa), comment-only access blocks.
* `ops/launchd/com.investos.niftyindices.plist.example` (18:43 daily), `ops/install_niftyindices.command`.

## Limits (honest)
* Plain-script access to the site is NOT verified (cloud and Mac VM cannot reach the host); the in-page fetch was. The first `--smoke` on the Mac decides: `needs real browser` means the next task is POST in the browser transport.
* Only `ind_nifty50list.csv` was seen live. Other constituent file stems are pattern guesses (unverified, a 404 is a quiet `missing_holiday`); 17 indices have no stem. Fix the table after the first run lists the 404s.
* `name`/`indexName` for abbreviated trading names (e.g. `NIFTY PVT BANK`) not exercised live; a wrong name returns an empty array: price empty is UNREADABLE (loud), tri/pepb empty is a quiet gap.
* Methodology/reconstitution files: no stable list found; not built.
* Test-file notes: two defects in my own new test file (a self-contradicting assertion in T5, a 10-character ISIN fixture) were fixed in two commits before any code existed. No existing test file was edited. `test_A33_base_access_and_manifest_are_not_touched` pins `transport.py`, hence the self-contained POST.

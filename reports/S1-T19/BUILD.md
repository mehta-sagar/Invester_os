# S1-T19 BUILD: ten NSE daily archive files as nightly backfill file endpoints

## What was built
- Ten rows appended to `config/backfill_endpoints.csv` (now 31 rows; the 21 old row hashes asserted unchanged). All on nsearchives, one weekday per window, 404 = empty day (stored as evidence, ledger `empty`), status `to_probe`, same anchor, `known_at` rule and real_browser transport as `mto` / `ind_close_all`. No new transport, no live request (rule 2).
- Sources: the evidence is only `VERIFY_SWEEP_A.md` (rows 3b, 4, 10, 11, 12, 13 and "other useful finds"). No file shape was seen, so no header is asserted.

| endpoint_id | path | kind | start floor |
|---|---|---|---|
| short_selling | /archives/equities/shortSelling/shortselling_{dd}{mm}{yyyy}.csv | @text_file | 2024-01-02 |
| cat_turnover | /archives/equities/cat/cat_turnover_{dd}{mm}{yy}.xls | @xls_file | 2024-01-02 |
| cm_volatility | /archives/nsccl/volt/CMVOLT_{dd}{mm}{yyyy}.CSV | @text_file | 2024-01-02 |
| fo_volatility | /archives/nsccl/volt/FOVOLT_{dd}{mm}{yyyy}.csv | @text_file | 2024-01-02 |
| fii_stats | /content/fo/fii_stats_{dd}-{Mon}-{yyyy}.xls | @xls_file | 2024-01-02 |
| price_bands | /content/equities/sec_list_{dd}{mm}{yyyy}.csv | @text_file | 2024-01-02 |
| band_changes | /content/equities/eq_band_changes_{dd}{mm}{yyyy}.csv | @text_file | 2026-12-04 |
| surv_indicator | /content/cm/REG_IND{dd}{mm}{yy}.csv | @text_file | 2026-12-04 |
| surv_indicator_1 | /content/cm/REG1_IND{dd}{mm}{yy}.csv | @text_file | 2026-12-04 |
| pe_detail | /content/equities/peDetail/PE_{dd}{mm}{yy}.csv | @text_file | 2026-12-04 |

## Code (small, shared files)
- `src/investos/backfill/archives.py`: two new in-file kinds, `@text_file` (UTF-8 text, not HTML, at least one non-empty line; rows = non-empty lines) and `@xls_file` (OLE2 or zip magic bytes, at least 512 bytes; rows = 1). Both return an empty day set because the day is only in the URL.
- `src/investos/backfill/collector.py` and the probe in `archives.py`: the "file carries the window day" rule is skipped when the day set is empty (existing kinds always return a non-empty set, so nothing changes for them).
- `src/investos/backfill/endpoints.py`: new placeholder `{Mon}` (Dec, not DEC) because the FII stats name is `fii_stats_DD-Mon-YYYY.xls` (title case per the evidence text); `{mon}` stays upper case for the bhavcopy rows.

## Decisions and open points
- **VaR (`C_VAR1_DDMMYYYY_N.DAT`) is NOT added.** The evidence gives only the pattern with an unexplained `_N`; it does not say which N is the end-of-day file or that `_1` exists on every day. Adding `_1` would be a guess. The row needs one live look at the daily-reports index (`/api/daily-reports?key=FO` or the nsccl var folder) at install time; then add a row (a `{n}`-free fixed path, kind `@text_file`) or a new placeholder if several N are wanted.
- **Checks are weak by design.** `@text_file` and `@xls_file` only reject HTML/404 pages, empty and wrong-format bodies. After the first probe, the stored probe bodies show the real headers; then tighten each row (header and date column, like `@ind_close`). If the `.xls` files turn out to be HTML tables or CSV under an `.xls` name, the probe fails to `needs_review` (safe, nothing wrong is stored as good).
- **Start floors.** 2024-01-02 where the evidence shows 2024 (proven 200/206 that day). For `band_changes`, `surv_indicator`, `surv_indicator_1` and `pe_detail` only the latest day (2026-12-04) is proven, so the floor is 2026-12-04. All rows are `to_probe`. The 18:05 probe samples only from the floor onward, so it confirms the floor but does not search older dates. **The depth search happens at the first probe as a manual lowered-floor probe** (as S1-T17 did for ind_close_all: set the floor early, run `investos backfill probe --outside-window --endpoint <id>`, read the earliest 200, then edit one cell). An early floor only costs 404 `empty` days.
- **Existing tests that now fail (not edited, per the brief).** Five tests assert the old table size (21 rows) and need the count changed to 31 (and `order[20:]` to `[ind_close_all] + the ten new ids`): `test_backfill_endpoints.py::test_A1_shipped_table_has_the_catalogue_endpoints...`, `test_backfill_fix_round.py::test_F1g_...`, `test_backfill_groups_bse.py::test_the_nse_table_is_untouched...`, `test_backfill_ind_close.py::test_shipped_table_appends_one_row...`, `test_backfill_nse_files.py::test_shipped_table_has_seven_more_rows...`. The Orchestrator should update these on merge (pure count change; T17 did the same for 20 -> 21). Root suite: 5 failed (these), 3376 passed.

## Night budget
- Extra requests per night in steady state: 10 per weekday (one per row), on nsearchives at the 1.0 s host interval, about 10 s of pacing; they run after the API endpoints.
- Backfill size: 764 weekdays from 2024-01-02 to 2026-12-04. Six rows x 764 = 4,584 requests, plus 4 rows x about 1 = about 4,590 in total (more rows of 404 `empty` days if the floors are lowered later). At 1.0 s that is about 1.3 hours of pure pacing; the existing ramp, window and `daily_cap = 9000` per source decide how many nights it takes. It competes with the open mto / ind_close_all / bhavcopy backlogs on the same host, so expect the history to finish over several nights.

## Live checks still due (install-time smoke test)
1. One manual probe per row (`investos backfill probe --outside-window --endpoint <id>`) to confirm the paths, the `{Mon}` casing of `fii_stats`, that `cat_turnover` really uses DDMMYY, and whether the two `.xls` files are OLE2/zip.
2. Read the real headers from the probe bodies and tighten the checks.
3. Depth probe per row (see above).
4. VaR: find the correct N (see above).

## Mac config blocks (add to the real investos.toml; also commented in `config/investos.example.toml`)
```toml
[collect.access.backfill_short_selling]
mode = "real_browser"
daily_cap = 9000
```
Repeat the same block for `backfill_cat_turnover`, `backfill_cm_volatility`, `backfill_fo_volatility`, `backfill_fii_stats`, `backfill_price_bands`, `backfill_band_changes`, `backfill_surv_indicator`, `backfill_surv_indicator_1`, `backfill_pe_detail`. The host interval for nsearchives (1.0 s) is already in the example toml.

## Risks
- Unproven file shapes (above); a weak check could store a wrong-but-text file as good (rare: the body is still byte-exact and re-checkable later).
- A file fetched before NSE finishes publishing would be stored as published; the nightly window is after the close, so this is not expected.
- Request volume on nsearchives from the backlog.
- Tests: `tests/unit/acquire/test_backfill_nse_daily_files.py` (own file, red first).

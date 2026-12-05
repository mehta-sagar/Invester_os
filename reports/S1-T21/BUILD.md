# S1-T21 BUILD: BSE corporate actions and GSM / ASM lists in the BSE backfill group

No live request to BSE was made (rule 2). Every URL and shape comes from `_evidence/VERIFY_SWEEP_A.md` rows 1, 3c, 4. Rows are `to_probe`; the 18:07 BSE probe decides depth, window width and to_inclusive.

## What was built
Four rows appended to `config/backfill_endpoints_bse.csv` (7 rows now; the 3 old row hashes are asserted unchanged):

| endpoint_id | URL | kind | window | floor (start_date) |
|---|---|---|---|---|
| `bse_corp_actions` | `https://api.bseindia.com/BseIndiaAPI/api/DefaultData/w?scripcode=&Fdate={from}&Purposecode=&TDate={to}&ddlcategorys=E&ddlindustrys=&segment=0&strSearch=S` | JSON array (`rows_path` empty, like NSE `announcements`), generic probe and collector | date range, YYYYMMDD, `max_window_days` 31, to_inclusive yes (all unmeasured, the probe decides; windows that return a round count of 100+ are split by the existing F4 rule) | 2018-01-01 ("2018+ seen") |
| `bse_gsm` | `www.bseindia.com/downloads1/List_of_GSM_Securities_{dd}{mm}{yyyy}.CSV` | `@list_csv` | one weekday | 2024-01-02 (the one date seen = 200) |
| `bse_asm_long` | `.../downloads1/List_of_Long_Term_ASM_Securities_{dd}{mm}{yyyy}.CSV` | `@list_csv` | one weekday | 2024-01-02 (floor, untested name) |
| `bse_asm_short` | `.../downloads1/List_of_Short_Term_ASM_Securities_{dd}{mm}{yyyy}.CSV` | `@list_csv` | one weekday | 2024-01-02 (floor, untested name) |

Code (small, reuses the existing framework; no new transport):
- New file kind `@list_csv` in `src/investos/backfill/archives.py`: text, non-empty, first line = header, rows = lines after it, header-only is valid (0 rows), HTML/empty/non-text is refused. The file has no date column, so the day set is empty.
- New property `Endpoint.day_in_file` (`endpoints.py`): False for `@csv_snapshot` and `@list_csv`. The two places that compared the file's day with the window day (`collector._check_file`, `archives.probe_file`) now use it instead of `not ep.is_snapshot`; behaviour for every old kind is unchanged.
- Missing day: the existing BSE rule is reused unchanged. HTTP 200 with the BSE site page (`is_missing_page`, by content) or 404 = empty day, page stored as evidence. Any other HTML or an empty body = failed, never empty.
- Host decision: the evidence gives only the path `/downloads1/...`. It is placed on `www.bseindia.com` (same as the bhavcopy `/download/...` files, no cross-origin fetch). The smoke test must confirm the host; if the file sits on api.bseindia.com, change `api_path` to the full `https://api.bseindia.com/downloads1/...` form (the loader allows it).
- LIMITER_GROUPS: no change needed. `www.bseindia.com` and `api.bseindia.com` already share one limiter key (`bseindia.com`, 2.5 s floor); the new rows use the same two hosts. A test pins this.
- Example toml: four commented `[collect.access.backfill_<id>]` blocks added (appended just before `backfill_probe_bse`).
- Tests: `tests/unit/acquire/test_backfill_bse_surveillance.py`, 18 cases (red commit first, then code).

## ReductionPriceBand_ng/w: documented, skipped
The BSE group does support snapshot rows in the planner/probe/collector path (`is_snapshot`, group-agnostic), but the only snapshot kind is `@csv_snapshot` (CSV). This source is JSON, and the evidence gives only the endpoint name and the `Effectivedate` field, not the query string or the response shape. Adding a row would mean inventing a URL. Not built. To add it: get the exact URL from the BSE page network log at the smoke test, add a `@json_snapshot` kind (same shape as `@csv_snapshot`: required field in each row, day set empty, `is_snapshot` true), then one row, about 1 request a night.

## Schedule and requests
Runs in the existing BSE backfill job (18:07 IST, `--group bse`); nothing new to install.
- Extra requests, steady state after the history: 3 list files per weekday (one each for GSM, long ASM, short ASM) plus about 1 corporate-actions window per night = about 4 extra requests per night.
- Extra requests, history, one time: GSM/ASM 764 weekdays (2024-01-02 to 2026-12-04) x 3 = 2,292; corporate actions 3,260 days / 31 = about 106 windows, plus audit halves (every 50th window) and any splits if windows are busy (up to roughly 400 if the probe forces 7-day windows). Total estimate: about 2,400 requests, worst case about 2,700. At the 2.5 s spacing that is about 1.7 hours of BSE-group time, inside the first one or two nights of the 4000/8000 ramp (the ramp is shared with the announcements history, which is the larger part of the BSE budget).
- The probe adds at most 6 requests per file endpoint and the generic probe's cap for corporate actions (MAX_REQUESTS_PER_ENDPOINT).

## Live checks still due (smoke test / 18:07 probe)
1. Host of `/downloads1/` files (www assumed).
2. The long-term and short-term ASM file names (only the GSM date was seen as 200 in the evidence); depth before 2024-01-02 for all three.
3. Corporate actions: row fields, which field the window filters on, date field name and format (then fill `date_field` so the in-file check turns on), window cap, to_inclusive, depth before 2018, what an empty window returns (`[]` assumed; an object or HTML is failed, not empty), whether `ddlcategorys=E` is the only category wanted.
4. Header and shape of a GSM/ASM file, and whether a day with no listed securities is header-only (accepted, 0 rows) or a site page (empty day).
5. ReductionPriceBand_ng/w exact URL (see above).

## Mac config blocks (add to config/investos.toml; mode from the valid set)
```toml
[collect.access.backfill_bse_corp_actions]
mode = "real_browser"
daily_cap = 9000

[collect.access.backfill_bse_gsm]
mode = "real_browser"
daily_cap = 9000

[collect.access.backfill_bse_asm_long]
mode = "real_browser"
daily_cap = 9000

[collect.access.backfill_bse_asm_short]
mode = "real_browser"
daily_cap = 9000
```
Host intervals: no new host, so no change (`www.bseindia.com` 0.35 and `api.bseindia.com` 2.5 are lifted to the shared 2.5 s floor by LIMITER_GROUPS).

## Existing test that needs a change (not edited, per the brief)
`tests/unit/acquire/test_backfill_groups_bse.py::test_shipped_bse_table_exists_with_three_rows_status_to_probe_and_group_bse` asserts `list(eps) == IDS` (3 ids) and loops over every shipped row checking `max_window_days == 1`. Appending any BSE row breaks it. Root suite: 3362 passed, 1 failed (this test), 5 skipped. Needed edit (as S1-T17 did for NSE): compare `list(eps)[:3] == IDS` and 7 rows, and restrict the `max_window_days == 1` check to the file and announcement rows (`bse_corp_actions` is 31). Everything else is green. Non-root suite: 3364 passed, 2 failed, 2 skipped: the same test, plus `test_backfill_archives::test_night_downloads_every_weekday_byte_exact...`, the known flaky test in TASKS.md BACKLOG (passes alone: 26 passed).

## Risks
- Corporate-actions row cap and window width are guesses; a too-wide window is split by the F4 rule, but a cap that is not a round number would pass silently until the audit (every 50th window) catches it.
- No in-file date check for corporate actions until `date_field` is set from the probe.
- `@list_csv` cannot prove a file is the window's day (no date in it): a server that answers a missing day with a real-looking CSV of another day would be stored. The URL carries the day, and the site page is the only missing-day shape seen for BSE files.
- Untested file names for the two ASM lists may all return the site page: the probe then reports needs_review and nothing is backfilled for that row.

# S1-T23 BUILD: ICRA and CRISIL rationales, NSE SAST Reg 29, NSE IPO past issues

Branch task/S1-T23 (from db5150b). No live request reached any host: see "Live checks due".

## What was built
| Source | Where | Notes |
|---|---|---|
| `icra_rationale` | `src/investos/acquire/ratings.py` | Honest GET of `.../GetRationalReportFilePdf?id=<int>`; key `id/<n>`; PDF stored byte-exact. Own id ledger (`ledger/gov/icra_rationale.windows.jsonl`, the existing `WindowLedger`, key `id/<n>`, status fetched/empty). |
| `crisil_listing` | same | Newest 100 (`start=0&limit=100&filters={}`), raw JSON stored, key `listing/<IST day>/start<N>`. `starts=` allows deeper pages once the probe finds the deepest working start. |
| `crisil_rationale` | same | Rationale files named by `ratingFileName`; **off unless `--pdfs`**, max 150 a day; must start with `%PDF-`. |
| `sast_reg29` | `config/backfill_endpoints.csv` | Date-window API row, status `to_probe`, `date_field` empty, `end_date` empty. Start 2012-01-01 and 7 day windows are placeholders. Anchor page reused from announcements (the Reg 29 page was not read). |
| `nse_ipo_past` | `src/investos/acquire/recorders.py` | The existing snapshot kind is CSV only (`@csv_snapshot`), so the recorder pattern was used: real_browser, `GET /api/public-past-issues`, key `past-issues/<ISO year>-W<week>` (weekly by key), market-hours guard. `--only ipo_past`; joins the default recorders run only once its access block exists (existing installs unaffected). |

Registry lines: `icra_rationales`, `crisil_rationales`, `nse_sast_reg29`, `nse_ipo_past_issues` (registry/sources.csv).
Shared-file edits (small, appended): `registry.py` adapter module list, `cli.py` (`collect ratings`), example toml, recorders ONLY/USAGE.

## ICRA behaviour
- Daily: start = highest fetched id + 1 (first run: seed 147420); walks upward in batches sized `25 - current_streak` until 25 consecutive misses (max 3000 ids/run). Misses above the max are re-asked next day (about 25 requests).
- History: `--history` takes ids downward from the highest fetched id (or seed) to 1, skipping ledgered ids, 1500 ids per run (1500 x 2.0 s = 50 min, fits an hourly slice). `--max-ids N` overrides.
- Miss rule (assumption, see below): 404/410/204, any 3xx, or a 200 whose body is not a PDF = miss. 403/429/401/451 = block (base class halts the host). Other errors: not ledgered, retried next run.
- Spacing: host interval 2.0 s in `[rate_limits.hosts]` (the limiter enforces it).

## Schedule and expected requests per day
- ICRA daily: about 25 + new reports (roughly 40 to 100); run once a day. ICRA history: one run per hour until done (150k ids = about 100 hourly runs).
- CRISIL daily: 1 request (listing); with `--pdfs` up to 100 more.
- IPO past issues: 1 request a week (other days: 0).
- SAST Reg 29: via the nightly backfill after the probe sets it to confirmed.

Commands: `investos collect ratings [--source icra|crisil] [--daily|--history] [--pdfs] [--max-ids N] [--dry-run]`.

## Mac config blocks (config/investos.toml; modes only honest / real_browser)
```toml
[rate_limits.hosts]
"www.icra.in" = 2.0
"www.crisilratings.com" = 2.0

[collect.access.icra_rationale]
mode = "honest"
daily_cap = 1800

[collect.access.crisil_listing]
mode = "honest"
daily_cap = 10

[collect.access.crisil_rationale]
mode = "honest"
daily_cap = 200

[collect.access.nse_ipo_past]
mode = "real_browser"
daily_cap = 5

[collect.access.backfill_sast_reg29]
mode = "real_browser"
daily_cap = 9000
```
launchd: add `investos collect ratings --daily` (daily), an hourly `investos collect ratings --source icra --history` job until history is done; `ipo_past` rides the existing recorders job.

## Live checks due (nothing live was possible tonight)
Both attempts were refused: the cloud proxy answered 403 on CONNECT for www.icra.in (5 curl attempts, none reached the host) and www.crisilratings.com (1 attempt); the built-in browser navigate to ICRA was denied by the permission classifier. Per the brief this was not worked around. So the 10 + 10 probe budgets are unspent. At install time, verify:
1. ICRA: what a missing id returns (try 999999999, 0, one id above the newest); that 147420 and 1000 return `%PDF-`; whether the response sets a filename header worth recording.
2. CRISIL: the real JSON row shape (rows are found as the largest list of objects; docs by key `ratingFileName`); whether the literal `filters={}` is accepted unencoded (else use `%7B%7D`); the deepest working `start` (20000 errors); then add `starts=` to the daily job if depth is wanted.
3. CRISIL file URL: `CRISIL_DOC_URL` (`.../mnt/winshare/Ratings/RatingList/RatingDocs/{name}`) is a **remembered, unverified** pattern; probe at most 3, fix the constant, then enable `--pdfs`. If the files are HTML not PDF, `CrisilRationaleCollector.check_body` must be widened.
4. NSE (smoke test, tomorrow): `/api/corporate-sast-reg29` date_field, window width, depth, anchor page; `/api/public-past-issues` shape (VERIFY_SWEEP_A: 446 KB JSON; the validator accepts a list of objects or a dict holding one).

## Existing tests that now fail (not edited, per rule 4)
Adding the required `sast_reg29` row to `config/backfill_endpoints.csv` breaks 5 pinned-table tests, all of the form "the shipped table has exactly N rows / this order":
`test_backfill_endpoints.py::test_A1_shipped_table_...`, `test_backfill_fix_round.py::test_F1g_...`, `test_backfill_groups_bse.py::test_the_nse_table_is_untouched_...`, `test_backfill_ind_close.py::test_shipped_table_appends_one_row_...` (21 expected, 22 found), `test_backfill_nse_files.py::test_shipped_table_has_seven_more_rows_...`. The row is appended last, so every old row hash still holds; only the count/order pins change. The Orchestrator should relax those pins (e.g. `order[:21]` plus `len >= 21`) when merging. Root suite otherwise: 3359 passed, 5 failed, 5 skipped.

## Risks
- Wrong miss rule: if ICRA returns 200 with an HTML page for missing ids, they are correctly misses; if it returns a PDF for any id (e.g. a placeholder), the daily walk never ends (bounded by 3000 ids/run).
- ICRA ids are not guaranteed gapless; a gap of 25 or more ends a daily walk early (raise `ICRA_MISS_STREAK`).
- Ledger misses are final: an id that is empty today but published later is not re-asked by history (daily re-asks only ids above the max fetched).
- CRISIL listing is newest-100: a day with more than 100 releases loses rows unless deeper `starts` are used.

# BUILD S1-T12: mutual-fund portfolio files and AMFI monthly note

Spec: `specs/collect_gov.md` (S1-T12 addendum). Probe: `reports/S1-T12/PROBE_MF.md`. Code: `src/investos/acquire/gov_mf.py` (new), small wiring in `gov.py` (`main` only) and one line in `registry.py`. Backfill package untouched. Tests `tests/unit/acquire/test_collect_mf.py` (38). Full suite: 3120 passed, 5 skipped.

## Sources built
| source | what | history on the AMC page | requests |
|---|---|---|---|
| `mf_index` | the 5 listing pages, stored byte-exact each IST day (needed to get the version-tokened links) | n/a | 5/day |
| `amfi_monthly_note` | AMFI monthly note xls (category-wise flows, AUM, folios, SIP), `portal.amfiindia.com/spages/am<mon><yyyy>repo.xls` | 103 months, Apr 2018 to Oct 2026 | 1/month, 103 in history |
| `mf_portfolio` sbi | all-schemes monthly xlsx (~2.6 MB) | 42 months, Jan 2023 to Oct 2026 | 1/month, 42 |
| `mf_portfolio` nippon | all-schemes monthly xls | 171 months, Oct 2012 on | 1/month, 171 |
| `mf_portfolio` hdfc | one xlsx per scheme (113) | latest month only on the page | 113/month |
| `mf_portfolio` mirae | one xlsx per scheme (50) | latest month only | 50/month |
Daily: listing pages plus files of the current and previous month not yet stored (new months appear about the 10th). History: everything listed and not stored, newest first, 40 files per hourly slice (the existing hourly history job runs it after the NAV slice). Estimate: first history about 480 files, 12 hourly slices; then about 170 files a month. Resumable (manifest + per-source ledger `gov/<source>.windows.jsonl` keyed by file key).

## Honest limits
- No consolidated official holdings file exists (AMFI `scheme-wise-disclosure` is only a directory of AMC links).
- Not built: ICICI Prudential (script-rendered list, F5 challenge, button without href), UTI (JSON API endpoint not identified), Kotak, ABSL, Axis, DSP (not opened), and the other 48 AMCs. HDFC and Mirae older months (month picker not probed). SBI before 2023 (other file names, POST pickers). AMFI quarterly notes.
- Nothing was downloaded in the probe, so file types and URL shapes come from the page HTML and in-page fetches of two AMFI files and one SBI file. The month inside each sheet is not checked (checks: type magic, size, listing has links). Parse stage should verify.
- Link regexes were written from the live pages; a redesign makes the index `UNREADABLE` ("no portfolio links"), nothing wrong is stored.
- Script acceptance (no cookies, true UA) is untested; run `investos collect gov --source mf --dry-run` then `--source mf_index` on the Mac first (5 requests). `--smoke` is unchanged (5 sources).
- HDFC `VersionId` and SBI `sfvrsn` tokens change on re-upload: a re-uploaded file keeps its key and is skipped (manifest), so a corrected AMC file is not re-fetched; add a refetch rule if that matters.

## Mac local-config lines (config/investos.toml)
```
[rate_limits.hosts]
"www.amfiindia.com" = 1.0
"www.sbimf.com" = 1.0
"mf.nipponindiaim.com" = 1.0
"www.hdfcfund.com" = 1.0
"files.hdfcfund.com" = 1.0
"www.miraeassetmf.co.in" = 1.0
[collect.access.mf_index]
mode = "honest"
daily_cap = 40
[collect.access.amfi_monthly_note]
mode = "honest"
daily_cap = 40
[collect.access.mf_portfolio]
mode = "honest"
daily_cap = 600
```
(host lines are only needed if the local file overrides the example's `[rate_limits.hosts]`; the access blocks are optional, honest mode runs without them.)

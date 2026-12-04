"""S1-T8G review fixes (spec collect_backfill, "Review fixes of fix round 2"): D1 stored windows at the effective cap,
D3 gate stop on page n, D4 probe retry counted, D2 tests that kill the review's mutation survivors. No network."""
from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from _backfill_helpers import BfEnv, EpData, day, ts_text, write_table
from test_backfill_fix_round2 import PAGED, _shift, confirmed_env, mixed_env, paged_env, results_env, terr


def bcheck(e, monkeypatch):
    import investos.check.backfill_check as m
    monkeypatch.setattr(m, "_clock", lambda: e.now)
    from investos.check.cli import main
    buf = io.StringIO()
    code = main(["backfill"], cfg=e.cfg, stdout=buf)
    rep, d = "", Path(e.cfg.zones["reports"]) / "checks"
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        for r in json.loads(p.read_text()).get("results", []):
            rep += "\n".join([r.get("name", ""), r.get("message", "")] + list(r.get("details", []))) + "\n"
        p.unlink()
    return code, buf.getvalue() + rep


# ============================================================ D1: stored windows at the effective cap are reopened at read time
def stored_at_cap(tmp_path, via):
    """Night 1 with no cap known anywhere: 7-day windows of 10 rows a day (70 rows) are stored as fetched. Then the cap
    becomes known: through the table (the live block_deals case) or through the probe."""
    e = BfEnv(tmp_path, ids=["block_deals"], start_date="2026-11-19")
    e.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "max_window_days": 7, "row_cap": None,
                                                 "max_safe_rows": 400, "rows_per_day": 10.0})
    e.world.eps["block_deals"].density = lambda d: 10
    assert e.run().per_endpoint["block_deals"]["status"] == "complete"
    assert [x["rows"] for x in e.events("block_deals", "fetched")] == [70, 30]
    if via == "table":
        rows = [dict(r, row_cap="70") for r in e.rows]
        write_table(e.table_path, rows)
        e.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "max_window_days": 7, "row_cap": None,
                                                     "max_safe_rows": 400, "rows_per_day": 10.0})
    else:
        e.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "max_window_days": 7, "row_cap": 70,
                                                     "max_safe_rows": 400, "rows_per_day": 10.0})
    e.advance(60)
    return e


@pytest.mark.planted
@pytest.mark.parametrize("via", ["table", "probe"])
def test_D1_a_stored_window_at_the_effective_cap_is_refetched_as_halves_and_nothing_stored_is_touched(tmp_path, via):
    e = stored_at_cap(tmp_path, via)
    ledger_before = e.ledger_path("block_deals").read_bytes()
    keys_before = e.mkeys("block_deals")
    n_before = e.driver.n_fetch
    res = e.run(browser=e.fresh())
    assert res.per_endpoint["block_deals"]["status"] == "complete", res.per_endpoint
    assert e.driver.n_fetch - n_before == 2                                          # the two halves of the 70-row window
    assert e.ledger_path("block_deals").read_bytes().startswith(ledger_before)       # no existing ledger line is rewritten
    whole = "block_deals/2026-11-19_2026-11-25"
    assert set(keys_before) <= set(e.mkeys("block_deals")) and e.mkeys("block_deals").count(whole) == 1
    # halves are keyed by their own dates (as live: block_deals/2017-03-17_2017-03-20/a); Orchestrator fix 4 Dec
    assert {"block_deals/2026-11-19_2026-11-22/a", "block_deals/2026-11-23_2026-11-25/b"} <= set(e.mkeys("block_deals"))
    assert e.states("block_deals")[whole] == "fetched"                               # the whole keeps its line
    assert [x["rows"] for x in e.events("block_deals", "fetched")][-2:] == [40, 30]  # 19..22 and 23..25
    e.assert_counter()


@pytest.mark.parametrize("via", ["table", "probe"])
def test_D1_after_the_halves_are_done_the_next_run_asks_for_nothing(tmp_path, via):
    e = stored_at_cap(tmp_path, via)
    e.run(browser=e.fresh())
    n = e.driver.n_fetch
    e.advance(60)
    res = e.run(browser=e.fresh())
    assert res.per_endpoint["block_deals"]["status"] == "complete" and e.driver.n_fetch == n


def test_D1_status_does_not_count_the_capped_whole_as_done_and_lists_its_halves_as_pending(tmp_path):
    from investos.backfill.status import build_status
    e = stored_at_cap(tmp_path, "table")
    row = build_status(e.cfg, e.eps(), e.now)["endpoints"]["block_deals"]
    assert (row["done"], row["total"], row["pending"]) == (1, 3, 2), row


def test_D1_the_planner_width_uses_the_table_cap_when_the_probe_has_none(tmp_path):
    from investos.backfill.planner import plan_windows
    from _backfill_helpers import make_probe
    e = BfEnv(tmp_path, ids=["block_deals"], start_date="2026-11-19", row_cap="70")
    p = make_probe(e.ep("block_deals"), row_cap=None, max_window_days=7, rows_per_day=14.0, earliest_date="2026-11-19")
    ws = plan_windows(e.ep("block_deals"), p, date(2026, 11, 29))
    assert max(w.days for w in ws) == 4                                              # int(0.8 * 70 / 14)


def test_D1_the_check_reports_the_capped_whole_until_its_halves_are_done_and_then_stops(tmp_path, monkeypatch):
    e = stored_at_cap(tmp_path, "table")
    code, out = bcheck(e, monkeypatch)
    assert "cap_window" in out and "2026-11-19_2026-11-25" in out, out
    assert code != 0
    e.run(browser=e.fresh())
    code, out = bcheck(e, monkeypatch)
    assert "cap_window" not in out and code == 0, out


# ============================================================ D3: a gate stop on page n aborts cleanly
@pytest.mark.planted
def test_D3_a_daily_cap_refusal_on_page_two_is_a_clean_abort_not_a_failed_window(tmp_path, monkeypatch):
    from investos.backfill.collector import BackfillCollector
    init = BackfillCollector.__init__

    def small(self, *a, **kw):
        init(self, *a, **kw)
        self._daily_cap = 1                                                          # page 1 passes, page 2 is refused
    monkeypatch.setattr(BackfillCollector, "__init__", small)
    e = paged_env(tmp_path)                                                          # the first window needs 2 pages
    e.run()
    assert e.events("results_integrated", "failed") == []
    assert e.mkeys("results_integrated") == []
    assert e.world.eps["results_integrated"].page_log == [1]


# ============================================================ D4: the probe's retry counts in the 60-request limit
@pytest.mark.planted
def test_D4_a_probe_whose_every_request_needs_a_retry_still_sends_at_most_60_requests(tmp_path):
    e = results_env(tmp_path, lambda d: 0)                                           # no data: the probe uses its whole limit
    e.driver.fetch_hook = lambda n, u: terr() if n % 2 == 1 else None                # every first attempt fails, the retry works
    e.direct_probe("results")
    assert e.driver.n_fetch <= 60, e.driver.n_fetch


# ============================================================ D2: tests for the review's mutation survivors
def test_D2_a_stored_needs_review_entry_is_not_reported_as_confirmed_on_an_inconclusive_probe(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.write_probes(["announcements"], announcements={"status": "needs_review", "reasons": ["x"]})
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.probe_run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert "probe_inconclusive" not in res.per_endpoint["announcements"].get("reason", "")


def test_D2_a_total_that_needs_more_than_200_pages_fails_the_window_with_one_request(tmp_path):
    e = paged_env(tmp_path, density=lambda d: 4001, window=1)                        # 4001 rows / 20 = 201 pages
    e.run()
    f = e.events("results_integrated", "failed")
    assert f and all("more than" in x["reason"] for x in f)
    assert set(e.world.eps["results_integrated"].page_log) == {1} and e.mkeys("results_integrated") == []


def test_D2_the_check_accepts_stored_pages_of_a_recorded_window_and_flags_an_orphan_page(tmp_path, monkeypatch):
    e = paged_env(tmp_path)
    e.run()
    assert "results_integrated/2026-11-19_2026-11-25/p2" in e.mkeys("results_integrated")
    code, out = bcheck(e, monkeypatch)
    assert "unrecorded_fetch" not in out and code == 0, out                          # a page is recorded by its window's line
    e.store.store("backfill_results_integrated", b'{"data":[],"totalCount":0}', url="https://x.invalid/a",
                  source_version="backfill-v1", logical_key="results_integrated/2026-11-01_2026-11-07/p2",
                  run_id="r9", fetched_at=e.now, access_mode="real_browser", request_headers=None,
                  final_url="https://x.invalid/a", fetch_host="www.nseindia.com")
    code, out = bcheck(e, monkeypatch)
    assert "unrecorded_fetch" in out and "2026-11-01_2026-11-07/p2" in out, out      # its window has no ledger line


def test_D2_a_date_candidate_with_an_unparsable_value_counts_as_outside_the_window(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2026-11-01", date_field="")
    e.world.eps["announcements"].earliest = date(2026, 11, 1)
    e.world.eps["announcements"].row_hook = lambda rows, s, t: [
        {"broadcastDate": r["an_dt"] if i % 2 == 0 else "-", "submissionDate": r["an_dt"], "symbol": r["symbol"]}
        for i, r in enumerate(rows)]
    r = e.direct_probe("announcements")
    assert r.date_field == "submissionDate" and r.status == "confirmed", (r.date_field, r.reasons)


def test_D2_a_paged_endpoint_gets_no_audit_even_when_every_window_is_due(tmp_path):
    e = paged_env(tmp_path, density=lambda d: 5, window=7)
    e.set_bf(audit_every=1)
    e.run()
    assert e.events("results_integrated", "split") == [] and e.mkeys("results_integrated").count(
        "results_integrated/2026-11-19_2026-11-25/a") == 0
    assert e.world.eps["results_integrated"].page_log == [1, 2, 1]

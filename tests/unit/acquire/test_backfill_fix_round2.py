"""S1-T8G: regression tests of backfill fix round 2 (spec collect_backfill, section "Fix round 2 (G1-G8)").
Live evidence: Mac nights 28 Nov-4 Dec 2026 (briefs/S1-T8G.md). No network, no browser, no system clock."""
from __future__ import annotations

import csv
import json
import re
from datetime import date, timedelta

import pytest

from _backfill_helpers import (BfEnv, EXAMPLE_TOML, IN, NIGHT1, SHIPPED_TABLE, EpData, day, day_text, one, table_row)
from _collector_helpers import logs  # noqa: F401


def terr(msg="network error"):
    from investos.acquire.base import TransportError
    return TransportError(msg)


def api(u: str, eid: str) -> bool:
    return f"/api/{eid}" in u


def shipped(eid: str) -> dict:
    with SHIPPED_TABLE.open(newline="", encoding="utf-8") as fh:
        return {r["endpoint_id"]: r for r in csv.DictReader(fh)}[eid]


def baseline_counts(tmp_path, ids, **row_over):
    """Fetches and anchors of an undisturbed probe run of the same endpoints."""
    b = BfEnv(tmp_path / "base", ids=ids, **row_over)
    b.probe_run()
    return b.driver.n_fetch, len(b.driver.anchors)


# ============================================================ G1: the probe refreshes the session like the run does (F10)
def test_G1_one_transport_error_in_the_probe_refreshes_the_anchor_once_and_retries_the_request(tmp_path):
    n0, a0 = baseline_counts(tmp_path, ["announcements"])
    e = BfEnv(tmp_path / "x", ids=["announcements"])
    e.driver.fetch_hook = lambda n, u: terr() if n == 2 else None
    res = e.probe_run()
    assert res.per_endpoint["announcements"]["status"] == "confirmed", res.per_endpoint
    assert e.driver.n_fetch == n0 + 1 and len(e.driver.anchors) == a0 + 1     # one failed attempt, one refresh
    assert e.driver.fetched[1] == e.driver.fetched[2]                          # the same URL again
    assert len(e.driver.launches) == 1                                         # never another identity
    e.assert_counter()                                                         # the refresh is in the night budget


@pytest.mark.planted
def test_G1_a_probe_request_that_fails_after_its_refresh_costs_one_anchor_and_one_retry_not_four_attempts(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.driver.fetch_hook = lambda n, u: terr() if n >= 2 else None
    res = e.probe_run()
    assert e.driver.n_fetch == 3 and len(e.driver.anchors) == 2                # fetch, fail, refresh, retry, fail, stop
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert res.status != "blocked" and res.exit_code == 0 and not any(e.block_hosts().values())
    e.assert_counter()


@pytest.mark.planted
def test_G1_three_refreshed_failures_in_a_row_stop_the_probe_for_the_night_as_session_stale(tmp_path):
    ids = ["announcements", "pit", "corporate_actions", "bulk_deals"]
    e = BfEnv(tmp_path, ids=ids)
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.probe_run()
    assert res.status == "stopped" and "session_stale" in res.reason and res.exit_code == 0
    assert e.driver.n_fetch == 6 and len(e.driver.anchors) == 6                # 3 endpoints x (fetch, refresh, retry)
    assert not any(api(u, "bulk_deals") for u in e.driver.fetched)             # the fourth endpoint is never touched
    assert not any(a.endswith("/page/bulk_deals") for a in e.driver.anchors)
    assert not any(e.block_hosts().values())
    e.assert_counter()


@pytest.mark.planted
def test_G1_the_probe_streak_needs_to_be_consecutive_a_probed_endpoint_resets_it(tmp_path):
    ids = ["announcements", "pit", "corporate_actions", "bulk_deals", "block_deals"]
    e = BfEnv(tmp_path, ids=ids)
    e.driver.fetch_hook = lambda n, u: None if api(u, "corporate_actions") else terr()
    res = e.probe_run()
    assert not (res.status == "stopped" and "session_stale" in res.reason), (res.status, res.reason)
    assert any(api(u, "block_deals") for u in e.driver.fetched)                # the fifth endpoint was probed
    assert res.per_endpoint["corporate_actions"]["status"] == "confirmed"
    assert len(e.driver.anchors) == 4 * 2 + 1                                   # every failing endpoint refreshed once


def test_G1_a_403_in_the_probe_is_still_a_block_without_a_refresh(tmp_path):
    from _backfill_helpers import status_result
    e = BfEnv(tmp_path, ids=["announcements"])
    e.driver.fetch_hook = lambda n, u: status_result(403, u) if n == 2 else None
    res = e.probe_run()
    assert res.status == "blocked" and len(e.driver.anchors) == 1 and e.driver.n_fetch == 2


# ============================================================ G2: an inconclusive probe never demotes a confirmation
def confirmed_env(tmp_path, ids=("announcements", "pit")):
    e = BfEnv(tmp_path, ids=list(ids))
    e.write_probes(list(ids), **{"*": {"earliest_date": "2026-11-19"}})
    return e


def probe_entry_of(e, eid):
    from investos.backfill.probe import load_probe_file
    return load_probe_file(e.cfg)[eid]


@pytest.mark.planted
def test_G2_network_errors_only_keep_the_previous_confirmation_for_the_same_table_row(tmp_path, logs):
    e = confirmed_env(tmp_path)
    before = {i: probe_entry_of(e, i) for i in ("announcements", "pit")}
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.probe_run()
    for i in ("announcements", "pit"):
        assert e.probe(i) is not None and e.probe(i).status == "confirmed", i
        assert probe_entry_of(e, i) == before[i]                                # the entry is untouched (probed_at too)
        assert res.per_endpoint[i]["status"] == "confirmed"
        assert "probe_inconclusive" in res.per_endpoint[i]["reason"]
    ev = [r for r in logs() if r["event"] == "probe_inconclusive"]
    assert sorted(r["fields"]["endpoint"] for r in ev) == ["announcements", "pit"]
    assert all(r["level"] == "WARNING" and r["fields"].get("reason") for r in ev)
    e.advance(60)
    run = e.run(browser=e.fresh())                                              # and the run is not refused
    assert run.per_endpoint["announcements"]["status"] != "refused"


@pytest.mark.planted
def test_G2_a_network_error_late_in_the_probe_is_still_inconclusive(tmp_path):
    e = confirmed_env(tmp_path, ["announcements"])
    e.driver.fetch_hook = lambda n, u: terr() if n >= 10 else None
    e.probe_run()
    assert e.probe("announcements").status == "confirmed"


def test_G2_without_a_previous_confirmation_network_errors_stay_needs_review(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.probe_run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert e.probe("announcements").status == "needs_review"


def test_G2_a_previous_needs_review_is_not_promoted_by_network_errors(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.write_probes(["announcements"], announcements={"status": "needs_review", "reasons": ["x"]})
    e.driver.fetch_hook = lambda n, u: terr()
    e.probe_run()
    assert e.probe("announcements").status == "needs_review"


def test_G2_a_previous_confirmation_for_an_edited_table_row_does_not_count(tmp_path):
    e = confirmed_env(tmp_path, ["announcements"])
    rows = [dict(r) for r in e.rows]
    rows[0]["start_date"] = "2026-10-01"                                        # the row_hash changes
    from _backfill_helpers import write_table
    write_table(e.table_path, rows)
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.probe_run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert e.probe("announcements").status == "needs_review"


def test_G2_real_evidence_still_demotes_a_previous_confirmation(tmp_path):
    e = confirmed_env(tmp_path, ["announcements"])
    e.world.eps["announcements"].mode = "empty_obj"                             # not json rows: evidence, not a network error
    res = e.probe_run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert e.probe("announcements").status == "needs_review"


def test_G2_a_block_still_demotes_nothing_and_stops(tmp_path):
    from _backfill_helpers import status_result
    e = confirmed_env(tmp_path, ["announcements"])
    e.driver.fetch_hook = lambda n, u: status_result(429, u)
    res = e.probe_run()
    assert res.status == "blocked"


# ============================================================ G3: shareholding filters on submissionDate
def test_G3_the_shipped_shareholding_row_names_submission_date_as_its_date_field():
    assert shipped("shareholding")["date_field"] == "submissionDate"


def share_env(tmp_path, field="submissionDate"):
    e = BfEnv(tmp_path, ids=["shareholding"], start_date="2026-01-01", date_field=field)
    ep = e.world.eps["shareholding"]
    ep.earliest = date(2026, 1, 1)

    def hook(rows, s, t):                                                       # broadcastDate comes first, one day late
        return [{"broadcastDate": _shift(r["an_dt"]), "submissionDate": r["an_dt"], "symbol": r["symbol"]} for r in rows]
    ep.row_hook = hook
    return e


_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _shift(text: str) -> str:
    dd, mon, yy = text[:11].split("-")
    d = date(int(yy), _MON.index(mon) + 1, int(dd)) + timedelta(days=1)
    return day_text(d, False) + text[11:]


def test_G3_the_probe_takes_the_date_field_of_the_table_when_the_rows_have_it(tmp_path):
    e = share_env(tmp_path)
    r = e.direct_probe("shareholding", symbols=["AAA"])
    assert r.date_field == "submissionDate"


def test_G3_failed_date_outside_window_windows_are_retried_on_a_later_night_and_become_fetched(tmp_path):
    e = one(BfEnv(tmp_path, ids=["announcements"]), probe={"date_field": "broadcast"})
    e.world.eps["announcements"].row_hook = lambda rows, s, t: [dict(r, broadcast=_shift(r["an_dt"])) for r in rows]
    e.run()
    failed = e.events("announcements", "failed")
    assert len(failed) == 10 and all("date outside window" in f["reason"] for f in failed)
    assert e.mkeys("announcements") == []
    e.write_probes(["announcements"], announcements={"earliest_date": "2026-11-19", "date_field": "an_dt"})   # the fixed row
    e.next_night()
    res = e.run(browser=e.fresh())
    assert res.per_endpoint["announcements"]["status"] == "complete"
    assert len(e.mkeys("announcements")) == 11                                  # 10 old windows and the new day
    assert set(e.states("announcements").values()) == {"fetched"}


# ============================================================ G4: a capped day cannot decide inclusivity
def capped_env(tmp_path, eid="bulk_deals", density=None, incl="", cap=70):
    e = BfEnv(tmp_path, ids=[eid], start_date="2026-01-01", row_cap=cap, to_inclusive=incl)
    w = e.world.eps[eid]
    w.cap, w.earliest = cap, date(2025, 6, 1)
    w.density = density or (lambda d: 100 if d >= date(2026, 11, 25) else 5)
    return e


@pytest.mark.parametrize("eid", ["bulk_deals", "block_deals"])
def test_G4_days_at_the_row_cap_are_skipped_and_an_uncapped_day_decides(tmp_path, eid):
    e = capped_env(tmp_path, eid)
    r = e.direct_probe(eid)
    assert r.to_inclusive is True
    assert not any("ambiguous" in x for x in r.reasons), r.reasons


@pytest.mark.planted
def test_G4_when_every_reference_day_is_capped_the_table_to_inclusive_is_used(tmp_path):
    e = capped_env(tmp_path, density=lambda d: 100, incl="no")
    r = e.direct_probe("bulk_deals")
    assert r.to_inclusive is False
    assert not any("ambiguous" in x or "inclusiv" in x for x in r.reasons), r.reasons


@pytest.mark.planted
def test_G4_when_every_reference_day_is_capped_and_the_table_is_silent_it_is_inconclusive_not_ambiguous(tmp_path):
    e = capped_env(tmp_path, density=lambda d: 100, incl="")
    r = e.direct_probe("bulk_deals")
    assert r.status == "needs_review"
    assert any("inconclusive" in x for x in r.reasons) and not any("ambiguous" in x for x in r.reasons), r.reasons


def test_G4_a_real_ambiguity_on_an_uncapped_day_is_still_ambiguous(tmp_path):
    e = capped_env(tmp_path, density=lambda d: 5)
    e.world.eps["bulk_deals"].row_hook = lambda rows, s, t: rows[:1] if s != t else rows     # the window ending on the day loses rows
    r = e.direct_probe("bulk_deals")
    assert any("ambiguous" in x for x in r.reasons) or r.status == "needs_review"


# ============================================================ G5: pit and pit_gg eras
def test_G5_the_shipped_pit_row_ends_on_2026_05_07_and_pit_gg_starts_before_that():
    pit, gg = shipped("pit"), shipped("pit_gg")
    assert pit["end_date"] == "2026-05-07"
    assert gg["end_date"] == "" and gg["start_date"] != "" and gg["start_date"] <= pit["end_date"]
    assert pit["status"] == gg["status"] == "to_probe"


def test_G5_the_shipped_table_still_loads_with_the_era_dates():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    assert eps["pit"].end_date == date(2026, 5, 7) and eps["pit_gg"].end_date is None


def test_G5_the_probe_finds_the_first_date_of_pit_gg_itself(tmp_path):
    first = date(2025, 9, 10)
    e = BfEnv(tmp_path, ids=["pit_gg"], start_date="2025-01-01")
    e.world.eps["pit_gg"] = EpData("pit_gg")
    e.world.eps["pit_gg"].earliest = first
    r = e.direct_probe("pit_gg")
    assert first - timedelta(days=6) <= r.earliest_date <= first, r.earliest_date


# ============================================================ G6: the last-date search is not ended by empty windows
def results_env(tmp_path, density, latest=None, start="2010-01-01"):
    e = BfEnv(tmp_path, ids=["results"], start_date=start)
    w = e.world.eps["results"]
    w.earliest, w.latest, w.density = date(2005, 1, 1), latest, density
    return e


def season(d: date) -> int:
    """Results seasons only: the first 14 days of Feb, May, Aug, Nov; 1-7 Jan has rows up to 2014 (the night evidence)."""
    if d.year <= 2014 and d.month == 1 and d.day <= 7:
        return 3
    if d.year == 2014 and d.month == 12 and 14 <= d.day <= 21:
        return 3
    return 4 if d.month in (2, 5, 8, 11) and d.day <= 14 else 0


@pytest.mark.planted
def test_G6_data_after_a_year_whose_january_week_is_empty_is_still_found(tmp_path):
    last = date(2025, 2, 14)
    e = results_env(tmp_path, season, latest=last)
    r = e.direct_probe("results")
    assert r.last_date_with_data is not None, r.reasons
    assert last <= r.last_date_with_data <= last + timedelta(days=6), r.last_date_with_data    # not 2014-12-21
    assert e.driver.n_fetch <= 60


@pytest.mark.planted
def test_G6_a_single_old_day_after_years_of_empty_windows_is_found_within_the_request_limit(tmp_path):
    last = date(2019, 6, 13)
    e = results_env(tmp_path, lambda d: 2 if d == last else 0, latest=None)
    r = e.direct_probe("results")
    assert r.last_date_with_data is not None, r.reasons
    assert last <= r.last_date_with_data <= last + timedelta(days=6)
    assert e.driver.n_fetch <= 60 and r.status == "needs_review"
    assert any(r.last_date_with_data.isoformat() in x for x in r.reasons)


@pytest.mark.planted
def test_G6_data_that_starts_after_the_start_date_week_samples_is_found(tmp_path):
    last = date(2024, 8, 9)
    e = results_env(tmp_path, lambda d: 3 if date(2016, 3, 1) <= d <= last and d.day in (9, 10) else 0, latest=last)
    r = e.direct_probe("results")
    assert r.last_date_with_data is not None and last <= r.last_date_with_data <= last + timedelta(days=6), r.reasons


def test_G6_an_endpoint_with_no_data_at_all_stays_unknown_without_exceeding_the_limit(tmp_path):
    e = results_env(tmp_path, lambda d: 0)
    r = e.direct_probe("results")
    assert r.last_date_with_data is None and r.status == "needs_review"
    assert e.driver.n_fetch <= 60


# ============================================================ G7: the block_deals "inconsistent rows in an audit"
def block_env(tmp_path, table_cap):
    e = BfEnv(tmp_path, ids=["block_deals"], start_date="2026-11-19", row_cap="" if table_cap is None else table_cap)
    e.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "max_window_days": 7, "row_cap": None,
                                                 "max_safe_rows": 30, "rows_per_day": 5.0})
    w = e.world.eps["block_deals"]
    w.cap, w.density = 70, lambda d: 12                                          # a hidden cap of 70: 7 days = 84 rows
    return e


@pytest.mark.planted
def test_G7_a_window_at_the_cap_the_table_names_is_split_not_stored_and_the_audit_stays_quiet(tmp_path):
    e = block_env(tmp_path, 70)
    res = e.run()
    assert res.per_endpoint["block_deals"]["status"] == "complete", res.per_endpoint
    assert e.probe("block_deals").status == "confirmed"
    sp = e.events("block_deals", "split")
    assert [s["start"] + ".." + s["end"] for s in sp] == ["2026-11-19..2026-11-25"]
    keys = e.mkeys("block_deals")
    assert "block_deals/2026-11-19_2026-11-25" not in keys
    assert {"block_deals/2026-11-19_2026-11-22/a", "block_deals/2026-11-23_2026-11-25/b"} <= set(keys)
    from _backfill_helpers import live_windows, tiles
    ws = live_windows(e, "block_deals")
    assert tiles(ws) and ws[0][0] == day("2026-11-19") and ws[-1][1] == day("2026-11-28")


def test_G7_the_effective_cap_is_the_probe_cap_and_else_the_table_cap(tmp_path):
    from investos.backfill.collector import make_collector_class
    e = block_env(tmp_path, 70)
    assert make_collector_class(e.ep("block_deals"), e.probe("block_deals")).page_limit == 70
    e.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "row_cap": 50})
    assert make_collector_class(e.ep("block_deals"), e.probe("block_deals")).page_limit == 50
    n = BfEnv(tmp_path / "n", ids=["block_deals"], start_date="2026-11-19")
    n.write_probes(["block_deals"], block_deals={"earliest_date": "2026-11-19", "row_cap": None})
    assert make_collector_class(n.ep("block_deals"), n.probe("block_deals")).page_limit is None


def test_G7_a_hidden_truncation_with_no_cap_known_anywhere_is_still_caught_by_the_audit(tmp_path):
    e = block_env(tmp_path, None)
    res = e.run()
    assert res.per_endpoint["block_deals"]["status"] == "needs_review"          # the audit is the net when no cap is known
    assert e.probe("block_deals").status == "needs_review"


def test_G7_the_shipped_block_deals_row_carries_the_cap_of_its_api_sibling():
    assert shipped("block_deals")["row_cap"] == shipped("bulk_deals")["row_cap"] == "70"


# ============================================================ G8: every requestable endpoint has its access block
def test_G8_every_endpoint_with_an_api_path_has_its_access_block_in_the_example_toml():
    text = EXAMPLE_TOML.read_text()
    with SHIPPED_TABLE.open(newline="", encoding="utf-8") as fh:
        ids = [r["endpoint_id"] for r in csv.DictReader(fh) if r["api_path"]]
    assert "pit_gg" in ids
    for i in ids:
        assert f"[collect.access.backfill_{i}]" in text, i


def test_G8_the_pit_gg_block_is_like_the_other_backfill_blocks():
    text = EXAMPLE_TOML.read_text()
    m = re.search(r"# \[collect\.access\.backfill_pit_gg\]\n# mode = \"real_browser\"\n# daily_cap = 9000\n", text)
    assert m is not None
    assert text.count("# mode = \"real_browser\"") >= text.count("[collect.access.backfill_")


def test_G8_uncommenting_all_backfill_blocks_gives_a_loadable_config(tmp_path):
    from investos.core.config import load_config
    for z in ("data/raw", "data/manifests", "data/canonical", "data/ledger", "reports", "registry", "db/migrations"):
        (tmp_path / z).mkdir(parents=True, exist_ok=True)
    (tmp_path / "pyproject.toml").write_text("")
    out, on = [], False
    for l in EXAMPLE_TOML.read_text().splitlines():
        if l.startswith("# [backfill]") or l.startswith("# [collect.access.backfill_"):
            on = True
        elif l.startswith("#") and on and re.match(r"# [a-z_]+ += ", l):
            pass
        elif not l.startswith("# [") and on and not re.match(r"# [a-z_]+ += ", l):
            on = False
        out.append(l[2:] if on and l.startswith("# ") else l)
    p = tmp_path / "investos.toml"
    p.write_text("\n".join(out) + "\n")
    cfg = load_config(p, repo_root=tmp_path, env={})
    assert "backfill_pit_gg" in cfg.collect.access and cfg.collect.access["backfill_pit_gg"].daily_cap == 9000


# ============================================================ G3b: the date field is the one that holds for every sampled row
def mixed_env(tmp_path, csv_field="", both_bad=False):
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2026-11-01", date_field=csv_field)
    e.world.eps["announcements"].earliest = date(2026, 11, 1)

    def hook(rows, s, t):                                                       # broadcastDate first; late on every second row
        out = []
        for i, r in enumerate(rows):
            late = _shift(r["an_dt"]) if i % 2 else r["an_dt"]
            out.append({"broadcastDate": late, "submissionDate": late if both_bad else r["an_dt"], "symbol": r["symbol"]})
        return out
    e.world.eps["announcements"].row_hook = hook
    return e


def test_G3b_with_no_table_field_the_probe_takes_the_candidate_that_is_inside_the_window_for_all_rows(tmp_path):
    r = mixed_env(tmp_path).direct_probe("announcements")
    assert r.date_field == "submissionDate" and r.status == "confirmed", (r.date_field, r.reasons)


def test_G3b_the_table_field_wins_only_when_it_passes_the_check(tmp_path):
    bad = mixed_env(tmp_path / "bad", csv_field="broadcastDate").direct_probe("announcements")
    assert bad.date_field == "submissionDate" and bad.status == "confirmed", (bad.date_field, bad.reasons)
    good = mixed_env(tmp_path / "good", csv_field="submissionDate").direct_probe("announcements")
    assert good.date_field == "submissionDate" and good.status == "confirmed"


def test_G3b_the_table_field_still_wins_when_several_candidates_pass(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2026-11-01", date_field="second")
    e.world.eps["announcements"].earliest = date(2026, 11, 1)
    e.world.eps["announcements"].row_hook = lambda rows, s, t: [{"first": r["an_dt"], "second": r["an_dt"],
                                                                  "symbol": r["symbol"]} for r in rows]
    assert e.direct_probe("announcements").date_field == "second"


@pytest.mark.planted
def test_G3b_when_no_candidate_passes_the_endpoint_is_needs_review_with_counts_per_candidate(tmp_path):
    r = mixed_env(tmp_path, both_bad=True).direct_probe("announcements")
    assert r.status == "needs_review"
    text = "; ".join(r.reasons)
    assert re.search(r"broadcastDate \d+/\d+", text) and re.search(r"submissionDate \d+/\d+", text), r.reasons


# ============================================================ G9: results_integrated and the opt-in pagination mode
PAGED = ("/api/results_integrated?index=equities&from_date={from}&to_date={to}&period_ended=all"
         "&type=Integrated%20Filing-%20Financials&page={page:totalCount}&size=20")


def paged_env(tmp_path, density=lambda d: 5, window=7, total_hook=None, ignored=False):
    e = BfEnv(tmp_path, ids=["results_integrated"], start_date="2026-11-01", api_path=PAGED, rows_path="data")
    w = e.world.eps["results_integrated"] = EpData("results_integrated")
    w.earliest, w.density, w.page_size, w.total_hook, w.page_ignored = date(2026, 11, 1), density, 20, total_hook, ignored
    e.write_probes(["results_integrated"], results_integrated={"earliest_date": "2026-11-19", "rows_path": "data",
                                                               "max_window_days": window, "max_safe_rows": 100})
    return e


def test_G9_the_shipped_results_integrated_row_is_the_endpoint_read_from_the_page_network_log():
    from investos.backfill.endpoints import load_endpoints
    r = shipped("results_integrated")
    assert r["page_url"] == "/companies-listing/corporate-integrated-filing?integratedType=integratedfilingfinancials"
    assert r["anchor_url"] == "/companies-listing/corporate-integrated-filing"
    assert r["api_path"] == ("/api/integrated-filing-results?index=equities&from_date={from}&to_date={to}&period_ended=all"
                             "&type=Integrated%20Filing-%20Financials&page={page:totalCount}&size=20")
    assert r["rows_path"] == "data" and r["date_format"] == "DD-MM-YYYY" and r["status"] == "to_probe"
    assert r["end_date"] == "" and r["date_field"] == "" and r["to_inclusive"] == ""      # the probe decides both
    assert "2024-01-01" <= r["start_date"] <= "2025-01-01"
    assert "broadcast_Date" in r["known_at_rule"] and "creation_Date" in r["known_at_rule"]
    ep = load_endpoints(SHIPPED_TABLE)["results_integrated"]
    assert ep.requestable and ep.page_size == 20 and ep.total_path == "totalCount"
    from investos.backfill.endpoints import build_url
    assert build_url(ep, IN, date(2026, 11, 27), date(2026, 12, 4), page=1) == (
        IN + "/api/integrated-filing-results?index=equities&from_date=27-11-2026&to_date=04-12-2026&period_ended=all"
        "&type=Integrated%20Filing-%20Financials&page=1&size=20")


def test_G9_every_other_shipped_row_is_not_paginated_and_the_header_is_unchanged():
    from investos.backfill.endpoints import COLUMNS, load_endpoints
    from _backfill_helpers import COLS
    assert tuple(COLS) == COLUMNS
    for i, ep in load_endpoints(SHIPPED_TABLE).items():
        if i != "results_integrated":
            assert ep.page_size is None and ep.total_path is None, i


@pytest.mark.parametrize("path", [
    "/api/x?from_date={from}&to_date={to}&page={page}&size=20",                    # {page} needs its total path
    "/api/x?from_date={from}&to_date={to}&page={page:totalCount}",                 # a page size must be named
    "/api/x?from_date={from}&to_date={to}&page={page:}&size=20",
    "/api/x?from_date={from}&to_date={to}&page={page:totalCount}&page={page:totalCount}&size=20",
    "/api/x?from_date={from}&to_date={to}&page={page:../x}&size=20"])
def test_G9_a_malformed_pagination_placeholder_is_refused(tmp_path, path):
    from _backfill_helpers import write_table
    from investos.backfill.endpoints import EndpointTableError, load_endpoints
    write_table(tmp_path / "t.csv", [table_row("x1", api_path=path, rows_path="data")])
    with pytest.raises(EndpointTableError):
        load_endpoints(tmp_path / "t.csv")


def test_G9_pagination_without_a_rows_path_is_refused(tmp_path):
    from _backfill_helpers import write_table
    from investos.backfill.endpoints import EndpointTableError, load_endpoints
    write_table(tmp_path / "t.csv", [table_row("x1", api_path="/api/x?from_date={from}&page={page:totalCount}&size=20")])
    with pytest.raises(EndpointTableError):
        load_endpoints(tmp_path / "t.csv")


def test_G9_a_window_with_more_rows_than_a_page_is_fetched_page_by_page_and_every_page_is_stored_raw(tmp_path):
    e = paged_env(tmp_path)                                                        # 7 days x 5 = 35 rows (2 pages), then 15 (1 page)
    res = e.run()
    assert res.per_endpoint["results_integrated"]["status"] == "complete", res.per_endpoint
    w = e.world.eps["results_integrated"]
    assert w.page_log == [1, 2, 1] and e.driver.n_fetch == 3
    urls = [u for u in e.driver.fetched]
    assert "page=1&size=20" in urls[0] and "page=2&size=20" in urls[1]
    assert e.mkeys("results_integrated") == ["results_integrated/2026-11-19_2026-11-25",
                                             "results_integrated/2026-11-19_2026-11-25/p2",
                                             "results_integrated/2026-11-26_2026-11-28"]
    from investos.acquire.manifest import ManifestStore  # noqa: F401
    ent = e.store.get_by_key("backfill_results_integrated", "results_integrated/2026-11-19_2026-11-25/p2")
    assert len(json.loads(e.store.read_bytes("backfill_results_integrated", ent.sha256))["data"]) == 15
    done = e.events("results_integrated", "fetched")
    assert [d["rows"] for d in done] == [35, 15]                                   # rows = totalCount, not the page 1 size
    first = e.store.get_by_key("backfill_results_integrated", "results_integrated/2026-11-19_2026-11-25")
    assert done[0]["sha256"] == first.sha256 and done[0]["logical_key"] == "results_integrated/2026-11-19_2026-11-25"
    e.assert_counter()                                                             # every page is a request of the night


def test_G9_a_window_of_up_to_one_page_costs_one_request_and_an_empty_window_is_stored_as_empty(tmp_path):
    e = paged_env(tmp_path, density=lambda d: 3 if d.day % 2 else 0, window=1)
    res = e.run()
    assert res.per_endpoint["results_integrated"]["status"] == "complete"
    assert e.world.eps["results_integrated"].page_log == [1] * 10 and e.driver.n_fetch == 10
    assert len(e.events("results_integrated", "empty")) == 5 and len(e.events("results_integrated", "fetched")) == 5
    assert not [k for k in e.mkeys("results_integrated") if "/p" in k.split("_")[-1]]


@pytest.mark.planted
def test_G9_a_page_count_mismatch_is_a_failed_window_with_nothing_stored_not_a_truncation(tmp_path):
    e = paged_env(tmp_path, total_hook=lambda t: 40 if t == 35 else t)           # claims 40, serves 35
    e.run()
    st = e.states("results_integrated")
    assert st["results_integrated/2026-11-19_2026-11-25"] == "failed" and st["results_integrated/2026-11-26_2026-11-28"] == "fetched"
    f = e.events("results_integrated", "failed")
    assert len(f) == 1 and "mismatch" in f[0]["reason"].lower() and "40" in f[0]["reason"] and "35" in f[0]["reason"]
    assert e.mkeys("results_integrated") == ["results_integrated/2026-11-26_2026-11-28"]      # no page of the failed window
    assert e.events("results_integrated", "split") == []                            # never treated as a cap


@pytest.mark.planted
def test_G9_pages_that_are_identical_because_the_page_parameter_is_ignored_are_a_failure(tmp_path):
    e = paged_env(tmp_path, density=lambda d: 40, window=1, ignored=True)         # 40 rows claimed, page 1 served twice
    e.run()
    f = e.events("results_integrated", "failed")
    assert f and all("identical" in x["reason"] for x in f)
    assert e.mkeys("results_integrated") == [] and e.events("results_integrated", "fetched") == []


@pytest.mark.planted
def test_G9_the_page_echoed_in_the_response_is_not_relied_on(tmp_path):
    e = paged_env(tmp_path)                                                        # the fake always echoes page 0
    assert e.run().per_endpoint["results_integrated"]["status"] == "complete"
    assert e.world.eps["results_integrated"].page_log[:2] == [1, 2]


def test_G9_the_probe_counts_rows_by_totalcount_so_a_page_size_is_never_read_as_a_cap(tmp_path):
    e = BfEnv(tmp_path, ids=["results_integrated"], start_date="2026-11-01", api_path=PAGED, rows_path="data")
    w = e.world.eps["results_integrated"] = EpData("results_integrated")
    w.earliest, w.page_size = date(2026, 11, 1), 20
    r = e.direct_probe("results_integrated")
    assert r.row_cap is None and r.max_safe_rows >= 35 and r.rows_path == "data", (r.row_cap, r.max_safe_rows, r.reasons)
    assert r.status == "confirmed", r.reasons
    assert e.driver.n_fetch <= 60 and all("page=1&size=20" in u for u in e.driver.fetched)

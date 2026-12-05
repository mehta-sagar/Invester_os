"""S1-T8F: regression tests of the S1-T8 fix round (spec collect_backfill, section "Fix round S1-T8F", rules F1-F9).
Each test names the defect (D1...) of reports/S1-T8/review.md it traces to."""
from __future__ import annotations

import fcntl
import json
import os
import threading
from collections import Counter
from datetime import date, timedelta

import pytest

from _backfill_helpers import (BfEnv, COM, IDS, IN, SHIPPED_TABLE, THIRD, EpData, day, html_result, one, status_result,
                               table_row, window_urls, write_table)


def load(path):
    from investos.backfill.endpoints import load_endpoints
    return load_endpoints(path)


def table_error():
    from investos.backfill.endpoints import EndpointTableError
    return EndpointTableError


def fetch_days(e, eid="announcements"):
    return [w for w in e.world.eps[eid].windows]


# ============================================================ D1 / F1: endpoint eras
def test_F1a_end_date_is_read_part_of_the_row_hash_and_empty_means_open(tmp_path):
    eps = load(write_table(tmp_path / "t.csv", [table_row("a", end_date="2026-11-20"), table_row("b")]))
    assert eps["a"].end_date == date(2026, 11, 20) and eps["b"].end_date is None
    other = load(write_table(tmp_path / "u.csv", [table_row("a")]))["a"]
    assert eps["a"].row_hash() != other.row_hash()


@pytest.mark.planted
@pytest.mark.parametrize("bad", ["2026-13-01", "20-11-2026", "2026-10-31", "1989-12-31"])
def test_F1a_a_bad_end_date_is_refused(tmp_path, bad):
    with pytest.raises(table_error()):
        load(write_table(tmp_path / "t.csv", [table_row("a", end_date=bad)]))        # start_date is 2026-11-01


@pytest.mark.parametrize("status", ["to_probe", "disabled"])
def test_F1c_an_empty_api_path_loads_for_to_probe_and_disabled_rows(tmp_path, status):
    eps = load(write_table(tmp_path / "t.csv", [table_row("a", api_path="", params="", status=status)]))
    assert eps["a"].api_path == ""


@pytest.mark.planted
@pytest.mark.parametrize("status", ["probed", "confirmed", "needs_review"])
def test_F1c_an_empty_api_path_is_refused_for_every_other_status(tmp_path, status):
    with pytest.raises(table_error()):
        load(write_table(tmp_path / "t.csv", [table_row("a", api_path="", params="", status=status)]))


def test_F1b_the_planner_never_plans_past_end_date(tmp_path):
    from investos.backfill.planner import plan_windows
    e = BfEnv(tmp_path, ids=["pit"], start_date="2025-05-01", end_date="2025-06-27")
    e.write_probes(["pit"], pit={"earliest_date": "2025-05-01", "max_window_days": 7})
    ws = plan_windows(e.ep("pit"), e.probe("pit"), date(2026, 11, 29))
    assert ws[0].start == day("2025-05-01") and ws[-1].end == day("2025-06-27")
    assert all(w.end <= day("2025-06-27") and w.days <= 7 for w in ws)
    assert all(a.end + timedelta(days=1) == b.start for a, b in zip(ws, ws[1:]))


def test_F1b_an_end_date_before_the_earliest_date_plans_nothing(tmp_path):
    from investos.backfill.planner import plan_windows
    e = BfEnv(tmp_path, ids=["pit"], start_date="2025-05-01", end_date="2025-06-27")
    e.write_probes(["pit"], pit={"earliest_date": "2025-07-01", "max_window_days": 7})
    assert plan_windows(e.ep("pit"), e.probe("pit"), date(2026, 11, 29)) == []


def test_F1b_a_run_fetches_no_window_after_end_date(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2026-11-10", end_date="2026-11-14")
    e.write_probes(["announcements"], announcements={"earliest_date": "2026-11-10"})
    res = e.run()
    assert res.status == "complete" and len(e.mkeys("announcements")) == 5
    assert max(w[1] for w in fetch_days(e)) == day("2026-11-14")


def test_F1a_editing_end_date_after_the_probe_sends_the_endpoint_back_to_the_probe(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    one(e, earliest="2026-11-25")
    write_table(e.table_path, [table_row("announcements", end_date="2026-11-27")])
    res = e.run()
    assert res.status == "refused" and e.driver.n_requests() == 0


def test_F1c_a_row_without_api_path_is_never_requested_by_probe_run_or_status(tmp_path):
    from investos.backfill.probe import load_probe_file
    from investos.backfill.status import build_status
    rows = [table_row("announcements"), table_row("results_integrated", api_path="", params="", status="to_probe")]
    e = BfEnv(tmp_path, rows=rows)
    pr = e.probe_run()
    assert pr.per_endpoint["results_integrated"]["status"] == "skipped"
    assert "results_integrated" not in load_probe_file(e.cfg)
    res = e.run()
    assert res.per_endpoint["results_integrated"]["status"] == "refused"
    assert not any("results_integrated" in u for u in e.driver.fetched + e.driver.anchors)
    st = build_status(e.cfg, e.eps(), e.now)
    assert st["endpoints"]["results_integrated"]["probe"] == "to_probe" and st["endpoints"]["results_integrated"]["total"] == 0


def era_env(tmp_path, ids, **over):
    e = BfEnv(tmp_path, ids=ids, start_date="2015-01-01", **over)
    for i in ids:
        e.world.eps.setdefault(i, EpData(i))
        e.world.eps[i].earliest = date(2015, 1, 1)
    return e


def test_F1d_the_probe_measures_the_last_date_with_data_of_an_ended_era(tmp_path):
    last = date(2025, 6, 20)
    e = era_env(tmp_path, ["pit"])
    e.world.eps["pit"].latest = last
    r = e.direct_probe("pit")
    assert r.last_date_with_data is not None and last <= r.last_date_with_data <= last + timedelta(days=6)
    assert r.status == "needs_review" and any(r.last_date_with_data.isoformat() in x for x in r.reasons)
    assert e.driver.n_fetch <= 60
    assert json.loads(json.dumps(r.to_json()))["last_date_with_data"] == r.last_date_with_data.isoformat()


def test_F1d_an_endpoint_with_recent_data_has_no_last_date_and_costs_no_extra_request(tmp_path):
    e = era_env(tmp_path, ["announcements"])
    r = e.direct_probe("announcements")
    assert r.last_date_with_data is None and r.status == "confirmed"
    assert r.to_json()["last_date_with_data"] is None


def test_F1e_a_row_with_end_date_is_probed_around_that_date_and_can_be_confirmed(tmp_path):
    end = date(2025, 6, 27)
    e = era_env(tmp_path, ["pit"], end_date=end.isoformat())
    e.world.eps["pit"].latest = end                                    # the era is served up to end_date
    r = e.direct_probe("pit")
    assert r.status == "confirmed" and r.last_date_with_data is None
    assert all(w[0] <= end for w in fetch_days(e, "pit")), [w for w in fetch_days(e, "pit") if w[0] > end]
    assert date(2014, 12, 20) <= r.earliest_date <= date(2015, 1, 7)


def test_F1h_the_probe_finds_the_two_sides_of_an_era_switch(tmp_path):
    e = BfEnv(tmp_path, ids=["pit", "pit_gg"], start_date="2015-01-01")
    e.world.eps["pit"] = EpData("pit")
    e.world.eps["pit"].earliest, e.world.eps["pit"].latest = date(2015, 1, 1), date(2025, 6, 20)
    e.world.eps["pit_gg"] = EpData("pit_gg")
    e.world.eps["pit_gg"].earliest = date(2025, 6, 23)
    write_table(e.table_path, [table_row("pit", start_date="2015-01-01"), table_row("pit_gg", start_date="2025-01-01")])
    old, new = e.direct_probe("pit"), e.direct_probe("pit_gg")
    assert date(2025, 6, 20) <= old.last_date_with_data <= date(2025, 6, 26)
    assert date(2025, 6, 17) <= new.earliest_date <= date(2025, 6, 23) and new.status == "confirmed"


def test_F1f_status_shows_end_date_last_date_and_the_largest_window(tmp_path):
    from investos.backfill.status import build_status, format_status
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2026-11-24", end_date="2026-11-26")
    e.write_probes(["announcements"], announcements={"earliest_date": "2026-11-24", "last_date_with_data": "2026-11-26"})
    e.run()
    v = build_status(e.cfg, e.eps(), e.now)["endpoints"]["announcements"]
    assert v["end_date"] == "2026-11-26" and v["last_date_with_data"] == "2026-11-26" and v["max_window_rows"] == 5
    assert "end 2026-11-26" in format_status(build_status(e.cfg, e.eps(), e.now))


def test_F1g_the_shipped_table_carries_pit_gg_and_results_integrated():
    eps = load(SHIPPED_TABLE)
    gg = eps["pit_gg"]
    assert gg.api_path == "/api/corporates-pit-gg?index=equities&from_date={from}&to_date={to}"
    assert gg.rows_path == "data" and gg.date_format == "DD-MM-YYYY" and gg.status == "to_probe"
    assert gg.page_url == eps["pit"].page_url and gg.anchor_url == eps["pit"].anchor_url
    assert date(2025, 1, 1) <= gg.start_date <= date(2025, 6, 7)
    ri = eps["results_integrated"]
    assert ri.status == "to_probe"                                       # S1-T8G G9: the api_path is now known
    assert len(eps) == 32 and all(x.status == "to_probe" for x in eps.values())   # + 3 S1-T9 archive rows + 7 S1-T13 file rows + 1 S1-T17 (ind_close_all) + 11 wave 2 (S1-T23, S1-T19)


# ============================================================ D2 / F2: start floor
def test_F2_the_start_date_floor_is_1990(tmp_path):
    assert load(write_table(tmp_path / "t.csv", [table_row("a", start_date="1990-01-01")]))["a"].start_date == date(1990, 1, 1)
    with pytest.raises(table_error()):
        load(write_table(tmp_path / "u.csv", [table_row("a", start_date="1989-12-31")]))


def test_F2_the_shipped_corporate_actions_row_starts_in_1995():
    assert load(SHIPPED_TABLE)["corporate_actions"].start_date == date(1995, 1, 1)


def test_F2_data_from_1996_gives_an_earliest_date_in_1996_and_the_month_before_is_checked(tmp_path):
    e = BfEnv(tmp_path, ids=["corporate_actions"], start_date="1995-01-01")
    e.world.eps["corporate_actions"].earliest = date(1996, 3, 15)
    r = e.direct_probe("corporate_actions")
    assert date(1996, 3, 9) <= r.earliest_date <= date(1996, 3, 15) and r.status == "confirmed"
    assert any(w[0] == r.earliest_date - timedelta(days=37) for w in fetch_days(e, "corporate_actions"))


def test_F2_the_walk_back_stops_at_the_first_empty_year(tmp_path):
    e = BfEnv(tmp_path, ids=["corporate_actions"], start_date="1999-01-01")
    e.world.eps["corporate_actions"].earliest = date(1996, 3, 15)
    r = e.direct_probe("corporate_actions")
    assert date(1996, 3, 9) <= r.earliest_date <= date(1996, 3, 15)
    assert min(w[0] for w in fetch_days(e, "corporate_actions")).year == 1996


# ============================================================ D3 / F3: one anchor refresh
@pytest.fixture
def e10(tmp_path):
    return one(BfEnv(tmp_path, ids=["announcements"]))            # 10 one-day windows, 2026-11-19 .. 2026-11-28


@pytest.mark.parametrize("code", [401, 403])
def test_F3_a_single_401_or_403_re_anchors_and_retries_the_same_url(e10, code):
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(code, u) if n == 5 else None
    res = e.run()
    assert res.status == "complete" and res.exit_code == 0
    assert e.events("announcements", "blocked") == [] and len(e.mkeys("announcements")) == 10
    assert e.driver.fetched[4] == e.driver.fetched[5]
    assert e.driver.anchor_pages() == ["/page/announcements"] * 2 and len(e.driver.launches) == 1
    assert not any("blocked" in (c[0] + c[1]).lower() for c in e.notifier.calls)
    e.assert_counter()                                                     # the refresh and the retry are in the budget
    s = e.driver.starts()
    assert all(b - a >= 2.5 - 1e-9 for a, b in zip(s, s[1:]))


@pytest.mark.planted
@pytest.mark.parametrize("code", [401, 403])
def test_F3_a_second_401_or_403_right_after_the_refresh_is_a_block(e10, code):
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(code, u) if n in (5, 6) else None
    res = e.run()
    assert res.status == "blocked" and res.exit_code == 3
    bl = e.events("announcements", "blocked")
    assert len(bl) == 1 and bl[0]["start"] == "2026-11-23"
    assert e.driver.n_fetch == 6 and len(e.driver.anchors) == 2
    assert len(e.notifier.calls) == 1
    for h in ("www.nseindia.com", "www.nseindia.in"):
        assert [l for l in e.host_events(h) if l["event"] == "blocked"], h
    e.assert_counter()


@pytest.mark.planted
def test_F3_a_refresh_whose_anchor_is_refused_is_a_block_and_the_url_is_not_retried(e10):
    from investos.acquire.browser import AnchorResult
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(403, u) if n == 5 else None
    e.driver.anchor_hook = lambda n, u: AnchorResult(403, IN + "/page/announcements") if n == 2 else None
    res = e.run()
    assert res.status == "blocked" and res.exit_code == 3
    assert e.driver.n_fetch == 5 and len(e.driver.anchors) == 2 and len(e.notifier.calls) == 1


@pytest.mark.planted
def test_F3_a_403_on_the_first_data_response_after_an_anchor_is_a_block_at_once(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(403, u) if n == 1 else None
    res = e.run()
    assert res.status == "blocked" and e.driver.n_fetch == 1 and len(e.driver.anchors) == 1


def test_F3_a_success_renews_the_allowance_so_a_later_403_refreshes_again(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(403, u) if n in (3, 8) else None
    res = e.run()
    assert res.status == "complete" and e.events("announcements", "blocked") == []
    assert len(e.driver.anchors) == 3 and len(e.mkeys("announcements")) == 10


@pytest.mark.planted
@pytest.mark.parametrize("code", [429, 451])
def test_F3_429_and_451_are_blocks_at_once_with_no_refresh(e10, code):
    e = e10
    e.driver.fetch_hook = lambda n, u: status_result(code, u) if n == 5 else None
    res = e.run()
    assert res.status == "blocked" and e.driver.n_fetch == 5 and len(e.driver.anchors) == 1


def test_F3_the_probe_stage_still_treats_one_403_as_a_block(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2005-01-01")
    e.driver.fetch_hook = lambda n, u: status_result(403, u) if n == 3 else None
    res = e.probe_run()
    assert res.status == "blocked" and len(e.driver.anchors) == 1


# ============================================================ D4 / F4: truncation guard without a probed cap
def nocap(tmp_path, density, *, mwd=1, earliest="2026-11-27"):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.write_probes(["announcements"], announcements={"earliest_date": earliest, "max_window_days": mwd,
                                                     "row_cap": None, "max_safe_rows": 100000})
    e.world.eps["announcements"].density = density
    return e


@pytest.mark.planted
@pytest.mark.parametrize("n", [100, 250, 1000, 5000])
def test_F4_a_one_day_window_of_exactly_a_round_number_is_unsplittable_not_stored(tmp_path, n):
    e = nocap(tmp_path, lambda d: n)
    res = e.run()
    assert len(e.events("announcements", "unsplittable")) == 2 and e.mkeys("announcements") == []
    assert e.events("announcements", "split") == [] and len(window_urls(e, "announcements")) == 2
    assert res.per_endpoint["announcements"]["status"] == "incomplete"


@pytest.mark.parametrize("n", [50, 70, 99, 101, 1001])
def test_F4_other_counts_are_stored(tmp_path, n):
    e = nocap(tmp_path, lambda d: n)
    e.run()
    assert len(e.mkeys("announcements")) == 2 and e.events("announcements", "unsplittable") == []


@pytest.mark.planted
def test_F4_a_multi_day_window_of_1000_rows_is_split_and_the_halves_are_stored(tmp_path):
    e = nocap(tmp_path, lambda d: 560 if d.day % 2 == 0 else 440, mwd=2)       # 27th: 440, 28th: 560
    e.run()
    assert len(e.events("announcements", "split")) == 1
    assert e.mkeys("announcements") == ["announcements/2026-11-27_2026-11-27/a", "announcements/2026-11-28_2026-11-28/b"]
    from investos.backfill.status import build_status
    assert build_status(e.cfg, e.eps(), e.now)["endpoints"]["announcements"]["max_window_rows"] == 560


# ============================================================ D5 / F5: CLI flags
@pytest.fixture
def cli(tmp_path, monkeypatch):
    e = BfEnv(tmp_path, ids=["announcements", "pit"])
    import investos.backfill.cli as bc
    monkeypatch.setattr(bc, "_load_config", lambda: e.cfg)
    monkeypatch.setattr(bc, "_now", lambda: e.now)
    monkeypatch.setattr(bc, "_make_browser", lambda cfg: e.tr())
    monkeypatch.setattr(bc, "_overrides", dict(sleeper=e.sleeper, monotonic=e.mono, wall_clock=e.wall,
                                              manifest=e.store, notifier=e.notifier, clock=e.clock))
    return e


def test_F5_probe_endpoint_probes_only_the_named_endpoint(cli):
    from investos.backfill.probe import load_probe_file
    code, out, err = cli.cli("backfill", "probe", "--endpoint", "pit")
    assert code == 0, err
    assert set(cli.driver.anchor_pages()) == {"/page/pit"} and set(load_probe_file(cli.cfg)) == {"pit"}


def test_F5_run_endpoint_runs_only_the_named_endpoints_and_the_flag_repeats(cli):
    cli.write_probes(["announcements", "pit"], **{"*": {"earliest_date": "2026-11-26"}})
    assert cli.cli("backfill", "run", "--endpoint", "pit")[0] == 0
    assert set(cli.driver.anchor_pages()) == {"/page/pit"} and cli.mkeys("announcements") == []
    cli.advance(60)
    assert cli.cli("backfill", "run", "--endpoint", "pit", "--endpoint", "announcements")[0] == 0
    assert len(cli.mkeys("announcements")) == 3 and len(cli.mkeys("pit")) == 3


def test_F5_an_unknown_endpoint_is_a_usage_error_listing_the_known_ids(cli):
    for sub in ("probe", "plan", "run", "status"):
        code, out, err = cli.cli("backfill", sub, "--endpoint", "nope")
        assert code == 2 and "announcements" in err, sub
    assert cli.driver.n_requests() == 0
    assert cli.cli("backfill", "run", "--endpoint")[0] == 2


def test_F5_status_and_plan_accept_endpoint(cli):
    cli.write_probes(["announcements", "pit"], **{"*": {"earliest_date": "2026-11-26"}})
    code, out, _ = cli.cli("backfill", "status", "--endpoint", "pit", "--json")
    assert code == 0 and set(json.loads(out)["endpoints"]) == {"pit"}
    code, out, _ = cli.cli("backfill", "plan", "--endpoint", "pit")
    assert code == 0 and "pit" in out and "announcements" not in out


def test_F5_run_dry_run_builds_no_browser_and_writes_nothing(cli, monkeypatch):
    import investos.backfill.cli as bc
    cli.write_probes(["announcements"], announcements={"earliest_date": "2026-11-19"})
    monkeypatch.setattr(bc, "_make_browser", lambda cfg: pytest.fail("a dry run must not build a browser"))
    code, out, err = cli.cli("backfill", "run", "--dry-run")
    assert code == 0, err
    assert "announcements" in out and "10" in out
    assert cli.driver.n_requests() == 0 and not cli.driver.launches
    assert not cli.ledger_path("announcements").exists() and cli.counter("2026-11-29") == 0
    assert not (cli.ledger_dir / "backfill" / "plan").exists() and cli.mkeys("announcements") == []


def test_F5_probe_dry_run_makes_no_request_and_writes_no_probe_file(cli, monkeypatch):
    import investos.backfill.cli as bc
    monkeypatch.setattr(bc, "_make_browser", lambda cfg: pytest.fail("a dry run must not build a browser"))
    code, out, err = cli.cli("backfill", "probe", "--dry-run", "--endpoint", "pit")
    assert code == 0, err
    assert "pit" in out and "announcements" not in out
    assert cli.driver.n_requests() == 0 and not (cli.ledger_dir / "backfill" / "probe.json").exists()


# ============================================================ D6 / F6: the ramp rises only after a clean night
def many(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"])
    e.table_path.write_text(e.table_path.read_text().replace("2026-11-01", "2026-07-01"))
    e.write_probes(["announcements"], announcements={"earliest_date": "2026-08-01"})
    e.set_bf(ramp=(40, 80), batch_windows=3)
    return e


@pytest.mark.planted
def test_F6_a_non_json_streak_night_does_not_lift_the_next_night(tmp_path):
    e = many(tmp_path)
    e.driver.fetch_hook = lambda n, u: html_result(u) if n <= 3 else None
    r1 = e.run()
    assert r1.per_endpoint["announcements"]["status"] == "stopped"
    e.driver.fetch_hook = None
    e.next_night()
    r2 = e.run(browser=e.fresh())
    assert r2.requests == 40


@pytest.mark.planted
def test_F6_an_error_stop_night_does_not_lift_the_next_night(tmp_path):
    e = many(tmp_path)
    e.world.fixed_final_origin = THIRD
    r1 = e.run()
    assert r1.status == "error" and r1.requests >= 1
    e.world.fixed_final_origin = None
    e.next_night()
    r2 = e.run(browser=e.fresh())
    assert r2.requests == 40


def test_F6_a_clean_budget_night_still_lifts_the_next_night(tmp_path):
    e = many(tmp_path)
    assert e.run().status == "budget"
    e.next_night()
    assert e.run(browser=e.fresh()).requests == 80


# ============================================================ D8 / F7: no hang
@pytest.mark.planted
def test_F7_an_iteration_with_no_request_and_no_ledger_change_ends_the_endpoint_with_an_error(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from investos.acquire.base import Outcome
    from investos.backfill.collector import BackfillCollector
    e = BfEnv(tmp_path, ids=["announcements", "pit"])
    e.write_probes(["announcements", "pit"], **{"*": {"earliest_date": "2026-11-26"}})
    real = BackfillCollector.run

    def fake_run(self, rr):
        if self._ep.endpoint_id == "announcements":              # the base skipped every window: nothing happened
            return SimpleNamespace(outcomes={"elsewhere/x": Outcome.SKIPPED}, sidecar_path="/nonexistent")
        return real(self, rr)

    monkeypatch.setattr(BackfillCollector, "run", fake_run)
    res = e.run()
    v = res.per_endpoint["announcements"]
    assert v["status"] == "error" and "no progress" in v["reason"].lower()
    assert res.per_endpoint["pit"]["status"] == "complete" and len(e.mkeys("pit")) == 3


def test_F7_the_hang_guard_is_armed_and_raises_a_base_exception():
    import signal
    assert signal.getitimer(signal.ITIMER_REAL)[0] > 0
    with pytest.raises(BaseException) as ei:
        signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)
    assert not isinstance(ei.value, Exception)


# ============================================================ D11 / F8: window against market hours
def load_with(tmp_path, block):
    from investos.core.config import load_config
    e = BfEnv(tmp_path)
    text = e.toml_path.read_text()
    p = tmp_path / "config" / "alt.toml"
    p.write_text(text[:text.index("[backfill]")] + block)
    return load_config(p, repo_root=tmp_path, env={})


@pytest.mark.planted
@pytest.mark.parametrize("ws,we", [("07:00", "09:00"), ("15:00", "17:00"), ("08:30", "09:00"), ("10:00", "12:00"),
                                   ("06:30", "16:30")])
def test_F8_a_window_overlapping_08_30_to_16_30_is_refused_at_config_load(tmp_path, ws, we):
    from investos.core.config import ConfigError
    with pytest.raises(ConfigError, match="(?i)market"):
        load_with(tmp_path, f'[backfill]\nwindow_start = "{ws}"\nwindow_end = "{we}"\n')


@pytest.mark.parametrize("ws,we", [("00:30", "08:30"), ("16:30", "23:00"), ("01:00", "05:15"), ("00:30", "06:30")])
def test_F8_windows_outside_market_hours_load(tmp_path, ws, we):
    b = load_with(tmp_path, f'[backfill]\nwindow_start = "{ws}"\nwindow_end = "{we}"\n').backfill
    assert (b.window_start, b.window_end) == (ws, we)


# ============================================================ D9 / F9: test gaps
def test_F9a_interrupted_and_resumed_runs_leave_one_done_line_per_window(e10):
    e = e10

    def hook(n, url):
        if n in (4, 7):
            raise KeyboardInterrupt
    e.driver.fetch_hook = hook
    assert e.run().status == "stopped"
    e.advance(60)
    assert e.run(browser=e.fresh()).status == "stopped"
    e.driver.fetch_hook = None
    e.advance(60)
    assert e.run(browser=e.fresh()).status == "complete"
    done = [l["logical_key"] for l in e.lines("announcements") if l["event"] in ("fetched", "empty")]
    assert len(done) == 10 and set(Counter(done).values()) == {1} and sorted(done) == e.mkeys("announcements")


def test_F9b_a_window_with_no_manifest_row_never_gets_a_done_line(e10, monkeypatch):
    e = e10
    orig = e.store.get_by_key
    monkeypatch.setattr(e.store, "get_by_key", lambda src, key: None if src == "backfill_announcements" else orig(src, key))
    e.run()
    assert e.events("announcements", "fetched") == [] and e.events("announcements", "empty") == []


def test_F9c_the_probe_stops_an_endpoint_at_the_request_limit_which_is_60(tmp_path, monkeypatch):
    import investos.backfill.runner as runner
    from investos.backfill.probe import MAX_REQUESTS_PER_ENDPOINT
    assert MAX_REQUESTS_PER_ENDPOINT == 60 and runner.MAX_REQUESTS_PER_ENDPOINT == 60
    monkeypatch.setattr(runner, "MAX_REQUESTS_PER_ENDPOINT", 12)       # the run_probe -> probe_endpoint wiring
    e = BfEnv(tmp_path, ids=["announcements"], start_date="2005-01-01")
    res = e.probe_run()
    v = res.per_endpoint["announcements"]
    assert v["status"] == "needs_review" and "request limit 12 reached" in v["reason"]
    assert e.driver.n_fetch == 12


@pytest.mark.planted
def test_F9d_an_audit_that_finds_fewer_rows_marks_the_probe_needs_review_and_the_next_run_refuses_it(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements"], bf={"audit_every": 3, "batch_windows": 1})
    e.write_probes(["announcements"], announcements={"earliest_date": "2026-11-19", "max_window_days": 2,
                                                     "max_safe_rows": 100000})
    # S1-T8F F11: a half row that is not in the whole (was: halves with fewer rows)
    e.world.eps["announcements"].row_hook = lambda rows, s, t: rows + [dict(rows[0], symbol="X1")] if s == t else rows
    e.run()
    assert e.probe("announcements").status == "needs_review"
    n = e.driver.n_requests()
    e.advance(60)
    res = e.run(browser=e.fresh())
    assert res.status == "refused" and e.driver.n_requests() == n


def test_F9e_ledger_append_waits_while_another_holder_has_the_lock_file(tmp_path):
    from investos.backfill.ledger import WindowKey
    e = BfEnv(tmp_path)
    led = e.wl("announcements")
    k = WindowKey("announcements", day("2026-11-20"), day("2026-11-20"))
    led.append("failed", k, reason="first")
    lock = e.ledger_path("announcements")
    fd = os.open(lock.with_name(lock.name + ".lock"), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    done = threading.Event()
    t = threading.Thread(target=lambda: (led.append("failed", k, reason="second"), done.set()))
    t.start()
    try:
        assert not done.wait(0.5), "append wrote while another holder had the lock"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert done.wait(5)
    t.join()
    assert [l["reason"] for l in e.lines("announcements")] == ["first", "second"]

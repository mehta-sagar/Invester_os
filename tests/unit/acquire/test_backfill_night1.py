"""S1-T8F: night-1 findings (spec collect_backfill, section "Night-1 findings and fixes F10-F11").
F10: a transport error refreshes the page session once and retries once; three refreshed failures in a row stop the
endpoint for the night (`session_stale`). F11: the audit compares row sets; a whole that holds every half row is accepted."""
from __future__ import annotations

import pytest

from _backfill_helpers import BfEnv, one
from _collector_helpers import logs  # noqa: F401


def terr(msg="network error"):
    from investos.acquire.base import TransportError
    return TransportError(msg)


def api(u: str, eid: str) -> bool:
    return f"/api/{eid}" in u


@pytest.fixture
def e10(tmp_path):
    return one(BfEnv(tmp_path, ids=["announcements"]))            # 10 one-day windows, 2026-11-19 .. 2026-11-28


# ============================================================ F10: session refresh on transport errors
def test_F10_one_transport_error_refreshes_the_anchor_once_and_the_retry_succeeds(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: terr() if n == 5 else None
    res = e.run()
    assert res.status == "complete" and len(e.mkeys("announcements")) == 10
    assert e.driver.n_fetch == 11 and e.driver.fetched[4] == e.driver.fetched[5]
    assert e.driver.anchor_pages() == ["/page/announcements"] * 2 and len(e.driver.launches) == 1
    assert e.events("announcements", "failed") == [] and e.events("announcements", "blocked") == []
    e.assert_counter()                                                     # the refresh is in the night budget


@pytest.mark.planted
def test_F10_a_window_that_fails_after_its_refresh_costs_one_anchor_and_one_retry_not_four_attempts(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: terr() if n in (3, 4) else None
    res = e.run()
    assert res.status != "blocked" and res.exit_code == 0
    assert e.driver.n_fetch == 2 + 2 + 7 and len(e.driver.anchors) == 2    # no 4x base retries
    failed = e.events("announcements", "failed")
    assert len(failed) == 1 and failed[0]["start"] == "2026-11-21"
    assert len(e.mkeys("announcements")) == 9
    assert e.events("announcements", "blocked") == [] and not any(e.block_hosts().values())
    assert not any("blocked" in (c[0] + c[1]).lower() for c in e.notifier.calls)
    assert len(e.driver.launches) == 1                                     # never another identity
    e.assert_counter()


@pytest.mark.planted
def test_F10_three_refreshed_failures_in_a_row_stop_the_endpoint_as_session_stale(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: terr()
    res = e.run()
    v = res.per_endpoint["announcements"]
    assert v["status"] == "stopped" and "session_stale" in v["reason"]
    assert e.driver.n_fetch == 6 and len(e.driver.anchors) == 4            # 3 windows x (fetch, refresh, retry)
    assert res.status != "blocked" and res.exit_code == 0 and not any(e.block_hosts().values())
    e.assert_counter()


@pytest.mark.planted
def test_F10_the_streak_needs_to_be_consecutive_a_success_resets_it(e10):
    e = e10
    e.driver.fetch_hook = lambda n, u: terr() if n in (1, 2, 3, 4, 6, 7, 8, 9) else None
    res = e.run()
    v = res.per_endpoint["announcements"]
    assert v["status"] != "stopped" and "session_stale" not in v["reason"]
    assert e.driver.n_fetch == 14 and len(e.events("announcements", "failed")) == 4


@pytest.mark.planted
def test_F10_a_stale_endpoint_does_not_stop_the_other_endpoints(tmp_path):
    e = BfEnv(tmp_path, ids=["announcements", "pit"])
    e.write_probes(["announcements", "pit"], **{"*": {"earliest_date": "2026-11-26"}})
    e.driver.fetch_hook = lambda n, u: terr() if api(u, "announcements") else None
    res = e.run()
    assert res.per_endpoint["announcements"]["status"] == "stopped"
    assert "session_stale" in res.per_endpoint["announcements"]["reason"]
    assert res.per_endpoint["pit"]["status"] == "complete" and len(e.mkeys("pit")) == 3
    assert res.status != "blocked" and res.exit_code == 0
    e.assert_counter()


# ============================================================ F11: audit superset rule
def audit_env(tmp_path, eid="announcements", density=None, hook=None):
    e = BfEnv(tmp_path, ids=[eid], bf={"audit_every": 3, "batch_windows": 1})
    e.write_probes([eid], **{eid: {"earliest_date": "2026-11-19", "max_window_days": 2, "max_safe_rows": 100000}})
    if density is not None:
        e.world.eps[eid].density = density
    e.world.eps[eid].row_hook = hook
    return e                                                              # windows of 2 days: 5; the 3rd (23-24 Nov) is audited


def with_seq(rows):
    return [dict(r, seq_id=f"{r['an_dt']}|{r['symbol']}") for r in rows]


def parent_density(d):
    return 2 if d.isoformat() == "2026-11-23" else 1 if d.isoformat() == "2026-11-24" else 5


def drop_last_of_day_one(rows, s, t):                                      # halves hold 2 rows, the whole 3
    rows = with_seq(rows)
    return rows[:-1] if s == t and s.isoformat() == "2026-11-23" else rows


def test_F11_the_night_1_case_whole_3_rows_over_halves_2_rows_is_accepted_with_a_warning(tmp_path, logs):
    e = audit_env(tmp_path, density=parent_density, hook=drop_last_of_day_one)
    res = e.run()
    assert res.per_endpoint["announcements"]["status"] == "complete"
    assert e.probe("announcements").status != "needs_review"
    assert e.events("announcements", "superseded") == [] and e.events("announcements", "audit_shrink") == []
    assert len(e.mkeys("announcements")) == 5 + 2                          # the whole and the halves are stored
    assert [c for c in e.notifier.calls if "review" in (c[0] + c[1]).lower()] == []
    w = [r for r in logs() if r["event"] == "audit_ok_superset"]
    assert len(w) == 1 and w[0]["level"] == "WARNING" and w[0]["fields"]["extra"] == 1


@pytest.mark.planted
def test_F11_a_half_row_missing_from_the_whole_marks_the_endpoint_needs_review(tmp_path):
    def hook(rows, s, t):
        rows = with_seq(rows)
        return rows + [dict(rows[0], symbol="X1", seq_id="new-1")] if s == t else rows
    e = audit_env(tmp_path, hook=hook)
    res = e.run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"
    assert e.probe("announcements").status == "needs_review"
    assert not [w for w in e.world.eps["announcements"].windows if w[0] > e.world.eps["announcements"].windows[0][0]
                and w[0].isoformat() > "2026-11-24"]
    assert len([c for c in e.notifier.calls if "review" in (c[0] + c[1]).lower()]) == 1


@pytest.mark.planted
def test_F11_a_half_row_missing_from_the_whole_wins_even_when_the_counts_say_superset(tmp_path):
    def hook(rows, s, t):                                                  # whole 3 rows, halves 2 rows, one of them new
        rows = with_seq(rows)
        if s == t and s.isoformat() == "2026-11-23":
            return [dict(rows[0], seq_id="new-1")] + rows[2:]
        return rows
    e = audit_env(tmp_path, density=parent_density, hook=hook)
    res = e.run()
    assert res.per_endpoint["announcements"]["status"] == "needs_review"


@pytest.mark.planted
def test_F11_announcements_are_keyed_by_seq_id_so_other_fields_may_differ(tmp_path):
    def hook(rows, s, t):
        rows = with_seq(rows)
        return [dict(r, desc="changed") for r in rows] if s == t else rows
    e = audit_env(tmp_path, hook=hook)
    assert e.run().per_endpoint["announcements"]["status"] == "complete"


@pytest.mark.planted
def test_F11_announcements_with_a_different_seq_id_are_different_rows_even_if_the_rest_is_equal(tmp_path):
    def hook(rows, s, t):
        rows = with_seq(rows)
        return [dict(r, seq_id=r["seq_id"] + "-h") for r in rows] if s == t else rows
    e = audit_env(tmp_path, hook=hook)
    assert e.run().per_endpoint["announcements"]["status"] == "needs_review"


@pytest.mark.planted
def test_F11_other_endpoints_are_keyed_by_the_full_row_json(tmp_path):
    def same(rows, s, t):
        return rows
    ok = audit_env(tmp_path / "a", eid="bulk_deals", density=parent_density, hook=same)
    assert ok.run().per_endpoint["bulk_deals"]["status"] == "complete"

    def changed(rows, s, t):                                               # same count, one field differs in the halves
        return [dict(r, desc="changed") for r in rows] if s == t else rows
    bad = audit_env(tmp_path / "b", eid="bulk_deals", hook=changed)
    assert bad.run().per_endpoint["bulk_deals"]["status"] == "needs_review"


def test_F11_a_superset_of_json_rows_is_accepted_for_other_endpoints(tmp_path):
    def hook(rows, s, t):
        return rows[:-1] if s == t and s.isoformat() == "2026-11-23" else rows
    e = audit_env(tmp_path, eid="bulk_deals", density=parent_density, hook=hook)
    res = e.run()
    assert res.per_endpoint["bulk_deals"]["status"] == "complete"
    assert e.events("bulk_deals", "superseded") == []

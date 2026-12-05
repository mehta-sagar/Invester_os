"""S1-T10 review fixes: D1 one spacing floor for both BSE hosts, D2 the 404 reason text, D3 rows without a total."""
from __future__ import annotations

import json
from dataclasses import replace

from _backfill_helpers import day
from _browser_helpers import fetch_ok
from test_backfill_groups_bse import API, WWW, Site, bse_env, run_bse, ledger_events, tr_bse

BSE_API_URL = API + "/BseIndiaAPI/api/x"
BSE_WWW_URL = WWW + "/download/x.csv"


class Clock:
    def __init__(self):
        self.t = 1_000_000.0
        self.sleeps: list[float] = []

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def adv(self, s):
        self.t += s


def limiter(tmp_path, clk):
    from investos.acquire.access import HostLimiter
    return HostLimiter(tmp_path, wall_clock=lambda: clk.t, monotonic=lambda: clk.t, sleeper=clk.sleep)


def test_D1_alternating_bse_hosts_are_spaced_2_5_s_through_the_real_limiter(tmp_path):
    clk = Clock()
    lim = limiter(tmp_path, clk)
    times = []
    for host in ["api.bseindia.com", "www.bseindia.com", "api.bseindia.com", "www.bseindia.com"]:
        lim.acquire(host, 2.5)
        times.append(clk.t)
        clk.adv(0.2)
    assert all(b - a >= 2.5 - 1e-9 for a, b in zip(times, times[1:])), [round(b - a, 2) for a, b in zip(times, times[1:])]


def test_D1_the_shared_interval_is_the_larger_of_the_two_hosts_and_never_below_the_floor(tmp_path):
    from investos.core.config import RateLimits
    from investos.acquire.access import limiter_interval
    rl = RateLimits(1.0, {"api.bseindia.com": 6.0, "www.bseindia.com": 1.0})
    f = rl.interval_for
    assert limiter_interval("www.bseindia.com", f("www.bseindia.com"), f) == 6.0
    assert limiter_interval("api.bseindia.com", f("api.bseindia.com"), f) == 6.0
    rl2 = RateLimits(1.0, {})
    assert limiter_interval("www.bseindia.com", 1.0, rl2.interval_for) == 2.5


def test_D1_other_hosts_keep_their_own_key_stamp_file_and_interval(tmp_path):
    from investos.acquire.access import limiter_interval
    clk = Clock()
    lim = limiter(tmp_path, clk)
    for h in ["www.nseindia.com", "nsearchives.nseindia.com", "www.rbi.org.in", "www.sebi.gov.in"]:
        lim.acquire(h, 2.5)
        clk.adv(0.2)
    assert clk.sleeps == []                                    # different hosts: no wait between them, as before
    stamps = sorted(p.name for p in (tmp_path / "ratelimit").glob("*.last"))
    assert stamps == ["nsearchives.nseindia.com.last", "www.nseindia.com.last", "www.rbi.org.in.last", "www.sebi.gov.in.last"]
    lim.acquire("www.nseindia.com", 2.5)
    assert clk.sleeps and abs(clk.sleeps[-1] - 1.7) < 1e-6   # same host: its own 2.5 s interval (0.8 s elapsed)
    for h in ["www.nseindia.com", "www.rbi.org.in", "nsearchives.nseindia.com"]:
        assert limiter_interval(h, 3.7, lambda x: 99.0) == 3.7


def test_D1_alternating_bse_hosts_through_the_backfill_transport_are_2_5_s_apart(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    tr = tr_bse(e)
    seen = []
    for url in [BSE_API_URL, BSE_WWW_URL, BSE_API_URL, BSE_WWW_URL]:
        tr.pace(url)
        seen.append(e.mono.t)
    assert all(b - a >= 2.5 - 1e-9 for a, b in zip(seen, seen[1:])), [round(b - a, 2) for a, b in zip(seen, seen[1:])]
    from investos.acquire.browser import AnchorResult
    e.driver.anchor_hook = lambda n, url: AnchorResult(200, url)
    e.driver.fetch_hook = lambda n, url: fetch_ok(b"{}", url=url)
    for url in [BSE_API_URL, BSE_WWW_URL, BSE_API_URL, BSE_WWW_URL]:
        tr.pace(url)
        tr.fetch(url)
    s = e.driver.starts()
    assert len(s) >= 4 and all(b - a >= 2.5 - 1e-9 for a, b in zip(s, s[1:])), [round(b - a, 2) for a, b in zip(s, s[1:])]


def test_D1_a_run_over_both_bse_hosts_never_sends_two_requests_inside_2_5_s(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements", "bse_bhav_new"])
    e.driver.fetch_hook = Site(rowcnt=10)
    assert run_bse(e).status == "complete"
    s = e.driver.starts()
    assert len(s) > 10 and all(b - a >= 2.5 - 1e-9 for a, b in zip(s, s[1:]))


def test_D2_the_nse_archive_404_reason_keeps_its_http_404_prefix(tmp_path, capsys):
    from test_backfill_archives import Site as ASite, arch_env
    e = arch_env(tmp_path, ["bhav_legacy"])
    e.driver.fetch_hook = ASite(holidays=["2026-11-26"])
    assert e.run().status == "complete"
    logs = [json.loads(l) for l in capsys.readouterr().err.splitlines() if l.startswith("{")]
    empty = [l["fields"] for l in logs if l["event"] == "fetched_empty"]
    assert [f["reason"] for f in empty] == ["http 404: no file for this day"]


def test_D3_rows_without_a_table1_total_are_unreadable_not_an_empty_day(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    body = json.dumps({"Table": [{"DissemDT": "2026-11-23T10:00:00", "NEWSID": "a"}]}).encode()
    e.driver.fetch_hook = lambda n, url: fetch_ok(body, url=url, headers={"content-type": "application/json"})
    run_bse(e)
    assert ledger_events(e, "bse_announcements", "empty") == []
    assert ledger_events(e, "bse_announcements", "failed") != []

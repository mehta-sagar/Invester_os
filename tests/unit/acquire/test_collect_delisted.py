"""S1-T16: official delisted-company lists (spec collect_backfill addendum S1-T16). investos imports happen inside
functions. Fake browser, fake clocks; no network."""
from __future__ import annotations

import json
import os
import plistlib
import re
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from _s1_helpers import HOSTNAME, S1Env, bresp

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "delisted.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
PLIST = REPO / "ops" / "launchd" / "com.investos.delisted.plist.example"
BSE_URL = ("https://api.bseindia.com/BseIndiaAPI/api/GetDelisted_ng/w?Scripname=&scrip_cd=&year=&reason_no=&STRING="
           "&segment=&Securitype=&Fromdt=&to=")
NSE_URL = "https://www.nseindia.in/static/list/orders-of-delisting"
ACCESS = {"bse_delisted": {"mode": "real_browser", "daily_cap": 20},
          "nse_delisting_orders": {"mode": "real_browser", "daily_cap": 20}}
HOSTS = {"api.bseindia.com": 2.5, "www.bseindia.com": 2.5, "www.nseindia.in": 2.5}
NIGHT = ("2026-12-05", "02:00:00")                  # Saturday, inside the default window 00:30-06:30


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, access=ACCESS, hosts=HOSTS)
    env.at_ist(*NIGHT)
    return env


def bse_body(n=10500, last="2013-10-01T00:00:00") -> bytes:
    rows = [{"Scrip_cd": str(500000 + i), "scripname": f"Co {i}", "Effective_date": "04 Dec 2026", "Reason": "REDEMPTION",
             "Segment": "Equity", "DT": "2026-12-04T00:00:00", "delisting_notice": None} for i in range(n - 1)]
    rows.append({"Scrip_cd": "500900", "scripname": "Sterlite", "Effective_date": "01 Oct 2013", "Reason": "AMALGAMATION/ MERGER",
                 "Segment": "Equity", "DT": last, "delisting_notice": None})
    return json.dumps({"Table": rows}).encode()


def nse_body(n=137, title="Orders of Delisting Committee - NSE India") -> bytes:
    links = "".join(f'<tr><td>09-Oct-2026</td><td>Co {i}</td><td><a href="https://nsearchives.nseindia.com//web/mediaattachment/2026-10/Order_{i}.pdf">x</a></td></tr>'
                    for i in range(n))
    return f"<html><head><title>{title}</title></head><body><table>{links}</table></body></html>".encode()


def kw(e):
    return dict(manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper, wall_clock=e.wall,
                hostname=lambda: HOSTNAME)


def go(e, **over):
    from investos.acquire.delisted import run_delisted
    a = dict(now=e.now, bse_browser=e.browser, nse_browser=e.browser, mode="full")
    a.update(over)
    return run_delisted(e.cfg, **a, **kw(e))


def script(e, bse=None, nse=None, status=200):
    e.browser.set(bresp(status, bse if bse is not None else bse_body(), url=BSE_URL), url=BSE_URL)
    e.browser.set(bresp(status, nse if nse is not None else nse_body(), url=NSE_URL), url=NSE_URL)


# ------------------------------------------------------------------ keys, urls, bodies
def test_keys_and_urls(e):
    from investos.acquire.base import RunRange
    from investos.acquire.delisted import BseDelistedCollector, NseDelistingOrdersCollector
    rr = RunRange(e.now.date(), e.now.date())
    b = e.make(BseDelistedCollector)
    n = e.make(NseDelistingOrdersCollector)
    assert list(b.keys(rr)) == ["snapshot/2026-12-05"] and b.url("snapshot/2026-12-05") == BSE_URL
    assert list(n.keys(rr)) == ["snapshot/2026-12-05"] and n.url("snapshot/2026-12-05") == NSE_URL
    assert b.source == "bse_delisted" and n.source == "nse_delisting_orders"
    assert b.access_mode.value == "real_browser" and n.access_mode.value == "real_browser"


@pytest.mark.parametrize("body,ok", [
    (bse_body(), True),
    (bse_body(n=500), False),                                   # a list that shrank to a stub
    (json.dumps({"Table": []}).encode(), False),
    (b'{"Table":[{"Scrip_cd":"1"', False),                      # truncated JSON
    (json.dumps({"Other": [1] * 20000}).encode(), False),       # wrong shape
    (b"<html><title>LIVE Stock/Share Market | BSE</title></html>", False),
    (json.dumps({"Table": [{"x": 1}] * 12000}).encode(), False),  # rows without Scrip_cd
])
def test_bse_check_body(e, body, ok):
    from investos.acquire.base import Outcome, Response
    from investos.acquire.delisted import BseDelistedCollector
    c = e.make(BseDelistedCollector)
    v = c.check_body("snapshot/2026-12-05", Response(status=200, headers={}, body=body, url=BSE_URL))
    assert (v.outcome is Outcome.FETCHED) == ok
    if ok:
        assert v.record_count == 10500


@pytest.mark.parametrize("body,ok", [(nse_body(), True), (nse_body(n=10), False), (nse_body(title="Access Denied"), False),
                                     (b"", False)])
def test_nse_check_body(e, body, ok):
    from investos.acquire.base import Outcome, Response
    from investos.acquire.delisted import NseDelistingOrdersCollector
    c = e.make(NseDelistingOrdersCollector)
    v = c.check_body("snapshot/2026-12-05", Response(status=200, headers={}, body=body, url=NSE_URL))
    assert (v.outcome is Outcome.FETCHED) == ok


@pytest.mark.parametrize("status", [403, 429, 500])
def test_non_200_never_stored(e, status):
    script(e, status=status)
    res = go(e, only="bse")
    assert e.raw_files() == []
    assert res.per_source["bse_delisted"].status != "ok" if hasattr(res.per_source["bse_delisted"], "status") else True


# ------------------------------------------------------------------ run, idempotence, refresh
def test_full_stores_byte_exact_and_second_run_is_silent(e):
    script(e)
    body = bse_body()
    res = go(e)
    assert res.status == "ok" and e.browser.urls == [BSE_URL, NSE_URL]
    ent = e.store.get_by_key("bse_delisted", "snapshot/2026-12-05")
    assert ent is not None and ent.access_mode == "real_browser"
    assert e.store.read_bytes("bse_delisted", ent.sha256) == body
    assert e.store.get_by_key("nse_delisting_orders", "snapshot/2026-12-05") is not None
    go(e)
    assert e.browser.urls == [BSE_URL, NSE_URL]                    # same day: zero new requests


def test_refresh_skips_a_fresh_snapshot_and_refetches_a_stale_one(e):
    script(e)
    e.at_ist("2026-11-30", "02:00:00")                             # 5 days before
    go(e)
    n0 = len(e.browser.urls)
    e.at_ist(*NIGHT)
    res = go(e, mode="refresh", now=e.now)
    assert len(e.browser.urls) == n0 and res.per_source["bse_delisted"] == "fresh"
    e.at_ist("2026-12-08", "02:00:00")                             # Tuesday, 8 days after the first
    go(e, mode="refresh", now=e.now)
    assert len(e.browser.urls) == n0 + 2


def test_only_selects_one_source(e):
    script(e)
    go(e, only="nse")
    assert e.browser.urls == [NSE_URL]


def test_dry_run_makes_no_request_and_needs_no_browser(e):
    res = go(e, dry_run=True, bse_browser=None, nse_browser=None)
    assert res.status == "dry_run" and e.raw_files() == []
    assert set(res.per_source) == {"bse_delisted", "nse_delisting_orders"}


# ------------------------------------------------------------------ gates
def test_market_hours_always_refuse_even_outside_window_flag(e):
    e.at_ist("2026-12-04", "10:00:00")                             # Friday
    script(e)
    res = go(e, now=e.now, outside_window=True)
    assert res.status == "market_hours" and e.browser.urls == []


def test_outside_the_window_refuses_unless_flagged(e):
    e.at_ist("2026-12-05", "12:00:00")                             # Saturday noon
    script(e)
    assert go(e, now=e.now).status == "window_closed" and e.browser.urls == []
    assert go(e, now=e.now, outside_window=True).status == "ok" and len(e.browser.urls) == 2


# ------------------------------------------------------------------ CLI, ops, hygiene
def test_cli_usage_errors():
    from investos.acquire import delisted
    from investos import cli
    for bad in (["--bogus"], ["--full", "--refresh"], ["--only", "x"], ["--only"]):
        assert delisted.main(bad) == 2
    assert cli.main(["collect", "delisted", "--bogus"]) == 2


def test_cli_dry_run_exit0(tmp_path, monkeypatch):
    from investos.acquire import delisted
    e = S1Env(tmp_path, contact="me@real.example", access=ACCESS, hosts=HOSTS)
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(e.toml_path))
    assert delisted.main(["--dry-run"]) == 0


def test_plist_example():
    raw = PLIST.read_text()
    for c in re.findall(r"<!--(.*?)-->", raw, re.S):
        assert "--" not in c
    d = plistlib.loads(PLIST.read_bytes())
    assert d["Label"] == "com.investos.delisted"
    # Orchestrator 5 Dec: Saturday 17:20 + --outside-window (18:xx collides with the night jobs' Chrome profiles)
    assert d["ProgramArguments"][-4:] == ["collect", "delisted", "--refresh", "--outside-window"]
    assert d["EnvironmentVariables"]["INVESTOS_ROOT"] and d["EnvironmentVariables"]["INVESTOS_CONFIG"].endswith("investos.toml")
    sci = d["StartCalendarInterval"]
    assert sci["Weekday"] == 6 and (sci["Hour"], sci["Minute"]) == (17, 20)


def test_example_toml_has_access_blocks():
    text = EXAMPLE_TOML.read_text()
    for s in ("bse_delisted", "nse_delisting_orders"):
        assert f"[collect.access.{s}]" in text


def test_module_hygiene():
    src = SRC.read_text()
    for banned in ("stealth", "webdriver", "jitter", "import random", "user_agent", "bs4", "lxml", "pandas"):
        assert banned not in src, banned

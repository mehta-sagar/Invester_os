"""S1-T14F fix round: D1 market hours before each request, D2 dry run and missing config, D3 live clock, T1 _execute wiring,
T2 future timestamp. Fake browser, fake clocks; no network."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from _s1_helpers import S1Env, FakeBrowser  # noqa: E402
from test_collect_recorders import (ACCESS, DAY, EXPIRIES, HOSTS, NSE, chain_body, kw, one, outcome,  # noqa: E402
                                    script_day)

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def e(tmp_path):
    return S1Env(tmp_path, access=ACCESS, hosts=HOSTS)


class TickBrowser(FakeBrowser):
    """Every fetch moves the shared test clock on by `step` and records the IST time at which it went out."""
    def __init__(self, env, step):
        super().__init__(env.mono)
        self.env, self.step, self.times = env, step, []

    def fetch(self, url):
        self.times.append(self.env.now.astimezone(IST))
        try:
            return super().fetch(url)
        finally:
            self.env.now += self.step


# ---------------------------------------------------------------- D1
def test_D1_market_hours_reached_mid_run_stops_cleanly(e):
    from investos.acquire.recorders import run_option_chain
    e.at_ist(DAY, "07:50:00")
    e.browser = TickBrowser(e, timedelta(minutes=3))
    script_day(e)
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res.status == "market_hours"
    assert e.browser.times and all(t.hour * 60 + t.minute < 8 * 60 + 30 for t in e.browser.times)
    assert not any("Equity" in u or "symbol=AAA" in u for u in e.browser.urls)
    n = len(e.browser.urls)
    assert 5 < n < 17                                              # got into stage 2, never finished it
    assert res.requests == n


def test_D1_run_that_stays_before_0830_completes(e):
    from investos.acquire.recorders import run_option_chain
    e.at_ist(DAY, "06:00:00")
    e.browser = TickBrowser(e, timedelta(seconds=1))
    script_day(e)
    assert run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e)).status == "complete"


# ---------------------------------------------------------------- D3
def test_D3_live_clock_for_daily_cap_date(e, monkeypatch):
    from investos.acquire import recorders
    e.at_ist(DAY, "23:55:00")
    e.browser = TickBrowser(e, timedelta(minutes=10))
    script_day(e)
    monkeypatch.setattr(recorders, "_now", lambda: e.now, raising=False)
    k = kw(e)
    del k["clock"]                                                  # no injected clock: the module's live clock must be used
    recorders.run_option_chain(e.cfg, now=e.now, browser=e.browser, **k)
    first = e.count_file("nse_oc_meta", DAY)
    nxt = e.count_file("nse_oc_meta", "2026-12-05")
    assert first.exists() and nxt.exists()
    assert int(first.read_text().split()[0]) == 1 and int(nxt.read_text().split()[0]) >= 3


# ---------------------------------------------------------------- D2
def cli_env(tmp_path, monkeypatch, access):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path, contact="me@real.example", access=access, hosts=HOSTS)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))


def weekday_evening(monkeypatch):
    from investos.acquire import recorders
    t = datetime(2026, 12, 4, 18, 35, tzinfo=IST).astimezone(timezone.utc)
    monkeypatch.setattr(recorders, "_now", lambda: t, raising=False)


def test_D2_option_chain_dry_run_prints_plan_exit_0(tmp_path, monkeypatch, capsys):
    from investos.acquire import recorders
    cli_env(tmp_path, monkeypatch, ACCESS)
    weekday_evening(monkeypatch)
    assert recorders.main(["--only", "option_chain", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "option_chain" in out and "master-quote" in out


def test_D2_option_chain_dry_run_needs_no_access_blocks(tmp_path, monkeypatch, capsys):
    from investos.acquire import recorders
    cli_env(tmp_path, monkeypatch, None)
    weekday_evening(monkeypatch)
    assert recorders.main(["--only", "option_chain", "--dry-run"]) == 0


@pytest.mark.parametrize("access", [None, {"nse_oc_meta": {"mode": "real_browser", "daily_cap": 600}}])
def test_D2_missing_access_block_is_exit_1_with_message(tmp_path, monkeypatch, capsys, access):
    from investos.acquire import recorders
    cli_env(tmp_path, monkeypatch, access)
    weekday_evening(monkeypatch)
    assert recorders.main(["--only", "option_chain"]) == 1
    err = capsys.readouterr().err
    assert "nse_optionchain" in err and "collect.access" in err and "Traceback" not in err


# ---------------------------------------------------------------- T1
def test_T1_execute_wiring(tmp_path, monkeypatch):
    from investos.acquire import browser as browser_mod, recorders
    from investos.core.config import BackfillConfig
    e = S1Env(tmp_path, access=ACCESS, hosts=HOSTS)
    weekday_evening(monkeypatch)
    seen = {}

    class FakeRBT:
        def __init__(self, cfg, **kwargs):
            seen["kwargs"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def set_anchor(self, url):
            seen["anchor"] = url

    monkeypatch.setattr(browser_mod, "RealBrowserTransport", FakeRBT)
    monkeypatch.setattr(recorders, "run_option_chain",
                        lambda cfg, **k: recorders.OptionChainResult("complete", {}, 0))
    assert recorders._execute(e.cfg, "option_chain", False, True) == 0
    kwargs = seen["kwargs"]
    assert kwargs["profile_name"] == "chrome-profile-recorders"
    assert kwargs["profile_name"] != BackfillConfig().profile_name
    assert seen["anchor"] == "https://www.nseindia.in/option-chain"
    hosts = frozenset(kwargs["allowed_hosts"])
    assert "www.nseindia.in" in hosts and hosts <= {"www.nseindia.in", "www.nseindia.com"}
    assert kwargs["headless"] is True


# ---------------------------------------------------------------- T2
@pytest.mark.parametrize("ts", ["05-Dec-2026 09:00:00", "04-Jan-2027 15:40:00"])
def test_T2_future_chain_timestamp_is_refused_not_stored(e, ts):
    e.at_ist(DAY, "18:35:00")
    key = f"NIFTY/2026-12-08/{DAY}"
    r = one(e, "OptionChainCollector", key, chain_body(ts=ts), targets=[("NIFTY", "Indices", "2026-12-08")])
    assert outcome(r, key) == "unreadable" and e.raw_files() == []

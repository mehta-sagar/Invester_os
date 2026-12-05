"""S1-T14: day-one recorders (spec collect_recorders). investos imports happen inside functions. Fake browser,
fake transport, fake clocks; no network."""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from _s1_helpers import HOSTNAME, S1Env, bresp
from _collector_helpers import resp

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "recorders.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
LAUNCHD = REPO / "ops" / "launchd"
INSTALLER = REPO / "ops" / "install_recorders.command"
DAY = "2026-12-04"                                    # Friday
NSE = "https://www.nseindia.in/api"
IX = "https://www.nseix.com/api"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
ACCESS = {"nse_oc_meta": {"mode": "real_browser", "daily_cap": 600},
          "nse_optionchain": {"mode": "real_browser", "daily_cap": 450}}
HOSTS = {"www.nseindia.in": 2.5, "www.nseix.com": 1.0, "fred.stlouisfed.org": 1.0}
EXPIRIES = ["08-Dec-2026", "15-Dec-2026", "22-Dec-2026", "29-Dec-2026"]


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, access=ACCESS, hosts=HOSTS)
    env.at_ist(DAY, "18:35:00")
    return env


def kw(e):
    return dict(manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper, wall_clock=e.wall,
                hostname=lambda: HOSTNAME)


def rr_day():
    from investos.acquire.base import RunRange
    d = date.fromisoformat(DAY)
    return RunRange(d, d)


# ------------------------------------------------------------------ bodies
def chain_body(sym="NIFTY", expiry="08-Dec-2026", ts="04-Dec-2026 15:40:00", rows=3, und=None, row_expiry=None):
    data = [{"expiryDates": row_expiry or expiry,
             "CE": {"underlying": und or sym, "strikePrice": 25000 + 50 * i, "openInterest": 10},
             "PE": {"underlying": und or sym, "strikePrice": 25000 + 50 * i, "openInterest": 12}} for i in range(rows)]
    return json.dumps({"records": {"data": data, "timestamp": ts, "underlyingValue": 25698.9,
                                   "expiryDates": EXPIRIES, "strikePrices": [25000]},
                       "filtered": {"data": data}}).encode()


def info_body(expiries=EXPIRIES) -> bytes:
    return json.dumps({"expiryDates": list(expiries), "strikePrice": ["1500"]}).encode()


def master_body(n=3, stocks=None) -> bytes:
    stocks = stocks or [f"STK{i}" for i in range(n)]
    return json.dumps(stocks).encode()


def big_master() -> bytes:
    return json.dumps([f"S{i:03d}" for i in range(150)]).encode()


def fred_body(sid="SP500", last="2026-12-03", rows=150) -> bytes:
    lines = [f"observation_date,{sid}"] + [f"2026-06-{1 + i % 28:02d},{100 + i}" for i in range(rows - 1)] + [f"{last},7405.98"]
    return ("\n".join(lines) + "\n").encode()


def gift_body(ts="05-Dec-2026 02:44:30") -> bytes:
    return json.dumps({"data": [{"SYMBOL": "NIFTY", "LASTPRICE": "25871.00", "TIMESTMP": ts}]}).encode()


def collector(e, cls_name, **extra):
    from investos.acquire import recorders
    cls = getattr(recorders, cls_name)
    return e.make(cls, **extra)


def one(e, cls_name, key, body, status=200, **extra):
    from investos.acquire import recorders
    cls = getattr(recorders, cls_name)
    c = collector(e, cls_name, **extra)
    url = c.url(key)
    if cls.access_mode.value == "real_browser":
        e.browser.set(bresp(status, body, url=url), url=url)
    else:
        e.transport.set(url, resp(status, body))
    r = collector(e, cls_name, only_keys=[key], **extra).run(rr_day())
    return r


def outcome(r, key):
    return r.outcomes[key].value


# ================================================================== A1 identity, urls, keys
@pytest.mark.parametrize("cls_name,source,mode", [("OptionChainMetaCollector", "nse_oc_meta", "real_browser"),
                                                   ("OptionChainCollector", "nse_optionchain", "real_browser"),
                                                   ("GiftNiftyCollector", "nseix_gift", "honest"),
                                                   ("GlobalClosesCollector", "fred_global", "honest")])
def test_A1_identity(cls_name, source, mode):
    from investos.acquire import recorders
    cls = getattr(recorders, cls_name)
    assert cls.source == source and cls.source_version == f"{source.replace('_', '-')}-v1"
    assert cls.access_mode.value == mode and cls.date_keyed is False and cls.date_check_waiver is None
    assert cls.archive is False and cls.page_limit is None and dict(cls.extra_headers) == {}


def test_A1_urls_and_keys(e):
    m = collector(e, "OptionChainMetaCollector", items=["master-quote", "NIFTY/contract-info", "M&M/contract-info"])
    ks = list(m.keys(rr_day()))
    assert ks == [f"master-quote/{DAY}", f"NIFTY/contract-info/{DAY}", f"M&M/contract-info/{DAY}"]
    assert m.url(ks[0]) == NSE + "/master-quote"
    assert m.url(ks[1]) == NSE + "/option-chain-contract-info?symbol=NIFTY"
    assert m.url(ks[2]) == NSE + "/option-chain-contract-info?symbol=M%26M"
    c = collector(e, "OptionChainCollector", targets=[("NIFTY", "Indices", "2026-12-08"), ("M&M", "Equity", "2026-12-29")])
    ks = list(c.keys(rr_day()))
    assert ks == [f"NIFTY/2026-12-08/{DAY}", f"M&M/2026-12-29/{DAY}"]
    assert c.url(ks[0]) == NSE + "/option-chain-v3?type=Indices&symbol=NIFTY&expiry=08-Dec-2026"
    assert c.url(ks[1]) == NSE + "/option-chain-v3?type=Equity&symbol=M%26M&expiry=29-Dec-2026"
    g = collector(e, "GiftNiftyCollector")
    ks = list(g.keys(rr_day()))
    assert ks == [f"{n}/{DAY}/1835" for n in ("market-rate-derivatives", "nifty-market-rate",
                                               "daily-settlement-prices", "index-combined-oi")]
    assert g.url(ks[0]) == IX + "/market-rate?type=derivatives" and g.url(ks[1]) == IX + "/nifty-market-rate"
    f = collector(e, "GlobalClosesCollector")
    from investos.acquire.recorders import FRED_SERIES
    assert list(FRED_SERIES) == ["SP500", "NASDAQCOM", "NIKKEI225", "VIXCLS", "DGS10", "DTWEXBGS", "DCOILBRENTEU",
                                 "DEXINUS", "DEXUSEU"]
    assert [k for k in f.keys(rr_day())] == [f"{s}/{DAY}" for s in FRED_SERIES]
    assert f.url(f"DGS10/{DAY}") == FRED + "DGS10"


# ================================================================== A2 option chain bodies
def test_A2_chain_good_is_stored_byte_exact(e):
    body = chain_body()
    key = f"NIFTY/2026-12-08/{DAY}"
    r = one(e, "OptionChainCollector", key, body, targets=[("NIFTY", "Indices", "2026-12-08")])
    assert outcome(r, key) == "fetched"
    assert [p.read_bytes() for p in e.raw_files()] == [body]


@pytest.mark.planted
@pytest.mark.parametrize("body,status,want", [
    (chain_body(ts="03-Dec-2026 15:40:00"), 200, "missing_holiday"),      # stale session: not stored
    (chain_body(und="BANKNIFTY"), 200, "unreadable"),
    (chain_body(row_expiry="15-Dec-2026"), 200, "unreadable"),
    (chain_body(rows=0), 200, "unreadable"),
    (b"{}", 200, "unreadable"),
    (b"<html>Access Denied</html>", 200, "unreadable"),
    (chain_body(), 404, "unreadable"),
])
def test_A2_chain_bad_is_not_stored(e, body, status, want):
    key = f"NIFTY/2026-12-08/{DAY}"
    r = one(e, "OptionChainCollector", key, body, status, targets=[("NIFTY", "Indices", "2026-12-08")])
    assert outcome(r, key) == want
    assert e.raw_files() == []


# ================================================================== A3 meta bodies
def test_A3_meta_good_and_bad(e):
    items = ["master-quote", "NIFTY/contract-info"]
    r = one(e, "OptionChainMetaCollector", f"master-quote/{DAY}", big_master(), items=items)
    assert outcome(r, f"master-quote/{DAY}") == "fetched"
    r = one(e, "OptionChainMetaCollector", f"NIFTY/contract-info/{DAY}", info_body(), items=items)
    assert outcome(r, f"NIFTY/contract-info/{DAY}") == "fetched"


@pytest.mark.planted
@pytest.mark.parametrize("key,body", [(f"master-quote/{DAY}", master_body(3)), (f"master-quote/{DAY}", b"{}"),
                                      (f"NIFTY/contract-info/{DAY}", b'{"expiryDates":[]}'),
                                      (f"NIFTY/contract-info/{DAY}", b'{"expiryDates":["2026-12-08"]}'),
                                      (f"NIFTY/contract-info/{DAY}", b"<html></html>")])
def test_A3_meta_bad(e, key, body):
    r = one(e, "OptionChainMetaCollector", key, body, items=["master-quote", "NIFTY/contract-info"])
    assert outcome(r, key) == "unreadable" and e.raw_files() == []


# ================================================================== A4 gift, A5 fred
def test_A4_gift_good_and_bad(e):
    e.at_ist("2026-12-05", "08:45:00")
    k = "market-rate-derivatives/2026-12-05/0845"
    from investos.acquire.base import RunRange
    g = collector(e, "GiftNiftyCollector", only_keys=[k])
    assert list(g.keys(RunRange(date(2026, 12, 5), date(2026, 12, 5)))) == [k]
    e.transport.set(g.url(k), resp(200, gift_body()))
    r = g.run(RunRange(date(2026, 12, 5), date(2026, 12, 5)))
    assert outcome(r, k) == "fetched"


@pytest.mark.planted
@pytest.mark.parametrize("body", [b"", b"[]", b'{"data":[]}', b'{"data":[{"X":1}]}', b"<html>denied</html>"])
def test_A4_gift_bad(e, body):
    k = f"market-rate-derivatives/{DAY}/1835"
    r = one(e, "GiftNiftyCollector", k, body)
    assert outcome(r, k) == "unreadable" and e.raw_files() == []


def test_A5_fred_good_and_bad(e):
    k = f"SP500/{DAY}"
    assert outcome(one(e, "GlobalClosesCollector", k, fred_body()), k) == "fetched"


@pytest.mark.planted
@pytest.mark.parametrize("body", [fred_body(rows=20), fred_body(last="2026-10-01"), fred_body(last="2026-12-20"),
                                  fred_body(sid="VIXCLS"), b"<html>x</html>"])
def test_A5_fred_bad(e, body):
    k = f"SP500/{DAY}"
    assert outcome(one(e, "GlobalClosesCollector", k, body), k) == "unreadable" and e.raw_files() == []


# ================================================================== A6 refusals
@pytest.mark.parametrize("date_s,hms,status", [("2026-12-04", "12:00:00", "market_hours"),
                                                ("2026-12-04", "08:30:00", "market_hours"),
                                                ("2026-12-04", "16:29:59", "market_hours"),
                                                ("2026-12-05", "18:35:00", "weekend"),
                                                ("2026-12-06", "18:35:00", "weekend")])
def test_A6_option_chain_refused_without_request(e, date_s, hms, status):
    from investos.acquire.recorders import run_option_chain
    e.at_ist(date_s, hms)
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res.status == status and e.browser.urls == [] and e.raw_files() == []


@pytest.mark.planted
def test_A6_weekday_after_close_is_not_refused(e):
    from investos.acquire.recorders import run_option_chain
    e.at_ist(DAY, "16:30:00")
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, dry_run=True, **kw(e))
    assert res.status not in ("market_hours", "weekend")


# ================================================================== A7 staged run
def script_day(e, *, stocks=("AAA", "BBB"), master=None):
    """Script every URL a full evening run asks for."""
    b = e.browser
    master = master if master is not None else json.dumps(["NIFTY"] + list(stocks) + [f"Z{i}" for i in range(150)]).encode()
    b.set(bresp(200, master, url=NSE + "/master-quote"), url=NSE + "/master-quote")
    for s in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        u = f"{NSE}/option-chain-contract-info?symbol={s}"
        b.set(bresp(200, info_body(), url=u), url=u)
        for x in EXPIRIES[:3]:
            cu = f"{NSE}/option-chain-v3?type=Indices&symbol={s}&expiry={x}"
            b.set(bresp(200, chain_body(s, x), url=cu), url=cu)
    allstk = list(stocks) + [f"Z{i}" for i in range(150)]
    for s in allstk:
        u = f"{NSE}/option-chain-contract-info?symbol={s}"
        b.set(bresp(200, info_body(EXPIRIES[3:]), url=u), url=u)
        cu = f"{NSE}/option-chain-v3?type=Equity&symbol={s}&expiry={EXPIRIES[3]}"
        b.set(bresp(200, chain_body(s, EXPIRIES[3]), url=cu), url=cu)


def test_A7_full_run_order_and_rerun_zero_requests(e):
    from investos.acquire.recorders import run_option_chain
    script_day(e)
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res.status == "complete"
    urls = e.browser.urls
    assert urls[0] == NSE + "/master-quote"
    i_idx_chain = urls.index(f"{NSE}/option-chain-v3?type=Indices&symbol=NIFTY&expiry=08-Dec-2026")
    i_stk_info = urls.index(f"{NSE}/option-chain-contract-info?symbol=AAA")
    assert i_idx_chain < i_stk_info                                    # indices first, so a late block loses stocks only
    idx = [u for u in urls if "type=Indices" in u]
    assert len(idx) == 12                                              # 4 indices x 3 expiries
    stk = [u for u in urls if "type=Equity" in u]
    assert len(stk) == 152 and all(u.endswith("expiry=29-Dec-2026") for u in stk)   # 1 expiry per stock
    assert not any("symbol=NIFTY&" in u and "Equity" in u for u in urls)             # indices are not asked as stocks
    n = len(urls)
    res2 = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res2.status == "complete" and len(e.browser.urls) == n      # manifest skip, zero requests


def test_A8_block_aborts_run_and_stocks_untouched(e):
    from investos.acquire.recorders import run_option_chain
    script_day(e)
    u = f"{NSE}/option-chain-v3?type=Indices&symbol=BANKNIFTY&expiry=08-Dec-2026"
    e.browser.set(bresp(403, b"denied", url=u), url=u)
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res.status == "aborted"
    assert not any("Equity" in x or "symbol=AAA" in x for x in e.browser.urls)


def test_A9_holiday_ends_without_stock_requests(e):
    from investos.acquire.recorders import run_option_chain
    script_day(e)
    for s in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        for x in EXPIRIES[:3]:
            cu = f"{NSE}/option-chain-v3?type=Indices&symbol={s}&expiry={x}"
            e.browser.set(bresp(200, chain_body(s, x, ts="03-Dec-2026 15:40:00"), url=cu), url=cu)
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, **kw(e))
    assert res.status == "no_session"
    assert not any("symbol=AAA" in x for x in e.browser.urls) and e.raw_files() != [] and \
        not any("option-chain-v3" in json.loads(l)["url"] for p in e.man.glob("nse_optionchain.jsonl") for l in p.read_text().splitlines())


def test_A9_dry_run_no_request_no_file(e):
    from investos.acquire.recorders import run_option_chain
    res = run_option_chain(e.cfg, now=e.now, browser=e.browser, dry_run=True, **kw(e))
    assert e.browser.urls == [] and e.raw_files() == [] and res.requests == 0


# ================================================================== A10 gift and global runs
def test_A10_gift_weekend_is_empty_and_weekday_runs(e):
    from investos.acquire.recorders import run_gift
    e.at_ist("2026-12-05", "08:45:00")
    assert run_gift(e.cfg, now=e.now, transport=e.transport, **kw(e)) == {}
    e.at_ist("2026-12-07", "08:45:00")                                  # Monday
    for n, path in (("market-rate-derivatives", "/market-rate?type=derivatives"), ("nifty-market-rate", "/nifty-market-rate"),
                    ("daily-settlement-prices", "/daily-settlement-prices"), ("index-combined-oi", "/index-combined-oi")):
        e.transport.set(IX + path, resp(200, gift_body() if n.startswith("market-rate") else b'[{"a":1}]'))
    out = run_gift(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert list(out) == ["nseix_gift"] and out["nseix_gift"].http_calls == 4
    assert e.transport.n() == 4 and all(c["headers"]["User-Agent"].startswith("InvestOS/") for c in e.transport.calls)


def test_A10_global_run_and_rerun(e):
    from investos.acquire.recorders import FRED_SERIES, run_global
    for s in FRED_SERIES:
        e.transport.set(FRED + s, resp(200, fred_body(s)))
    out = run_global(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert out["fred_global"].http_calls == 9
    run_global(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert e.transport.n() == 9
    plan = run_global(e.cfg, now=e.now, transport=e.transport, dry_run=True, **kw(e))
    assert plan == {"fred_global": [f"{s}/{DAY}" for s in FRED_SERIES]}


# ================================================================== A11 CLI
@pytest.fixture
def cli(monkeypatch):
    from investos.acquire import recorders
    calls = []
    monkeypatch.setattr(recorders, "_execute", lambda cfg, only, dry, headless, notifier=None: calls.append((only, dry, headless)) or 0,
                        raising=False)
    return calls


def test_A11_cli_exit_codes(cli, tmp_path, monkeypatch):
    from investos.acquire import recorders
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path, contact="me@real.example", access=ACCESS, hosts=HOSTS)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    assert recorders.main([]) == 0 and cli[-1] == (None, False, False)
    assert recorders.main(["--only", "global", "--dry-run", "--headless"]) == 0 and cli[-1] == ("global", True, True)
    n = len(cli)
    for bad in (["--bogus"], ["--only", "nope"], ["--only"], ["--only", "global", "--only", "gift_nifty"]):
        assert recorders.main(bad) == 2
    assert len(cli) == n


def test_A11_cli_refuses_placeholder_contact(tmp_path, monkeypatch, cli):
    from investos.acquire import recorders
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    assert recorders.main([]) == 1 and cli == []


def test_A11_collect_dispatch_knows_recorders():
    assert "recorders" in (REPO / "src" / "investos" / "cli.py").read_text()


# ================================================================== A12 .. A16 static
def test_A12_registry():
    from investos.acquire.registry import adapters, waived_adapters
    names = {c.source for c in adapters()}
    assert {"nse_oc_meta", "nse_optionchain", "nseix_gift", "fred_global"} <= names
    assert not [s for s, _ in waived_adapters() if s in names and s.startswith(("nse", "fred"))]


def test_A13_example_config():
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in ("nse_oc_meta", "nse_optionchain", "nseix_gift", "fred_global"):
        assert f"# [collect.access.{s}]" in raw, s
    assert not any(s in t.get("collect", {}).get("access", {}) for s in ("nse_oc_meta", "nse_optionchain", "nseix_gift", "fred_global"))
    assert t["rate_limits"]["hosts"]["www.nseix.com"] >= 1.0 and t["rate_limits"]["hosts"]["fred.stlouisfed.org"] >= 1.0
    assert t["rate_limits"]["hosts"]["www.nseindia.in"] >= 2.5


@pytest.mark.parametrize("name,label,sub,times", [
    ("oc", "com.investos.recorders-oc", "option_chain", {(h, m, w) for h, m in [(18, 35)] for w in range(1, 6)}),
    ("gift", "com.investos.recorders-gift", "gift_nifty", {(h, m, w) for h, m in [(8, 45), (15, 40), (23, 5)] for w in range(1, 6)}),
    ("global", "com.investos.recorders-global", "global", {(7, 50, None)})])
def test_A14_plists(name, label, sub, times):
    p = LAUNCHD / f"com.investos.recorders-{name}.plist.example"
    raw = p.read_text()
    import re
    for c in re.findall(r"<!--(.*?)-->", raw, re.S):
        assert "--" not in c, "double hyphen inside an XML comment"
    d = plistlib.loads(p.read_bytes())
    assert d["Label"] == label
    assert d["ProgramArguments"][-4:-1] == ["collect", "recorders", "--only"] and d["ProgramArguments"][-1] == sub
    env = d["EnvironmentVariables"]
    assert env["INVESTOS_ROOT"] and env["INVESTOS_CONFIG"].endswith("investos.toml")
    sci = d["StartCalendarInterval"]
    sci = sci if isinstance(sci, list) else [sci]
    got = {(i["Hour"], i["Minute"], i.get("Weekday")) for i in sci}
    assert got == times


def test_A15_installer_template():
    text = INSTALLER.read_text()
    assert text.startswith("#!/bin/bash") and os.access(INSTALLER, os.X_OK)
    for needle in ("launchctl bootstrap", "plutil -lint", "collect recorders", "investos check", "INVESTOS_ROOT",
                   "INVESTOS_CONFIG", "com.investos.recorders-oc", "com.investos.recorders-gift",
                   "com.investos.recorders-global", "StartCalendarInterval", ".state"):
        assert needle in text, needle
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True).returncode == 0


def test_A16_module_hygiene():
    src = SRC.read_text()
    for banned in ("import csv", "import xml", "html.parser", "bs4", "lxml", "pandas", "stealth", "webdriver", "jitter",
                   "import random", "user_agent", "market_hours = "):
        assert banned not in src, banned
    assert "RealBrowserTransport" in src or "browser" in src

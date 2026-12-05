"""S1-T20: daily snapshot recorders (NSE fii/dii, ASM, GSM, holidays, lot sizes; CCIL; FBIL; IMD). Fake browser, fake
transport, fake clocks; no network. investos imports happen inside functions."""
from __future__ import annotations

import json
import plistlib
import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from _s1_helpers import HOSTNAME, S1Env, bresp
from _collector_helpers import resp

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "snapshots.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
LAUNCHD = REPO / "ops" / "launchd"
DAY = "2026-12-04"                                    # Friday, ISO week 49
NSE = "https://www.nseindia.in/api"
ARCH = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
CCIL = "https://www.ccilindia.com/tenorwise-indicative-yields"
FBIL = "https://www.fbil.org.in/wasdm"
IMD = "https://mausam.imd.gov.in/imd_latest/contents/rainfallinformation.php"
ACCESS = {"nse_snapshot": {"mode": "real_browser", "daily_cap": 40},
          "ccil_tenor_yields": {"mode": "honest", "daily_cap": 10},
          "fbil_daily": {"mode": "honest", "daily_cap": 10},
          "imd_rainfall": {"mode": "honest", "daily_cap": 10}}
HOSTS = {"www.nseindia.in": 2.5, "nsearchives.nseindia.com": 1.0, "www.ccilindia.com": 1.0, "www.fbil.org.in": 1.0,
         "mausam.imd.gov.in": 1.0}


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, access=ACCESS, hosts=HOSTS)
    env.at_ist(DAY, "18:25:00")
    return env


def kw(e):
    return dict(manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper, wall_clock=e.wall,
                hostname=lambda: HOSTNAME)


def rr_day():
    from investos.acquire.base import RunRange
    d = date.fromisoformat(DAY)
    return RunRange(d, d)


# ------------------------------------------------------------------ bodies
def fiidii_body() -> bytes:
    return json.dumps([{"category": "DII", "date": "04-Dec-2026", "buyValue": "1", "sellValue": "2", "netValue": "-1"},
                       {"category": "FII/FPI", "date": "04-Dec-2026", "buyValue": "3", "sellValue": "2", "netValue": "1"}]).encode()


def json_rows(n=3) -> bytes:
    return json.dumps({"data": [{"symbol": f"S{i}", "isin": f"INE{i:09d}"} for i in range(n)]}).encode()


def lots_body(n=120) -> bytes:
    lines = ["UNDERLYING                                  ,SYMBOL    ,DEC-26    ,JAN-27    "]
    lines += [f"Name {i}                                   ,S{i}      ,{100 + i}      ,{100 + i}      " for i in range(n)]
    return ("\n".join(lines) + "\n").encode()


def ccil_body(rows=8, with_table=True) -> bytes:
    tr = "".join(f'<tr><td align="left">04-12-2026</td><td align="left">{i}Y</td><td align="left">GS {i}</td>'
                 f'<td align="left">6.{i}</td></tr>' for i in range(rows))
    tbl = f'<table id="dtTable"><thead><tr><th>Date</th><th>Tenor Bucket</th><th>Security</th><th>YTM (%)</th></tr></thead><tbody>{tr}</tbody></table>'
    return f"<html><body>{tbl if with_table else ''}</body></html>".encode()


def fbil_ref_body() -> bytes:
    return json.dumps([{"processRunDate": "2026-12-04 00:00:00", "subProdName": "INR / 1 USD",
                        "displayTime": "2026-12-04 13:00:00", "rate": 92.9139, "comments": ""}]).encode()


def fbil_mibor_body(rows=30) -> bytes:
    return json.dumps({"productName": "Overnight MIBOR",
                       "benchMarkTrend": [{"publishDate": f"2026-11-{1 + i % 28:02d}", "rate": 5.5} for i in range(rows)]}).encode()


def imd_body(n=700, daily=True) -> bytes:
    areas = "".join(f'"balloonText": "D{i} :<\\/br> Departure : -9%<\\/br>Actual : 1 mm<\\/br>Normal : 2 mm"\n' for i in range(n))
    head = "Daily (04-12-2026) Weekly (26-11-2026 To 02-12-2026)" if daily else "no radio"
    return f"<html><body>{head}<script>var areas=[{areas}];</script></body></html>".encode()


def make(e, cls_name, **extra):
    from investos.acquire import snapshots
    return e.make(getattr(snapshots, cls_name), **extra)


def one(e, cls_name, key, body, status=200):
    from investos.acquire import snapshots
    cls = getattr(snapshots, cls_name)
    url = make(e, cls_name).url(key)
    if cls.access_mode.value == "real_browser":
        e.browser.set(bresp(status, body, url=url), url=url)
    else:
        e.transport.set(url, resp(status, body))
    return make(e, cls_name, only_keys=[key]).run(rr_day()).outcomes[key].value


# ================================================================== B1 identity, urls, keys
@pytest.mark.parametrize("cls_name,source,mode", [("NseSnapshotCollector", "nse_snapshot", "real_browser"),
                                                   ("CcilYieldsCollector", "ccil_tenor_yields", "honest"),
                                                   ("FbilCollector", "fbil_daily", "honest"),
                                                   ("ImdRainfallCollector", "imd_rainfall", "honest")])
def test_B1_identity(cls_name, source, mode):
    from investos.acquire import snapshots
    cls = getattr(snapshots, cls_name)
    assert cls.source == source and cls.source_version == f"{source.replace('_', '-')}-v1"
    assert cls.access_mode.value == mode and cls.date_keyed is False and cls.archive is False


def test_B1_keys_and_urls(e):
    n = make(e, "NseSnapshotCollector")
    ks = list(n.keys(rr_day()))
    assert ks == [f"fiidii/{DAY}", f"asm/{DAY}", f"gsm/{DAY}", "holiday-master/2026-W49", "fo-mktlots/2026-W49"]
    assert [n.url(k) for k in ks] == [NSE + "/fiidiiTradeReact", NSE + "/reportASM", NSE + "/reportGSM",
                                      NSE + "/holiday-master?type=trading", ARCH]
    assert list(make(e, "CcilYieldsCollector").keys(rr_day())) == [f"tenorwise/{DAY}"]
    f = make(e, "FbilCollector")
    ks = list(f.keys(rr_day()))
    assert ks == [f"refrates/{DAY}", f"ovnmibor-12m/{DAY}"]
    assert f.url(ks[0]) == FBIL + "/refrates/fetch?authenticated=false" and f.url(ks[1]) == FBIL + "/ovnmibor/fetchgraphdata/12M"
    assert make(e, "ImdRainfallCollector").url(f"rainfall/{DAY}") == IMD


# ================================================================== B2 bodies: good is byte-exact, bad is not stored
@pytest.mark.parametrize("cls_name,key,body", [
    ("NseSnapshotCollector", f"fiidii/{DAY}", fiidii_body()), ("NseSnapshotCollector", f"asm/{DAY}", json_rows()),
    ("NseSnapshotCollector", f"gsm/{DAY}", json_rows()), ("NseSnapshotCollector", "holiday-master/2026-W49", json_rows()),
    ("NseSnapshotCollector", "fo-mktlots/2026-W49", lots_body()), ("CcilYieldsCollector", f"tenorwise/{DAY}", ccil_body()),
    ("FbilCollector", f"refrates/{DAY}", fbil_ref_body()), ("FbilCollector", f"ovnmibor-12m/{DAY}", fbil_mibor_body()),
    ("ImdRainfallCollector", f"rainfall/{DAY}", imd_body())])
def test_B2_good_is_stored_byte_exact(e, cls_name, key, body):
    assert one(e, cls_name, key, body) == "fetched"
    assert [p.read_bytes() for p in e.raw_files()] == [body]


@pytest.mark.planted
@pytest.mark.parametrize("cls_name,key,body,status", [
    ("NseSnapshotCollector", f"fiidii/{DAY}", b"<html>Access Denied</html>", 200),
    ("NseSnapshotCollector", f"asm/{DAY}", b"[]", 200),
    ("NseSnapshotCollector", f"gsm/{DAY}", json_rows(), 500),
    ("NseSnapshotCollector", "fo-mktlots/2026-W49", b"<html>nope</html>", 200),
    ("NseSnapshotCollector", "fo-mktlots/2026-W49", lots_body(5), 200),
    ("CcilYieldsCollector", f"tenorwise/{DAY}", ccil_body(with_table=False), 200),
    ("CcilYieldsCollector", f"tenorwise/{DAY}", ccil_body(rows=2), 200),
    ("FbilCollector", f"refrates/{DAY}", b"[]", 200),
    ("FbilCollector", f"ovnmibor-12m/{DAY}", b'{"benchMarkTrend":[]}', 200),
    ("FbilCollector", f"ovnmibor-12m/{DAY}", b"<html>login</html>", 200),
    ("ImdRainfallCollector", f"rainfall/{DAY}", imd_body(n=5), 200),
    ("ImdRainfallCollector", f"rainfall/{DAY}", imd_body(daily=False), 200)])
def test_B2_bad_is_not_stored(e, cls_name, key, body, status):
    assert one(e, cls_name, key, body, status) == "unreadable" and e.raw_files() == []


# ================================================================== B3 NSE run
def script_nse(e):
    for p, b in (("/fiidiiTradeReact", fiidii_body()), ("/reportASM", json_rows()), ("/reportGSM", json_rows()),
                 ("/holiday-master?type=trading", json_rows())):
        e.browser.set(bresp(200, b, url=NSE + p), url=NSE + p)
    e.browser.set(bresp(200, lots_body(), url=ARCH), url=ARCH)


def test_B3_run_order_anchor_and_rerun(e):
    from investos.acquire.snapshots import ARCHIVE_ANCHOR, run_nse_snapshots
    script_nse(e)
    anchors = []
    res = run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=anchors.append, **kw(e))
    assert res.status == "complete" and res.requests == 5
    assert e.browser.urls == [NSE + "/fiidiiTradeReact", NSE + "/reportASM", NSE + "/reportGSM",
                              NSE + "/holiday-master?type=trading", ARCH]
    assert anchors[-1] == ARCHIVE_ANCHOR and len(anchors) == 2          # api anchor first, archive anchor before the file
    run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=anchors.append, **kw(e))
    assert len(e.browser.urls) == 5                                      # manifest skip: zero requests on rerun


def test_B3_weekly_files_not_asked_again_next_day(e):
    from investos.acquire.snapshots import run_nse_snapshots
    script_nse(e)
    run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=lambda u: None, **kw(e))
    e.at_ist("2026-12-07", "18:25:00")                                   # next Monday: new ISO week, asked again
    run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=lambda u: None, **kw(e))
    assert len(e.browser.urls) == 10
    e.at_ist("2026-12-08", "18:25:00")                                   # Tuesday: only the three daily files
    run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=lambda u: None, **kw(e))
    assert len(e.browser.urls) == 13


def test_B3_block_stops_before_archive(e):
    from investos.acquire.snapshots import run_nse_snapshots
    script_nse(e)
    e.browser.set(bresp(403, b"denied", url=NSE + "/reportASM"), url=NSE + "/reportASM")
    res = run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=lambda u: None, **kw(e))
    assert res.status == "aborted" and ARCH not in e.browser.urls and NSE + "/reportGSM" not in e.browser.urls


@pytest.mark.parametrize("date_s,hms,status", [("2026-12-04", "12:00:00", "market_hours"), ("2026-12-04", "16:29:59", "market_hours"),
                                                ("2026-12-05", "18:25:00", "weekend")])
def test_B3_refused_without_request(e, date_s, hms, status):
    from investos.acquire.snapshots import run_nse_snapshots
    e.at_ist(date_s, hms)
    res = run_nse_snapshots(e.cfg, now=e.now, browser=e.browser, set_anchor=lambda u: None, **kw(e))
    assert res.status == status and e.browser.urls == [] and e.raw_files() == []


def test_B3_dry_run_no_request(e):
    from investos.acquire.snapshots import run_nse_snapshots
    res = run_nse_snapshots(e.cfg, now=e.now, browser=None, set_anchor=None, dry_run=True, **kw(e))
    assert res.status == "dry_run" and res.requests == 0 and e.raw_files() == []


# ================================================================== B4 public (honest) run
def script_public(e):
    for u, b in ((CCIL, ccil_body()), (FBIL + "/refrates/fetch?authenticated=false", fbil_ref_body()),
                 (FBIL + "/ovnmibor/fetchgraphdata/12M", fbil_mibor_body()), (IMD, imd_body())):
        e.transport.set(u, resp(200, b))


def test_B4_public_run_rerun_and_user_agent(e):
    from investos.acquire.snapshots import run_public
    script_public(e)
    out = run_public(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert set(out) == {"ccil_tenor_yields", "fbil_daily", "imd_rainfall"} and e.transport.n() == 4
    assert all(c["headers"]["User-Agent"].startswith("InvestOS/") for c in e.transport.calls)
    run_public(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert e.transport.n() == 4


def test_B4_weekend_only_imd(e):
    from investos.acquire.snapshots import run_public
    e.at_ist("2026-12-06", "19:10:00")
    script_public(e)
    out = run_public(e.cfg, now=e.now, transport=e.transport, **kw(e))
    assert list(out) == ["imd_rainfall"] and e.transport.n() == 1


# ================================================================== B5 static: registry, config, plists, hygiene
def test_B5_registry_and_cli():
    from investos.acquire.registry import adapters
    names = {c.source for c in adapters()}
    assert {"nse_snapshot", "ccil_tenor_yields", "fbil_daily", "imd_rainfall"} <= names
    cli = (REPO / "src" / "investos" / "acquire" / "recorders.py").read_text()
    for o in ("nse_snapshots", "india_public"):
        assert o in cli


def test_B5_example_config():
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in ACCESS:
        assert f"# [collect.access.{s}]" in raw and s not in t.get("collect", {}).get("access", {})
    for h in ("www.ccilindia.com", "www.fbil.org.in", "mausam.imd.gov.in"):
        assert t["rate_limits"]["hosts"][h] >= 1.0


@pytest.mark.parametrize("name,sub,times", [
    ("nse", "nse_snapshots", {(18, 25, w) for w in range(1, 6)}),
    ("public", "india_public", {(19, 10, None)})])
def test_B5_plists(name, sub, times):
    p = LAUNCHD / f"com.investos.recorders-{name}.plist.example"
    raw = p.read_text()
    for c in re.findall(r"<!--(.*?)-->", raw, re.S):
        assert "--" not in c
    d = plistlib.loads(p.read_bytes())
    assert d["Label"] == f"com.investos.recorders-{name}"
    assert d["ProgramArguments"][-4:-1] == ["collect", "recorders", "--only"] and d["ProgramArguments"][-1] == sub
    sci = d["StartCalendarInterval"]
    sci = sci if isinstance(sci, list) else [sci]
    assert {(i["Hour"], i["Minute"], i.get("Weekday")) for i in sci} == times


def test_B5_installer_has_new_jobs():
    text = (REPO / "ops" / "install_recorders.command").read_text()
    for needle in ("com.investos.recorders-nse", "com.investos.recorders-public", "nse_snapshots", "india_public"):
        assert needle in text, needle


def test_B5_module_hygiene():
    src = SRC.read_text()
    for banned in ("stealth", "webdriver", "jitter", "import random", "user_agent", "market_hours = ", "bs4", "lxml", "pandas"):
        assert banned not in src, banned

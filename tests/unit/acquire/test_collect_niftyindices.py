"""S1-T15: niftyindices.com adapters (spec collect_niftyindices). investos imports happen inside functions so each test
fails individually while src/investos/acquire/niftyindices.py is absent. Fake transport and clocks; one local server
for the POST adapter; no internet."""
from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import threading
import tomllib
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit, parse_qs

import pytest

from _collector_helpers import resp
from _s1_helpers import HOSTNAME, S1Env

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "niftyindices.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
PLIST = REPO / "ops" / "launchd" / "com.investos.niftyindices.plist.example"
INSTALLER = REPO / "ops" / "install_niftyindices.command"
UTC = timezone.utc
NOW = datetime(2026, 12, 5, 13, 17, tzinfo=UTC)        # 18:47 IST, Sat 5 Dec 2026
TODAY = date(2026, 12, 5)
YESTERDAY = date(2026, 12, 4)
BASE = "https://www.niftyindices.com"
ENDPOINT = {"price": "getHistoricaldatatabletoString", "tri": "getTotalReturnIndexString",
            "pepb": "getpepbHistoricaldataDBtoString"}
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
HEADER = "Company Name,Industry,Symbol,Series,ISIN Code"


def dmy(d: date) -> str:
    return f"{d.day:02d}-{MON[d.month - 1]}-{d.year}"


def dmy_sp(d: date) -> str:
    return f"{d.day:02d} {MON[d.month - 1]} {d.year}"


def hist_url(kind: str, name: str, a: date, b: date) -> str:
    cinfo = f"{{'name':'{name.upper()}','startDate':'{dmy(a)}','endDate':'{dmy(b)}','indexName':'{name.upper()}'}}"
    return f"{BASE}/BackPage/{ENDPOINT[kind]}?cinfo={quote(cinfo, safe='')}"


def csv_url(stem: str) -> str:
    return f"{BASE}/IndexConstituent/{stem}.csv"


def hist_body(kind: str, dates, empty=False) -> bytes:
    if empty:
        return b"[]"
    rows = []
    for d in dates:
        if kind == "price":
            rows.append({"RequestNumber": "His1", "Index Name": "", "INDEX_NAME": "Nifty 50", "HistoricalDate": dmy_sp(d),
                         "OPEN": "21487.25", "HIGH": "21741.35", "LOW": "21448.85", "CLOSE": "21725.70"})
        elif kind == "tri":
            rows.append({"RequestNumber": "TRI1", "Index Name": "Nifty 50", "Date": dmy_sp(d),
                         "TotalReturnsIndex": "31939.59", "NTR_Value": "28933.54"})
        else:
            rows.append({"RequestNumber": "pepb1", "Index Name": "Nifty 50", "pe": "22.46", "pb": "3.83",
                         "divYield": "1.23", "DATE": dmy_sp(d)})
    return json.dumps(rows).encode()


def csv_body(rows=6, header=HEADER) -> bytes:
    lines = [header] + [f"Company {i} Ltd.,Financial Services,SYM{i},EQ,INE{100000 + i:06d}" .replace("INE", "INE") + "0"
                        for i in range(rows)]
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, hosts={"www.niftyindices.com": 2.5})
    env.now = NOW
    return env


def kw(e) -> dict:
    return dict(transport=e.transport, manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper,
                wall_clock=e.wall, hostname=lambda: HOSTNAME)


def mod():
    from investos.acquire import niftyindices
    return niftyindices


# ================================================================== T1 identity
@pytest.mark.parametrize("cls_name,source,version", [("NiftyHistoryCollector", "nifty_index_history", "nifty-index-history-v1"),
                                                     ("NiftyConstituentsCollector", "nifty_constituents", "nifty-constituents-v1")])
def test_T1_identity(cls_name, source, version):
    from investos.acquire.base import AccessMode
    cls = getattr(mod(), cls_name)
    assert (cls.source, cls.source_version) == (source, version)
    assert cls.access_mode is AccessMode.HONEST and cls.date_keyed is False and cls.date_check_waiver is None
    assert cls.archive is False and cls.page_limit is None and dict(cls.extra_headers) == {}


# ================================================================== T2 table
def test_T2_index_table():
    m = mod()
    slugs = [i.slug for i in m.INDICES]
    assert len(slugs) == len(set(slugs))
    assert all(re.fullmatch(r"[a-z0-9-]+", s) for s in slugs)
    need = ["nifty-50", "nifty-next-50", "nifty-100", "nifty-200", "nifty-500", "nifty-midcap-50", "nifty-midcap-100",
            "nifty-midcap-150", "nifty-smallcap-50", "nifty-smallcap-100", "nifty-smallcap-250", "nifty-bank", "nifty-it",
            "nifty-auto", "nifty-fmcg", "nifty-pharma", "nifty-metal", "nifty-realty", "nifty-private-bank",
            "nifty-psu-bank", "nifty-financial-services", "nifty-alpha-50", "nifty-low-volatility-50",
            "nifty200-momentum-30", "nifty500-value-50", "nifty200-quality-30", "nifty500-momentum-50"]
    assert set(need) <= set(slugs)
    assert {i.group for i in m.INDICES} == {"broad", "sectoral", "factor"}
    assert [i.slug for i in m.INDICES if i.csv_verified] == ["nifty-50"]
    n50 = m.index_by_slug("nifty-50")
    assert n50.name == "Nifty 50" and n50.csv == "ind_nifty50list"
    assert m.index_by_slug("nifty-private-bank").name == "Nifty Pvt Bank"
    with pytest.raises(KeyError):
        m.index_by_slug("nope")


# ================================================================== T3 urls and keys
@pytest.mark.parametrize("kind", ["price", "tri", "pepb"])
def test_T3_history_url_and_key(e, kind):
    m = mod()
    idx = m.index_by_slug("nifty-private-bank")
    a, b = date(1990, 1, 1), YESTERDAY
    req = m.HistReq(kind, idx, a, b)
    assert req.key == f"{kind}/nifty-private-bank/1990-01-01_2026-12-04"
    c = e.make(m.NiftyHistoryCollector, requests=[req])
    assert c.url(req.key) == hist_url(kind, "Nifty Pvt Bank", a, b)
    q = parse_qs(urlsplit(c.url(req.key)).query)["cinfo"][0]
    assert q == "{'name':'NIFTY PVT BANK','startDate':'01-Jan-1990','endDate':'04-Dec-2026','indexName':'NIFTY PVT BANK'}"


def test_T3_constituents_url_and_key(e):
    m = mod()
    c = e.make(m.NiftyConstituentsCollector)
    from investos.acquire.base import RunRange
    keys = list(c.keys(RunRange(TODAY, TODAY)))
    assert "nifty-50/2026-12-05" in keys and all(k.endswith("/2026-12-05") for k in keys)
    assert c.url("nifty-50/2026-12-05") == csv_url("ind_nifty50list")
    slugs = {k.split("/")[0] for k in keys}
    assert slugs == {i.slug for i in m.INDICES if i.csv}


# ================================================================== T4 history checks
def run_req(e, kind, name_slug, a, b, body, status=200):
    from investos.acquire.base import RunRange
    m = mod()
    idx = m.index_by_slug(name_slug)
    req = m.HistReq(kind, idx, a, b)
    c = e.make(m.NiftyHistoryCollector, requests=[req])
    e.transport.set(c.url(req.key), resp(status, body))
    r = c.run(RunRange(TODAY, TODAY))
    return r, req.key


def days(a, n):
    return [a + timedelta(days=i) for i in range(n)]


@pytest.mark.parametrize("kind", ["price", "tri", "pepb"])
def test_T4_history_good_is_stored_byte_exact(e, kind):
    a, b = date(2026, 11, 20), YESTERDAY
    body = hist_body(kind, days(a, 14))
    r, key = run_req(e, kind, "nifty-50", a, b, body)
    assert r.outcomes[key].value == "fetched" and len(e.raw_files()) == 1
    assert e.raw_files()[0].read_bytes() == body


@pytest.mark.parametrize("label,body,status,want", [
    ("not json", b"<html>Access Denied</html>", 200, "unreadable"),
    ("json object", b'{"d": []}', 200, "unreadable"),
    ("price empty", b"[]", 200, "unreadable"),
    ("zero body", b"0", 200, "unreadable"),
    ("http 500-less 404", b"nope", 404, "unreadable"),
])
def test_T4_history_price_bad(e, label, body, status, want):
    r, key = run_req(e, "price", "nifty-50", date(2026, 11, 20), YESTERDAY, body, status)
    assert r.outcomes[key].value == want and e.raw_files() == [], label


@pytest.mark.parametrize("kind", ["tri", "pepb"])
def test_T4_history_empty_tri_pepb_is_missing_not_unreadable(e, kind):
    r, key = run_req(e, kind, "nifty-alpha-50", date(1990, 1, 1), YESTERDAY, b"[]")
    assert r.outcomes[key].value == "missing_holiday" and e.raw_files() == []


def test_T4_history_date_outside_window_or_stale_or_missing_field(e):
    a, b = date(2026, 11, 20), YESTERDAY
    r, key = run_req(e, "price", "nifty-50", a, b, hist_body("price", [date(2026, 11, 1)] + days(a, 5)))
    assert r.outcomes[key].value == "unreadable"                                   # a date before the window start
    r, key = run_req(e, "price", "nifty-100", a, b, hist_body("price", [date(2026, 11, 20), date(2026, 11, 21)]))
    assert r.outcomes[key].value == "unreadable"                                   # newest is 13 days before end
    rows = json.loads(hist_body("price", days(a, 3)))
    del rows[0]["CLOSE"]
    r, key = run_req(e, "price", "nifty-200", a, b, json.dumps(rows).encode())
    assert r.outcomes[key].value == "unreadable"
    r, key = run_req(e, "tri", "nifty-500", a, b, hist_body("price", days(a, 3)))    # price rows under a tri key
    assert r.outcomes[key].value == "unreadable"


# ================================================================== T5 constituents checks
def run_csv(e, slug, body, status=200):
    from investos.acquire.base import RunRange
    m = mod()
    c = e.make(m.NiftyConstituentsCollector, only_keys=[f"{slug}/{TODAY.isoformat()}"])
    e.transport.set(c.url(f"{slug}/{TODAY.isoformat()}"), resp(status, body))
    r = c.run(RunRange(TODAY, TODAY))
    return r.outcomes[f"{slug}/{TODAY.isoformat()}"].value


def test_T5_constituents(e):
    good = csv_body()
    assert run_csv(e, "nifty-50", good) == "fetched" and e.raw_files()[0].read_bytes() == good
    assert run_csv(e, "nifty-100", csv_body(header="Company,Industry,Symbol")) == "unreadable"
    assert run_csv(e, "nifty-200", csv_body(rows=2)) == "unreadable"
    assert run_csv(e, "nifty-500", b"<html><body>Error</body></html>") == "unreadable"
    assert run_csv(e, "nifty-next-50", good.replace(b"INE", b"XXX")) == "unreadable"
    assert run_csv(e, "nifty-bank", good, status=500) == "unreadable"
    assert run_csv(e, "nifty-it", b"gone", status=404) == "missing_holiday"          # unverified slug, 404
    e2 = e
    assert run_csv(e2, "nifty-50", b"gone", status=404) in ("unreadable", "fetched")  # verified slug: see next test


def test_T5_verified_slug_404_is_unreadable(e):
    assert run_csv(e, "nifty-50", b"gone", status=404) == "unreadable"


# ================================================================== T6 transport
class _H(BaseHTTPRequestHandler):
    log: list = []

    def _answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        _H.log.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        out = b"[]"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = _answer
    do_POST = _answer

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    _H.log = []
    srv = HTTPServer(("127.0.0.1", 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()


def test_T6_backpage_url_becomes_an_honest_post_and_other_urls_stay_get(server):
    m = mod()
    t = m.NiftyTransport(allowed_schemes=("http",))
    cinfo = "{'name':'NIFTY 50','startDate':'01-Jan-2024','endDate':'31-Jan-2024','indexName':'NIFTY 50'}"
    url = f"http://127.0.0.1:{server}/BackPage/getHistoricaldatatabletoString?cinfo={quote(cinfo, safe='')}"
    r = t.get(url, headers={"User-Agent": "investos/1 (ops@example.org)", "Accept": "*/*"}, timeout=5)
    assert r.status == 200 and r.body == b"[]"
    call = _H.log[-1]
    assert call["method"] == "POST" and call["path"] == "/BackPage/getHistoricaldatatabletoString"
    assert json.loads(call["body"]) == {"cinfo": cinfo}
    assert call["headers"]["Content-Type"] == "application/json; charset=UTF-8"
    assert call["headers"]["User-Agent"] == "investos/1 (ops@example.org)"
    assert "Cookie" not in call["headers"] and "Referer" not in call["headers"]
    t.get(f"http://127.0.0.1:{server}/IndexConstituent/ind_nifty50list.csv", headers={"User-Agent": "u"}, timeout=5)
    assert _H.log[-1]["method"] == "GET" and _H.log[-1]["body"] == b""


def test_T6_plain_get_of_the_base_transport_is_unchanged(server):
    from investos.acquire.transport import UrllibTransport
    t = UrllibTransport(allowed_schemes=("http",))
    t.get(f"http://127.0.0.1:{server}/x?y=1", headers={"User-Agent": "u"}, timeout=5)
    assert _H.log[-1]["method"] == "GET" and _H.log[-1]["path"] == "/x?y=1"


# ================================================================== T7 .. T10 runs
SMALL = ["nifty-50", "nifty-bank"]


def script_hist(e, slugs, a, b, kinds=("price", "tri", "pepb"), body_days=None):
    m = mod()
    for s in slugs:
        name = m.index_by_slug(s).name
        for k in kinds:
            e.transport.set(hist_url(k, name, a, b), resp(200, hist_body(k, body_days or [b - timedelta(days=1), b])))


def run_hist(e, **extra):
    args = dict(slugs=SMALL)
    args.update(extra)
    return mod().run_history(e.cfg, now=e.now, **kw(e), **args)


def ledger_lines(e) -> list[dict]:
    p = e.ledger / "gov" / "nifty_index_history.windows.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_T7_history_stores_ledgers_and_resumes(e):
    first = date(1990, 1, 1)
    script_hist(e, SMALL, first, YESTERDAY)
    e.transport.set(hist_url("tri", "Nifty Bank", first, YESTERDAY), resp(200, b"[]"))
    res = run_hist(e)
    assert e.transport.n() == 6 and res.groups_run == 2 and res.stopped is None
    led = {l["key"]: l["status"] for l in ledger_lines(e)}
    assert led["price/nifty-50/1990-01-01_2026-12-04"] == "fetched"
    assert led["tri/nifty-bank/1990-01-01_2026-12-04"] == "empty"
    assert len(led) == 6 and len(e.raw_files()) >= 1
    assert all(l["schema"] == 1 and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", l["ts"]) for l in ledger_lines(e))
    e.fresh_transport()                                       # next day, same finished history: nothing is asked again
    e.at_ist("2026-12-06", "19:00:00")
    run_hist(e)
    assert e.transport.n() == 0 and len(ledger_lines(e)) == 6


def test_T7_max_indices(e):
    script_hist(e, SMALL, date(1990, 1, 1), YESTERDAY)
    run_hist(e, max_indices=1)
    assert {c["url"] for c in e.transport.calls} == {hist_url(k, "Nifty 50", date(1990, 1, 1), YESTERDAY)
                                                     for k in ("price", "tri", "pepb")}


@pytest.mark.planted
def test_T8_block_403_aborts_history(e):
    script_hist(e, SMALL, date(1990, 1, 1), YESTERDAY)
    e.transport.set(hist_url("price", "Nifty 50", date(1990, 1, 1), YESTERDAY), resp(403, b"Access Denied"))
    res = run_hist(e)
    assert e.transport.n() == 1 and ledger_lines(e) == [] and e.raw_files() == [] and res.stopped


@pytest.mark.planted
def test_T8_corrupt_ledger_fails_closed(e):
    m = mod()
    p = e.ledger / "gov" / "nifty_index_history.windows.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("not json\n")
    with pytest.raises(m.GovLedgerError):
        run_hist(e)
    assert e.transport.n() == 0


def script_daily(e, slugs):
    m = mod()
    a = TODAY - timedelta(days=44)
    for s in slugs:
        i = m.index_by_slug(s)
        for k in ("price", "tri", "pepb"):
            e.transport.set(hist_url(k, i.name, a, TODAY), resp(200, hist_body(k, [YESTERDAY, TODAY])))
        e.transport.set(csv_url(i.csv), resp(200, csv_body()))


def test_T9_daily_runs_then_second_run_is_free(e):
    m = mod()
    script_daily(e, SMALL)
    res = m.run_daily(e.cfg, now=e.now, **kw(e), slugs=SMALL)
    assert set(res) == {"nifty_index_history", "nifty_constituents"}
    assert e.transport.n() == 8 and res["nifty_index_history"].http_calls == 6 and res["nifty_constituents"].http_calls == 2
    e.fresh_transport()
    m.run_daily(e.cfg, now=e.now, **kw(e), slugs=SMALL)
    assert e.transport.n() == 0


def test_T10_dry_run_asks_and_writes_nothing(e):
    m = mod()
    out = m.run_daily(e.cfg, now=e.now, **kw(e), slugs=SMALL, dry_run=True)
    assert len(out["nifty_index_history"]) == 6 and len(out["nifty_constituents"]) == 2
    h = run_hist(e, dry_run=True)
    assert h.groups_run == 0 and h.todo_windows == 2 and h.todo_keys == 6 and h.http_calls == 0
    assert e.transport.n() == 0 and e.raw_files() == [] and ledger_lines(e) == []


def test_T11_market_hours_refuse_before_any_request(e):
    m = mod()
    e.at_ist("2026-12-07", "10:00:00")                         # Monday
    with pytest.raises(m.MarketHoursError):
        m.run_daily(e.cfg, now=e.now, **kw(e), slugs=SMALL)
    with pytest.raises(m.MarketHoursError):
        run_hist(e)
    with pytest.raises(m.MarketHoursError):
        m.run_smoke(e.cfg, now=e.now, **kw(e))
    assert e.transport.n() == 0
    e.at_ist("2026-12-07", "18:45:00")                         # after the close the same day is fine
    m.run_daily(e.cfg, now=e.now, **kw(e), slugs=SMALL, dry_run=True)


def test_T11_history_stops_when_the_clock_enters_market_hours(e):
    script_hist(e, SMALL, date(1990, 1, 1), YESTERDAY)
    e.at_ist("2026-12-05", "12:00:00")                         # Saturday: allowed at the start
    calls = {"n": 0}
    real = e.clock

    def clock():                                               # the second group sees Monday 09:00 IST
        calls["n"] += 1
        return real() if calls["n"] < 12 else datetime(2026, 12, 7, 3, 30, tzinfo=UTC)
    args = kw(e)
    args["clock"] = clock
    res = mod().run_history(e.cfg, now=e.now, **args, slugs=SMALL)
    assert res.groups_run <= 1 or res.stopped


def test_T11_smoke_one_request_per_source(e):
    m = mod()
    e.transport.set(hist_url("price", "Nifty 50", TODAY - timedelta(days=10), TODAY), resp(200, hist_body("price", [YESTERDAY, TODAY])))
    e.transport.set(csv_url("ind_nifty50list"), resp(200, csv_body()))
    out = m.run_smoke(e.cfg, now=e.now, **kw(e))
    assert out == {"nifty_index_history": "ok", "nifty_constituents": "ok"} and e.transport.n() == 2


def test_T11_smoke_block_means_needs_real_browser(e):
    m = mod()
    e.transport.set(hist_url("price", "Nifty 50", TODAY - timedelta(days=10), TODAY), resp(403, b"Access Denied"))
    e.transport.set(csv_url("ind_nifty50list"), resp(403, b"Access Denied"))
    out = m.run_smoke(e.cfg, now=e.now, **kw(e))
    assert out["nifty_index_history"] == "needs real browser"


# ================================================================== T12 CLI
@pytest.fixture
def cli(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    env = S1Env(tmp_path, contact="ops@example.org", interval=0.001)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    m = mod()
    monkeypatch.setattr(m.NiftyTransport, "__init__", lambda self, *a, **k: setattr(self, "accept_encoding", "identity"))
    env.gets = []
    monkeypatch.setattr(m.NiftyTransport, "get", lambda self, url, *, headers, timeout: env.gets.append(url) or resp(404, b"x", {}, url))
    env.calls = []
    monkeypatch.setattr(m, "run_daily", lambda cfg, **k: env.calls.append(("daily", k.get("dry_run"))) or {})
    monkeypatch.setattr(m, "run_history", lambda cfg, **k: env.calls.append(("history", k.get("max_indices"), k.get("dry_run"))) or None)
    monkeypatch.setattr(m, "run_smoke", lambda cfg, **k: env.calls.append(("smoke",)) or {})
    return env


def cmd(*a):
    from investos.cli import main
    return main(["collect", "niftyindices", *a])


def test_T12_cli_defaults_and_flags(cli):
    assert cmd() == 0 and cli.calls[-1] == ("daily", False)
    assert cmd("--daily", "--dry-run") == 0 and cli.calls[-1] == ("daily", True)
    assert cmd("--history") == 0 and cli.calls[-1] == ("history", 10, False)
    assert cmd("--history", "--max-indices", "3", "--dry-run") == 0 and cli.calls[-1] == ("history", 3, True)
    assert cmd("--smoke") == 0 and cli.calls[-1] == ("smoke",)


@pytest.mark.planted
@pytest.mark.parametrize("args", [("--bogus",), ("--daily", "--history"), ("--smoke", "--history"), ("--max-indices", "3"),
                                  ("--history", "--max-indices", "x"), ("--history", "--max-indices", "0")])
def test_T12_cli_usage_errors_exit_2(cli, args):
    assert cmd(*args) == 2 and cli.calls == [] and cli.gets == []


def test_T12_cli_market_hours_exit_0(cli, monkeypatch):
    m = mod()

    def boom(cfg, **k):
        raise m.MarketHoursError("market hours")
    monkeypatch.setattr(m, "run_daily", boom)
    assert cmd() == 0


def test_T12_cli_refuses_placeholder_contact(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    assert cmd() == 1


# ================================================================== T13 .. T18 static
def test_T13_registry():
    from investos.acquire.registry import adapters, waived_adapters
    names = {c.source for c in adapters()}
    assert {"nifty_index_history", "nifty_constituents"} <= names
    assert not [s for s, _ in waived_adapters() if s.startswith("nifty_")]


def test_T14_example_config():
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in ("nifty_index_history", "nifty_constituents"):
        assert f"# [collect.access.{s}]" in raw, s
    assert t["rate_limits"]["hosts"]["www.niftyindices.com"] >= 2.5
    assert t["rate_limits"]["hosts"]["liveindexsa.niftyindices.com"] >= 2.5
    assert "access" not in t.get("collect", {}) or not any(s.startswith("nifty_") for s in t["collect"]["access"])
    from investos.core.config import load_config
    load_config(EXAMPLE_TOML, repo_root=REPO, env=dict(os.environ))


def test_T15_plist_example():
    raw = PLIST.read_text()
    d = plistlib.loads(raw.encode())
    assert d["Label"] == "com.investos.niftyindices"
    assert d["ProgramArguments"][-3:] == ["collect", "niftyindices", "--daily"]
    s = d["StartCalendarInterval"]
    assert (s["Hour"], s["Minute"]) >= (17, 0) or (s["Hour"], s["Minute"]) < (8, 30)
    assert (s["Hour"], s["Minute"]) >= (16, 30)
    assert {"INVESTOS_ROOT", "INVESTOS_CONFIG"} <= set(d["EnvironmentVariables"])
    for c in re.findall(r"<!--(.*?)-->", raw, re.S):
        assert "--" not in c


def test_T16_installer():
    text = INSTALLER.read_text()
    assert text.startswith("#!/bin/bash") and os.access(INSTALLER, os.X_OK)
    for needle in ("launchctl bootstrap", "plutil -lint", "collect niftyindices --smoke", "com.investos.niftyindices",
                   "INVESTOS_ROOT", "INVESTOS_CONFIG", "StartCalendarInterval", ".state"):
        assert needle in text, needle
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True).returncode == 0


def test_T17_no_parser_library_and_no_cookie_code():
    src = SRC.read_text()
    for banned in ("import csv", "import xml", "html.parser", "bs4", "lxml", "openpyxl", "pandas", "http.cookiejar", "Cookie"):
        assert banned not in src, banned


def test_T18_request_estimate():
    m = mod()
    assert m.estimate_history_requests() == 3 * len(m.INDICES)

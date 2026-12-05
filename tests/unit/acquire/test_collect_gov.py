"""S1-T11: government / industry adapters (spec collect_gov). investos imports happen inside functions so each test
fails individually while src/investos/acquire/gov.py is absent. Fake transport and clocks; no network."""
from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from _collector_helpers import resp
from _s1_helpers import HOSTNAME, S1Env

REPO = Path(__file__).resolve().parents[3]
GOV_SRC = REPO / "src" / "investos" / "acquire" / "gov.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
PLIST_DAILY = REPO / "ops" / "launchd" / "com.investos.gov.plist.example"
PLIST_HIST = REPO / "ops" / "launchd" / "com.investos.gov-history.plist.example"
INSTALLER = REPO / "ops" / "install_gov_job.command"
UTC = timezone.utc
NOW = datetime(2026, 12, 5, 4, 47, tzinfo=UTC)        # 10:17 IST, Sat 5 Dec 2026
TODAY = "2026-12-05"
SOURCES = ["amfi_navall", "amfi_navhist", "nsdl_fpi", "rbi_rates", "sebi_orders"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"]

NAVALL = "https://portal.amfiindia.com/spages/NAVAll.txt"
HIST = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx"
NSDL_LATEST = "https://www.fpi.nsdl.co.in/Reports/Latest.aspx"
NSDL_MONTHLY = "https://www.fpi.nsdl.co.in/web/Reports/Monthly.aspx"
RBI_HOME = "https://www.rbi.org.in/home.aspx"
RBI_NSDP = "https://www.rbi.org.in/scripts/BS_NSDPDisplay.aspx?param=4"
SEBI = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid={n}"
SEBI_SMID = {"ao": 6, "chair_members": 2, "settlement_board": 3, "ed_cgm": 133}


def dmy(d: date) -> str:
    return f"{d.day:02d}-{MON[d.month - 1]}-{d.year}"


def hist_url(mf: int, a: date, b: date) -> str:
    return f"{HIST}?mf={mf}&frmdt={dmy(a)}&todt={dmy(b)}"


# ------------------------------------------------------------------ bodies
def navall_body(d="04-Dec-2026", rows=1200, header=True) -> bytes:
    h = "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date\r\n"
    out = [h if header else "Scheme Code;Foo\r\n", " ", "Open Ended Schemes(Equity)", " ", "Axis Mutual Fund", " "]
    out += [f"{100000 + i};INF846K01WO1;-;Axis Fund {i};Direct Plan;Growth Option;31.6725;{d}" for i in range(rows)]
    return ("\r\n".join(out) + "\r\n").encode()


def hist_body(a: date, b: date, dates=None) -> bytes:
    h = "Scheme Code;NAV Name;Plan;Option;ISIN Div Payout/ISIN Growth;ISIN Div Reinvestment;Net Asset Value;Date\r\n"
    ds = dates or [a, b]
    out = [h, "", "Open Ended Schemes ( Equity Scheme - Multi Cap Fund )", "", "", "Aditya Birla Sun Life Mutual Fund", ""]
    out += [f"148921;ABSL Multi-Cap Fund-Direct Growth;Direct Plan;GROWTH;INF209KB1Y49;;21.20;{dmy(d)}" for d in ds]
    return ("\r\n".join(out) + "\r\n").encode()


FORM_PAGE = (b"\r\n\r\n<!DOCTYPE html PUBLIC \"-//W3C//DTD XHTML 1.0 Frameset//EN\">\r\n<html><head><title>\r\n\tView/Download "
             b"NAV History\r\n</title></head><body><select name=\"ctl00$amfiHomeContent$cmbMutualFund\" "
             b"id=\"ctl00_amfiHomeContent_cmbMutualFund\"></select></body></html>")


def nsdl_body(kind="latest", dates=("04-Dec-2026",)) -> bytes:
    title = ("Daily Trends in FPI Investments on " if kind == "latest" else "FPI Investments on ") + dates[-1]
    rows = "".join(f"<tr><td>{d}</td><td>Equity</td></tr>" for d in dates)
    return (f"<html><body>FPI Investments {title} Reporting Date Debt/Equity<table>{rows}</table></body></html>").encode()


def rbi_home_body(day="December 04, 2026") -> bytes:
    return (f"<html><body>1. Current Rates Policy Rate Policy Repo Rate : 6.00% Exchange Rates INR / 1 USD : 93.0431 "
            f"(As at 1.00pm of {day}) (Source : FBIL)</body></html>").encode()


RBI_NSDP_BODY = b"<html><body>Rates Policy Repo Rate 5.50 91-Day Treasury Bill (Primary) Yield 5.88</body></html>"


def sebi_body(dates=("Dec 01, 2026", "Nov 30, 2026"), total="12029") -> bytes:
    rows = "".join(f'<tr><td>{d}</td><td><a href="https://www.sebi.gov.in/enforcement/orders/dec-2026/x_{i}.html" '
                   f'title="t">Adjudication Order in the matter of X{i}</a></td></tr>' for i, d in enumerate(dates))
    return (f"<html><body><table><tr><th>Date</th><th>Title</th></tr>{rows}</table>"
            f"1 to {len(dates)} of {total} records</body></html>").encode()


def script_daily(e: S1Env, iso_week: str | None = None) -> dict[str, str]:
    """Script good bodies for every daily URL; return {key: url}."""
    wk = date.fromisoformat(TODAY).isocalendar()
    urls = {f"navall/{TODAY}": NAVALL, f"latest/{TODAY}": NSDL_LATEST, f"monthly/{TODAY}": NSDL_MONTHLY,
            f"home/{TODAY}": RBI_HOME, f"nsdp/{wk[0]}-W{wk[1]:02d}": RBI_NSDP}
    e.transport.set(NAVALL, resp(200, navall_body()))
    e.transport.set(NSDL_LATEST, resp(200, nsdl_body()))
    e.transport.set(NSDL_MONTHLY, resp(200, nsdl_body("monthly", ("01-Dec-2026", "04-Dec-2026"))))
    e.transport.set(RBI_HOME, resp(200, rbi_home_body()))
    e.transport.set(RBI_NSDP, resp(200, RBI_NSDP_BODY))
    for name, n in SEBI_SMID.items():
        e.transport.set(SEBI.format(n=n), resp(200, sebi_body()))
        urls[f"{name}/{TODAY}"] = SEBI.format(n=n)
    return urls


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, hosts={"portal.amfiindia.com": 1.0, "www.fpi.nsdl.co.in": 1.0, "www.rbi.org.in": 1.0,
                                 "www.sebi.gov.in": 1.0})
    env.now = NOW
    return env


def kw(e: S1Env) -> dict:
    return dict(transport=e.transport, manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper,
                wall_clock=e.wall, hostname=lambda: HOSTNAME)


def collector(e: S1Env, cls_name: str, **extra):
    from investos.acquire import gov
    cls = getattr(gov, cls_name)
    return e.make(cls, **extra)


def run_one(e, cls_name, key, body, status=200, **extra):
    """Make the collector, script its URL, run, return (result, collector)."""
    from investos.acquire.base import RunRange
    # Orchestrator fix 5 Dec: script one key only for multi-key sources
    c = collector(e, cls_name, only_keys=[key], **extra) if "windows" not in extra else collector(e, cls_name, **extra)
    e.transport.set(c.url(key), resp(status, body))
    r = c.run(RunRange(date.fromisoformat(TODAY), date.fromisoformat(TODAY)))
    return r, c


def outcome(r, key) -> str:
    return r.outcomes[key].value


# ================================================================== A1 identity, A2 urls and keys
@pytest.mark.parametrize("cls_name,source", [("AmfiNavAllCollector", "amfi_navall"),
                                              ("AmfiNavHistoryCollector", "amfi_navhist"),
                                              ("NsdlFpiCollector", "nsdl_fpi"), ("RbiRatesCollector", "rbi_rates"),
                                              ("SebiOrdersCollector", "sebi_orders")])
def test_A1_identity(cls_name, source):
    from investos.acquire import gov
    from investos.acquire.base import AccessMode
    cls = getattr(gov, cls_name)
    assert cls.source == source and cls.source_version == f"{source.replace('_', '-')}-v1"
    assert cls.access_mode is AccessMode.HONEST and cls.date_keyed is False and cls.date_check_waiver is None
    assert cls.archive is False and cls.page_limit is None and dict(cls.extra_headers) == {}


def test_A2_urls_and_keys(e):
    from investos.acquire.base import RunRange
    rr = RunRange(date(2026, 12, 5), date(2026, 12, 5))
    wk = date(2026, 12, 5).isocalendar()
    a = collector(e, "AmfiNavAllCollector")
    assert list(a.keys(rr)) == [f"navall/{TODAY}"] and a.url(f"navall/{TODAY}") == NAVALL
    n = collector(e, "NsdlFpiCollector")
    assert list(n.keys(rr)) == [f"latest/{TODAY}", f"monthly/{TODAY}"]
    assert n.url(f"latest/{TODAY}") == NSDL_LATEST and n.url(f"monthly/{TODAY}") == NSDL_MONTHLY
    r = collector(e, "RbiRatesCollector")
    assert list(r.keys(rr)) == [f"home/{TODAY}", f"nsdp/{wk[0]}-W{wk[1]:02d}"]
    assert r.url(f"home/{TODAY}") == RBI_HOME and r.url(f"nsdp/{wk[0]}-W{wk[1]:02d}") == RBI_NSDP
    s = collector(e, "SebiOrdersCollector")
    assert list(s.keys(rr)) == [f"{k}/{TODAY}" for k in SEBI_SMID]
    for k, n_ in SEBI_SMID.items():
        assert s.url(f"{k}/{TODAY}") == SEBI.format(n=n_)


# ================================================================== A3 NAVAll
def test_A3_navall_good_is_stored_byte_exact(e):
    body = navall_body()
    r, _ = run_one(e, "AmfiNavAllCollector", f"navall/{TODAY}", body)
    assert outcome(r, f"navall/{TODAY}") == "fetched" and r.status == "complete"
    raws = e.raw_files()
    assert len(raws) == 1 and raws[0].read_bytes() == body


@pytest.mark.planted
@pytest.mark.parametrize("body,status,why", [
    (navall_body(header=False), 200, "header"),
    (navall_body(d="01-Nov-2026"), 200, "stale"),
    (navall_body(rows=5), 200, "rows"),
    (b"<html>Access Denied</html>", 200, "html"),
    (navall_body(), 404, "404"),
])
def test_A3_navall_bad_is_unreadable_and_not_stored(e, body, status, why):
    r, _ = run_one(e, "AmfiNavAllCollector", f"navall/{TODAY}", body, status)
    assert outcome(r, f"navall/{TODAY}") == "unreadable", why
    assert e.raw_files() == [] and e.manifest_lines() == []


# ================================================================== A4 history
W0 = date(2026, 6, 1)
W0_END = W0 + timedelta(days=89)


def test_A4_history_good_empty_and_bad(e):
    key = f"3/{W0.isoformat()}_{W0_END.isoformat()}"
    from investos.acquire import gov
    w = gov.HistWindow(3, W0, W0_END)
    assert w.key == key
    r, c = run_one(e, "AmfiNavHistoryCollector", key, hist_body(W0, W0_END), windows=[w])
    assert c.url(key) == hist_url(3, W0, W0_END)
    assert outcome(r, key) == "fetched" and len(e.raw_files()) == 1


@pytest.mark.planted
@pytest.mark.parametrize("body,expect", [
    (hist_body(W0, W0_END, dates=[W0, W0_END + timedelta(days=1)]), "unreadable"),     # a row outside the window
    (hist_body(W0, W0_END, dates=[W0 - timedelta(days=1)]), "unreadable"),
    (FORM_PAGE, "missing_holiday"),                                                       # AMFI answers an empty window with its form page
    (b"<html><body>Server Error</body></html>", "unreadable"),
    (b"", "unreadable"),
])
def test_A4_history_bad_bodies(e, body, expect):
    from investos.acquire import gov
    w = gov.HistWindow(85, W0, W0_END)
    r, _ = run_one(e, "AmfiNavHistoryCollector", w.key, body, windows=[w])
    assert outcome(r, w.key) == expect
    assert e.raw_files() == [] and e.manifest_lines() == []


# ================================================================== A5 to A7 the other sources
def test_A5_nsdl_good_and_bad(e):
    r, _ = run_one(e, "NsdlFpiCollector", f"latest/{TODAY}", nsdl_body())
    assert outcome(r, f"latest/{TODAY}") == "fetched"


@pytest.mark.planted
@pytest.mark.parametrize("body,key", [
    (b"<html>Request Rejected</html>", f"latest/{TODAY}"),
    (nsdl_body(dates=("01-Jan-2020",)), f"latest/{TODAY}"),            # date far outside the window around the run day
    (b"<html>FPI Investments but no dates at all</html>", f"monthly/{TODAY}"),
])
def test_A5_nsdl_bad(e, body, key):
    r, c = run_one(e, "NsdlFpiCollector", key, body)
    assert outcome(r, key) == "unreadable" and e.raw_files() == []


def test_A6_rbi_good(e):
    wk = date(2026, 12, 5).isocalendar()
    from investos.acquire.base import RunRange
    c = collector(e, "RbiRatesCollector")
    e.transport.set(RBI_HOME, resp(200, rbi_home_body()))
    e.transport.set(RBI_NSDP, resp(200, RBI_NSDP_BODY))
    r = c.run(RunRange(date(2026, 12, 5), date(2026, 12, 5)))
    assert {k: v.value for k, v in r.outcomes.items()} == {f"home/{TODAY}": "fetched",
                                                           f"nsdp/{wk[0]}-W{wk[1]:02d}": "fetched"}


@pytest.mark.planted
@pytest.mark.parametrize("body,key", [
    (rbi_home_body("October 01, 2026"), f"home/{TODAY}"),
    (b"<html>Policy Repo Rate only</html>", f"home/{TODAY}"),
    (b"<html>Access Denied</html>", "nsdp/2026-W49"),
])
def test_A6_rbi_bad(e, body, key):
    r, _ = run_one(e, "RbiRatesCollector", key, body)
    assert outcome(r, key) == "unreadable" and e.raw_files() == []


def test_A7_sebi_good_and_bad(e):
    key = f"ao/{TODAY}"
    r, _ = run_one(e, "SebiOrdersCollector", key, sebi_body())
    assert outcome(r, key) == "fetched"


@pytest.mark.planted
@pytest.mark.parametrize("body", [b"Invalid Method\r\n\r\n", sebi_body(dates=("Dec 01, 2020",)),
                                  b"<html><table></table>1 to 25 of 3 records</html>", sebi_body(dates=("Dec 30, 2026",))])
def test_A7_sebi_bad(e, body):
    key = f"ao/{TODAY}"
    r, _ = run_one(e, "SebiOrdersCollector", key, body)
    assert outcome(r, key) == "unreadable" and e.raw_files() == []


# ================================================================== A8 honest headers
def test_A8_honest_headers(e):
    run_one(e, "AmfiNavAllCollector", f"navall/{TODAY}", navall_body())
    h = e.transport.calls[0]["headers"]
    assert set(h) == {"User-Agent", "Accept-Encoding"}
    assert re.fullmatch(r"InvestOS/\S+ \(personal research; test@example\.invalid\)", h["User-Agent"])


# ================================================================== A9 / A10 grid and table
def test_A9_window_grid():
    from investos.acquire import gov
    ws = gov.history_windows(date(2026, 12, 5))
    assert ws[0] == (date(2006, 4, 1), date(2006, 6, 29))
    assert all((b - a).days == 89 for a, b in ws)
    assert all(ws[i + 1][0] == ws[i][1] + timedelta(days=1) for i in range(len(ws) - 1))
    assert ws[-1][1] <= date(2026, 12, 4) < ws[-1][1] + timedelta(days=90)
    assert len(ws) == ((date(2026, 12, 4) - date(2006, 4, 1)).days + 1) // 90
    assert gov.history_windows(date(2006, 4, 1)) == []                         # nothing is complete yet
    assert gov.history_windows(date(2026, 12, 5), first=date(2026, 6, 1)) == [(W0, W0_END), (W0_END + timedelta(days=1), W0_END + timedelta(days=90))]


def test_A10_mf_table():
    from investos.acquire import gov
    ids = [i for i, _ in gov.AMFI_MF_IDS]
    assert len(ids) == 84 and len(set(ids)) == 84 and all(isinstance(i, int) and i > 0 for i in ids)
    assert {3, 62, 85, 77, 29} <= set(ids)


# ================================================================== A11 .. A14 history runs
MFS = (3, 85)


def hist_script(e, windows, empty_for=()):
    for a, b in windows:
        for mf in MFS:
            body = FORM_PAGE if (mf, a) in empty_for else hist_body(a, b)
            e.transport.set(hist_url(mf, a, b), resp(200, body))


W1 = (W0, W0_END)
W2 = (W0_END + timedelta(days=1), W0_END + timedelta(days=90))


def run_hist(e, **extra):
    from investos.acquire import gov
    args = dict(first=W0, mf_ids=MFS)
    args.update(extra)
    return gov.run_history(e.cfg, now=e.now, **kw(e), **args)


def ledger_lines(e) -> list[dict]:
    p = e.ledger / "gov" / "amfi_navhist.windows.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_A11_history_stores_ledgers_and_resumes(e):
    hist_script(e, [W1, W2], empty_for={(85, W1[0])})
    res = run_hist(e)
    assert e.transport.n() == 4
    led = {l["key"]: l["status"] for l in ledger_lines(e)}
    assert led[f"3/{W1[0].isoformat()}_{W1[1].isoformat()}"] == "fetched"
    assert led[f"85/{W1[0].isoformat()}_{W1[1].isoformat()}"] == "empty"
    assert len(led) == 4 and len(e.raw_files()) == 2                      # the empty window stored nothing; identical bodies are stored once (content-addressed)
    assert all(l["schema"] == 1 and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", l["ts"]) for l in ledger_lines(e))
    e.fresh_transport()                                                    # re-run: nothing to do, no request at all
    run_hist(e)
    assert e.transport.n() == 0 and len(ledger_lines(e)) == 4 and res is not None


@pytest.mark.planted
def test_A12_block_aborts_history_and_later_windows_are_untouched(e):
    hist_script(e, [W1, W2])
    e.transport.set(hist_url(3, *W1), resp(403, b"Forbidden"))
    run_hist(e)
    assert e.transport.n() == 1                                           # first request blocked: nothing else asked
    assert ledger_lines(e) == [] and e.raw_files() == []


def test_A13_max_windows(e):
    hist_script(e, [W1, W2])
    run_hist(e, max_windows=1)
    urls = {c["url"] for c in e.transport.calls}
    assert urls == {hist_url(mf, *W1) for mf in MFS}
    assert len(ledger_lines(e)) == 2


@pytest.mark.planted
def test_A14_corrupt_ledger_fails_closed(e):
    from investos.acquire import gov
    p = e.ledger / "gov" / "amfi_navhist.windows.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("not json\n")
    hist_script(e, [W1, W2])
    with pytest.raises(gov.GovLedgerError):
        run_hist(e)
    assert e.transport.n() == 0


def test_A14_unreadable_window_is_not_ledgered_and_is_retried(e):
    hist_script(e, [W1, W2])                                              # Orchestrator fix 5 Dec: the run covers W2 too
    e.transport.set(hist_url(85, *W1), resp(200, b"<html>Server Error</html>"))
    run_hist(e)
    keys = {l["key"] for l in ledger_lines(e)}
    assert f"85/{W1[0].isoformat()}_{W1[1].isoformat()}" not in keys and f"3/{W1[0].isoformat()}_{W1[1].isoformat()}" in keys
    e.fresh_transport()
    e.transport.set(hist_url(85, *W1), resp(200, hist_body(*W1)))
    run_hist(e)
    assert e.transport.n() == 1 and e.transport.calls[0]["url"] == hist_url(85, *W1)   # only the failed key is asked again


# ================================================================== A15 / A16 daily
def test_A15_daily_runs_all_sources_then_zero_calls(e):
    from investos.acquire import gov
    urls = script_daily(e)
    out = gov.run_daily(e.cfg, now=e.now, **kw(e))
    assert set(out) == {"amfi_navall", "nsdl_fpi", "rbi_rates", "sebi_orders"}      # history is not a daily source
    assert {c["url"] for c in e.transport.calls} == set(urls.values())
    assert all(r.status == "complete" for r in out.values())
    e.fresh_transport()
    out2 = gov.run_daily(e.cfg, now=e.now, **kw(e))
    assert e.transport.n() == 0 and all(r.status == "complete" for r in out2.values())


def test_A15_daily_source_filter(e):
    from investos.acquire import gov
    script_daily(e)
    out = gov.run_daily(e.cfg, now=e.now, sources=["rbi_rates"], **kw(e))
    assert set(out) == {"rbi_rates"} and {c["url"] for c in e.transport.calls} == {RBI_HOME, RBI_NSDP}
    with pytest.raises(ValueError):
        gov.run_daily(e.cfg, now=e.now, sources=["nope"], **kw(e))


def test_A16_dry_run_makes_no_request_and_no_file(e):
    from investos.acquire import gov
    plan = gov.run_daily(e.cfg, now=e.now, dry_run=True, **kw(e))
    assert plan["amfi_navall"] == [f"navall/{TODAY}"] and plan["nsdl_fpi"] == [f"latest/{TODAY}", f"monthly/{TODAY}"]
    assert e.transport.n() == 0 and e.raw_files() == [] and not (e.ledger / "gov").exists()


def test_A16_smoke_is_one_request_per_source_and_classifies_blocks(e):
    from investos.acquire import gov
    script_daily(e)
    last = gov.history_windows(date(2026, 12, 5))[-1]
    e.transport.set(hist_url(3, *last), resp(200, hist_body(*last)))
    e.transport.set(RBI_HOME, resp(403, b"Access Denied"))
    out = gov.run_smoke(e.cfg, now=e.now, **kw(e))
    assert out["rbi_rates"] == "needs real browser"
    assert out["amfi_navall"] == out["amfi_navhist"] == out["nsdl_fpi"] == out["sebi_orders"] == "ok"
    assert set(out) == set(SOURCES)
    per_url = {}
    for c in e.transport.calls:
        per_url[c["url"]] = per_url.get(c["url"], 0) + 1
    assert max(per_url.values()) == 1 and e.transport.n() == 5


# ================================================================== A17 CLI
@pytest.fixture
def cli(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    env = S1Env(tmp_path, contact="ops@example.org", interval=0.001)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    from investos.acquire import transport as tr
    monkeypatch.setattr(tr.UrllibTransport, "__init__", lambda self, *a, **k: setattr(self, "accept_encoding", "identity"))
    env.gets = []

    def fake_get(self, url, *, headers, timeout):
        env.gets.append(url)
        return resp(404, b"nope", {}, url)
    monkeypatch.setattr(tr.UrllibTransport, "get", fake_get)
    env.calls = []
    from investos.acquire import gov
    monkeypatch.setattr(gov, "run_daily", lambda cfg, **k: env.calls.append(("daily", k.get("sources"), k.get("dry_run"))) or {})
    monkeypatch.setattr(gov, "run_history", lambda cfg, **k: env.calls.append(("history", k.get("max_windows"), k.get("dry_run"))) or None)
    return env


def cmd(*a):
    from investos.cli import main
    return main(["collect", "gov", *a])


def test_A17_cli_defaults_to_daily_and_passes_flags(cli):
    assert cmd() == 0 and cli.calls[-1] == ("daily", None, False)
    assert cmd("--source", "rbi_rates", "--dry-run") == 0 and cli.calls[-1] == ("daily", ["rbi_rates"], True)
    assert cmd("--history", "--max-windows", "3") == 0 and cli.calls[-1] == ("history", 3, False)
    assert cmd("--history", "--source", "amfi_navhist") == 0


@pytest.mark.planted
@pytest.mark.parametrize("args", [("--bogus",), ("--daily", "--history"), ("--source", "nope"),
                                  ("--history", "--source", "nsdl_fpi"), ("--source",), ("--max-windows", "x")])
def test_A17_cli_usage_errors_exit_2_and_do_nothing(cli, args):
    assert cmd(*args) == 2 and cli.calls == [] and cli.gets == []


def test_A17_cli_refuses_placeholder_contact(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path)                                                    # contact test@example.invalid
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    assert cmd() == 1


# ================================================================== A18 .. A22 static
def test_A18_registry_lists_the_gov_adapters():
    from investos.acquire.registry import adapters, waived_adapters
    names = {c.source for c in adapters()}
    assert set(SOURCES) <= names and not [s for s, _ in waived_adapters() if s in SOURCES]


def test_A19_example_config_has_gov_blocks():
    # Orchestrator fix 5 Dec: existing hygiene tests require [collect.access.*] blocks in the example to be comments;
    # the gov blocks are documented as comments and the two host intervals are live.
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in SOURCES:
        assert f"# [collect.access.{s}]" in raw, s
    assert "collect" not in t or "access" not in t.get("collect", {}) or not any(s in t["collect"]["access"] for s in SOURCES)
    assert t["rate_limits"]["hosts"]["portal.amfiindia.com"] >= 1.0
    assert t["rate_limits"]["hosts"]["www.fpi.nsdl.co.in"] >= 1.0
    from investos.core.config import load_config
    load_config(EXAMPLE_TOML, repo_root=REPO, env=dict(os.environ))  # keep git config (safe.directory) for non-root runs   # the example still loads (git on PATH)


def test_A20_plist_examples():
    d = plistlib.loads(PLIST_DAILY.read_bytes())
    assert d["Label"] == "com.investos.gov" and d["ProgramArguments"][-3:] == ["collect", "gov", "--daily"]
    assert d["StartCalendarInterval"] == {"Hour": 10, "Minute": 17}
    h = plistlib.loads(PLIST_HIST.read_bytes())
    assert h["Label"] == "com.investos.gov-history" and h["ProgramArguments"][-3:] == ["collect", "gov", "--history"]
    assert h["StartInterval"] == 3600 and h["RunAtLoad"] is True


def test_A21_installer_template():
    text = INSTALLER.read_text()
    assert text.startswith("#!/bin/bash") and os.access(INSTALLER, os.X_OK)
    for needle in ("launchctl bootstrap", "collect gov --smoke", "investos check", "com.investos.gov-history",
                   "StartCalendarInterval", ".state"):
        assert needle in text, needle
    assert subprocess.run(["bash", "-n", str(INSTALLER)], capture_output=True).returncode == 0


def test_A22_gov_module_uses_no_parser_library():
    src = GOV_SRC.read_text()
    for banned in ("import csv", "import xml", "html.parser", "bs4", "lxml", "openpyxl", "pandas"):
        assert banned not in src, banned

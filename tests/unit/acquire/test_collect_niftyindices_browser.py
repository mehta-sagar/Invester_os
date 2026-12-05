"""S1-T15B: niftyindices.com through the real Chrome route (decision 0002a). POST in the in-page fetch is ADDITIVE:
the GET function is pinned byte for byte here. Fake Playwright (PWWorld) and fake clocks; no internet, no browser."""
from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from _browser_helpers import FakeReaper, PWWorld, page_result
from _s1_helpers import S1Env

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "niftyindices.py"
BROWSER_PY = REPO / "src" / "investos" / "acquire" / "browser.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
PLIST = REPO / "ops" / "launchd" / "com.investos.niftyindices.plist.example"
INSTALLER = REPO / "ops" / "install_niftyindices.command"
UTC = timezone.utc
NOW = datetime(2026, 12, 5, 13, 17, tzinfo=UTC)          # Saturday 18:47 IST
MONDAY_10 = datetime(2026, 12, 7, 4, 30, tzinfo=UTC)     # Monday 10:00 IST
BASE = "https://www.niftyindices.com"
ANCHOR = BASE + "/reports/historical-data"
HOSTS = {"www.niftyindices.com": 2.5}
ACCESS = {"nifty_index_history": {"mode": "real_browser", "daily_cap": 400},
          "nifty_constituents": {"mode": "real_browser", "daily_cap": 120}}
FETCH_JS_SHA256 = "b231762234b1f0515e6b1cd3ac4f3df0e329548ef480c8673010f633ec02bda8"   # _FETCH_JS of main before S1-T15B
CINFO = "{'name':'NIFTY 50','startDate':'01-Jan-2024','endDate':'31-Jan-2024','indexName':'NIFTY 50'}"
HURL = f"{BASE}/BackPage/getHistoricaldatatabletoString"
LOGICAL = f"{HURL}?cinfo={quote(CINFO, safe='')}"
CSV = f"{BASE}/IndexConstituent/ind_nifty50list.csv"
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def mod():
    from investos.acquire import niftyindices
    return niftyindices


class Rig:
    def __init__(self, tmp):
        self.e = S1Env(tmp, hosts=HOSTS, access=ACCESS)
        self.e.now = NOW
        self.log: list = []
        self.w = PWWorld(self.log)
        self.reaper = FakeReaper(self.log)

    def kw(self) -> dict:
        e = self.e
        return dict(driver=self.w.driver(), reaper=self.reaper, clock=e.clock, monotonic=e.mono, wall_clock=e.wall,
                    sleeper=e.sleeper)

    def nifty(self):
        return mod().NiftyBrowserTransport(self.e.cfg, **self.kw())

    def plain(self, **extra):
        from investos.acquire.browser import RealBrowserTransport
        return RealBrowserTransport(self.e.cfg, allowed_hosts=frozenset({"www.niftyindices.com"}), **self.kw(), **extra)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# ================================================================== B1 GET path unchanged
def test_B1_get_js_is_byte_for_byte_the_old_one():
    from investos.acquire import browser
    assert hashlib.sha256(browser._FETCH_JS.encode()).hexdigest() == FETCH_JS_SHA256


def test_B1_get_evaluate_arguments_unchanged(rig):
    with rig.plain() as t:
        t.fetch(CSV)
    ev = [x for x in rig.w.evaluates if "fetch(" in x[0]]
    assert len(ev) == 1
    js, arg = ev[0]
    from investos.acquire import browser
    assert js == browser._FETCH_JS
    assert set(arg) == {"url", "timeoutMs", "maxBytes"} and arg["url"] == CSV
    assert "POST" not in js and "body" not in js.replace("buf", "")


def test_B1_protocol_and_get_method_signature_unchanged():
    import inspect
    from investos.acquire import browser
    assert list(inspect.signature(browser.RealBrowserTransport.fetch).parameters) == ["self", "url"]
    assert list(inspect.signature(browser._PlaywrightSession.fetch).parameters) == ["self", "url", "timeout_s", "max_bytes"]
    assert list(inspect.signature(browser.BrowserSession.fetch).parameters) == ["self", "url", "timeout_s", "max_bytes"]


# ================================================================== B2 POST in the page
def test_B2_post_js_shape(rig):
    body = json.dumps({"cinfo": CINFO}, separators=(",", ":"))
    rig.w.handler = lambda url, arg: page_result(b"[]", url=url, headers={"Content-Type": "text/html"})
    with rig.plain() as t:
        r = t.post_json(HURL, body)
    assert r.status == 200 and r.body == b"[]"
    ev = [x for x in rig.w.evaluates if "fetch(" in x[0]]
    assert len(ev) == 1
    js, arg = ev[0]
    assert set(arg) == {"url", "body", "timeoutMs", "maxBytes"} and arg["url"] == HURL and arg["body"] == body
    assert len(re.findall(r"\bfetch\(", js)) == 1
    init = re.search(r"\bfetch\(\s*[^,()]+?\s*,\s*\{(?P<i>.*?)\}\s*\)", js, re.S)
    assert init
    text = init.group("i")
    assert re.search(r"method\s*:\s*[\"']POST[\"']", text)
    assert re.search(r"[\"']Content-Type[\"']\s*:\s*[\"']application/json; charset=UTF-8[\"']", text)
    assert re.search(r"body\s*:\s*a\.body", text)
    assert re.search(r"redirect\s*:\s*[\"']manual[\"']", text) and re.search(r"cache\s*:\s*[\"']no-store[\"']", text)
    assert len(re.findall(r"Content-Type", text, re.I)) == 1            # no other header
    for bad in (r"\bcredentials\b", r"\breferrer", r"\bmode\b", r"XMLHttpRequest", r"document\.cookie", r"\beval\b",
                r"navigator", r"setRequestHeader", r"X-Requested-With"):
        assert not re.search(bad, js), bad
    assert HURL not in js and CINFO not in js                            # data travels as the argument


def test_B2_post_rejects_host_outside_allowed_and_non_https(rig):
    with rig.plain() as t:
        with pytest.raises(ValueError):
            t.post_json("https://www.nseindia.com/api/x", "{}")
        with pytest.raises(ValueError):
            t.post_json("http://www.niftyindices.com/BackPage/x", "{}")


def test_B2_post_shares_anchor_limiter_and_error_mapping(rig):
    from investos.acquire.base import TransportError
    rig.w.handler = lambda url, arg: page_result(b"", url=url, kind="error", status=0, error="timeout")
    with rig.plain() as t:
        t.set_anchor(ANCHOR)
        with pytest.raises(TransportError, match="timeout"):
            t.post_json(HURL, "{}")
    assert rig.w.gotos and rig.w.gotos[0][0] == ANCHOR                  # anchored before the POST


# ================================================================== B3 NiftyBrowserTransport
def test_B3_constants_and_own_profile(rig):
    m = mod()
    assert m.ANCHOR_URL == ANCHOR and m.PROFILE_NAME == "chrome-profile-niftyindices"
    others = {"chrome-profile", "chrome-profile-backfill", "chrome-profile-backfill-bse", "chrome-profile-recorders"}
    assert m.PROFILE_NAME not in others
    t = rig.nifty()
    with t:
        t.fetch(CSV)
    state = rig.e.ledger / ".state"
    assert (state / "chrome-profile-niftyindices").is_dir() and (state / "chrome-profile-niftyindices.lock").exists()
    assert not (state / "chrome-profile").exists()


def test_B3_backpage_url_becomes_post_from_the_anchor_page(rig):
    rig.w.handler = lambda url, arg: page_result(b"[]", url=url, headers={"Content-Type": "text/html"})
    with rig.nifty() as t:
        r = t.fetch(LOGICAL)
    assert rig.w.gotos[0][0] == ANCHOR                                   # the site's own historical-data page
    ev = [x for x in rig.w.evaluates if "fetch(" in x[0]]
    js, arg = ev[0]
    assert arg["url"] == HURL and json.loads(arg["body"]) == {"cinfo": CINFO}
    assert arg["body"] == json.dumps({"cinfo": CINFO}, separators=(",", ":"))
    assert r.final_url == LOGICAL and r.status == 200 and r.body == b"[]"      # logical URL kept for manifest and ledger
    assert re.search(r"method\s*:\s*[\"']POST", js)


def test_B3_other_urls_stay_get_and_share_the_page(rig):
    rig.w.handler = lambda url, arg: page_result(b"x", url=url)
    with rig.nifty() as t:
        t.fetch(CSV)
        t.fetch(LOGICAL)
        t.fetch(CSV)
    kinds = ["POST" if "body" in a else "GET" for _, a in rig.w.evaluates if True]
    assert kinds == ["GET", "POST", "GET"]
    assert len(rig.w.gotos) == 1                                         # one anchor navigation, same origin


def test_B3_redirect_is_not_hidden_by_the_logical_url(rig):
    rig.w.handler = lambda url, arg: page_result(b"x", url=BASE + "/other", redirected=True)
    with rig.nifty() as t:
        r = t.fetch(LOGICAL)
    assert r.final_url != LOGICAL


def test_B3_bad_backpage_url_and_foreign_host(rig):
    from investos.acquire.base import TransportError
    with rig.nifty() as t:
        with pytest.raises(TransportError):
            t.fetch(HURL)                                                # no cinfo
        with pytest.raises(ValueError):
            t.fetch("https://www.nseindia.com/BackPage/x?cinfo=1")
    assert not [x for x in rig.w.evaluates if "fetch(" in x[0]]


def test_B3_two_hosts_never_share_a_lock(tmp_path):
    a, b = Rig(tmp_path / "a"), Rig(tmp_path / "a2")
    ta = a.nifty()
    ta.fetch(CSV)
    lock = a.e.ledger / ".state" / "chrome-profile-niftyindices.lock"
    from _browser_helpers import lock_is_held
    assert lock_is_held(lock)
    ta.close()
    assert not lock_is_held(lock)


# ================================================================== B4 collectors
def test_B4_collectors_are_real_browser_and_refuse_a_transport(rig):
    from investos.acquire.base import AccessMode
    m = mod()
    for cls in m.ADAPTERS:
        assert cls.access_mode is AccessMode.REAL_BROWSER
    from _collector_helpers import FakeTransport
    with pytest.raises(ValueError):
        m.NiftyConstituentsCollector(transport=FakeTransport(rig.e.mono), manifest=rig.e.store, cfg=rig.e.cfg,
                                     only_keys=[])
    assert not hasattr(m, "NiftyTransport")                              # the honest POST transport is gone


def _body_rows(days):
    rows = [{"RequestNumber": "His1", "Index Name": "", "INDEX_NAME": "Nifty 50",
             "HistoricalDate": f"{d.day:02d} {MON[d.month - 1]} {d.year}", "OPEN": "1", "HIGH": "2", "LOW": "1", "CLOSE": "2"}
             for d in days]
    return json.dumps(rows).encode()


def test_B4_smoke_end_to_end_through_the_browser(rig):
    m = mod()
    today = date(2026, 12, 5)
    csv = ("Company Name,Industry,Symbol,Series,ISIN Code\n"
           + "".join(f"C{i} Ltd.,Financial Services,S{i},EQ,INE{100000 + i:09d}\n" for i in range(6))).encode()

    def handler(url, arg):
        if "body" in arg:
            return page_result(_body_rows([today - timedelta(days=1), today]), url=url, headers={"Content-Type": "text/html"})
        return page_result(csv, url=url, headers={"Content-Type": "application/octet-stream"})
    rig.w.handler = handler
    with rig.nifty() as t:
        out = m.run_smoke(rig.e.cfg, now=NOW, browser=t, manifest=rig.e.store, clock=rig.e.clock, monotonic=rig.e.mono,
                          sleeper=rig.e.sleeper, wall_clock=rig.e.wall, hostname=lambda: "h")
    assert out == {"nifty_index_history": "ok", "nifty_constituents": "ok"}
    assert rig.w.fetch_urls == [HURL, CSV]


def test_B4_block_stops_with_needs_real_browser_no_retry_storm(rig):
    m = mod()
    rig.w.handler = lambda url, arg: page_result(b"Access Denied", url=url, status=403)
    with rig.nifty() as t:
        out = m.run_smoke(rig.e.cfg, now=NOW, browser=t, manifest=rig.e.store, clock=rig.e.clock, monotonic=rig.e.mono,
                          sleeper=rig.e.sleeper, wall_clock=rig.e.wall, hostname=lambda: "h")
    assert out["nifty_index_history"] == "needs real browser"
    assert len([u for u in rig.w.fetch_urls if "BackPage" in u]) == 1


@pytest.mark.parametrize("fn", ["run_daily", "run_history", "run_smoke"])
def test_B4_market_hours_refuse_before_any_browser_use(rig, fn):
    m = mod()

    class Boom:
        def fetch(self, url):
            raise AssertionError("browser used in market hours")
    with pytest.raises(m.MarketHoursError):
        getattr(m, fn)(rig.e.cfg, now=MONDAY_10, browser=Boom(), manifest=rig.e.store)
    assert not rig.w.evaluates and not rig.w.gotos


def test_B4_run_functions_take_browser_not_transport():
    import inspect
    m = mod()
    for fn in (m.run_daily, m.run_history, m.run_smoke):
        ps = inspect.signature(fn).parameters
        assert "browser" in ps and "transport" not in ps, fn.__name__


def test_B4_cli_opens_the_nifty_transport_and_closes_it(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith("INVESTOS_"):
            monkeypatch.delenv(k)
    S1Env(tmp_path, contact="ops@example.org", hosts=HOSTS, access=ACCESS)
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    monkeypatch.setenv("INVESTOS_CONFIG", str(tmp_path / "config" / "investos.toml"))
    m = mod()
    seen = {}

    class FakeT:
        def __init__(self, cfg, **kw):
            seen["init"] = kw
            seen["closed"] = 0

        def close(self):
            seen["closed"] += 1

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    monkeypatch.setattr(m, "NiftyBrowserTransport", FakeT)
    monkeypatch.setattr(m, "run_smoke", lambda cfg, **k: seen.update(browser=k.get("browser")) or {})
    from investos.cli import main
    assert main(["collect", "niftyindices", "--smoke"]) == 0
    assert isinstance(seen["browser"], FakeT) and seen["closed"] >= 1 and "transport" not in seen


# ================================================================== B5 static: config, plist, installer, no stealth
def test_B5_example_config_blocks_are_real_browser_with_caps():
    raw = EXAMPLE_TOML.read_text()
    tomllib.loads(raw)
    for s, cap in (("nifty_index_history", 400), ("nifty_constituents", 120)):
        m = re.search(rf"# \[collect\.access\.{s}\]\n# mode = \"real_browser\"\n# daily_cap = (\d+)", raw)
        assert m, s
        assert int(m.group(1)) >= cap
    seg = raw[raw.index("niftyindices.com (spec"):raw.index("# Day-one recorders")]
    assert 'mode = "honest"' not in seg and "real Chrome" in seg and "chrome-profile-niftyindices" in seg


def test_B5_plist_example_is_aqua_and_valid():
    raw = PLIST.read_text()
    d = plistlib.loads(raw.encode())
    assert d["LimitLoadToSessionType"] == "Aqua"
    assert d["ProgramArguments"][-3:] == ["collect", "niftyindices", "--daily"]
    for c in re.findall(r"<!--(.*?)-->", raw, re.S):
        assert "--" not in c


def test_B5_installer_plist_is_aqua():
    text = INSTALLER.read_text()
    assert "LimitLoadToSessionType" in text and "Aqua" in text
    body = text[text.index("<plist"):text.index("PLIST\nplutil")]
    d = plistlib.loads(("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" "
                        "\"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n" + body.replace("$", "x")).encode())
    assert d["LimitLoadToSessionType"] == "Aqua"


def test_B5_no_stealth_and_no_identity_changes():
    for p in (SRC, BROWSER_PY):
        text = p.read_text().lower()
        for banned in ("stealth", "webdriver", "user_agent", "user-agent=", "add_init_script", "set_extra_http_headers",
                       "fingerprint", "undetected", "--disable-blink"):
            assert banned not in text, (p.name, banned)

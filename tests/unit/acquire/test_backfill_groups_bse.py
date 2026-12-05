"""S1-T10: backfill GROUPS and the BSE group (spec collect_backfill, addendum "S1-T10 groups and BSE").
A group = its own endpoint table, night budget and ramp, Chrome profile and lock, access/block state per host, ledger
and probe files, status lines. Group "nse" is today's behaviour byte for byte; "bse" is a second, parallel group
(real_browser, www.bseindia.com anchor page, announcements API on api.bseindia.com, bhavcopy files on www).
Evidence for every URL and shape: reports/S1-T10/PROBE_BSE.md. No network, no browser, no system clock."""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from _backfill_helpers import (BfEnv, EXAMPLE_TOML, REPO, SHIPPED_TABLE, SPEC, day, make_probe, probe_entry, table_row,
                               ts_text, write_table)
from _browser_helpers import fetch_ok
from test_backfill_archives import EXISTING_HASHES

BSE_TABLE = REPO / "config" / "backfill_endpoints_bse.csv"
WWW = "https://www.bseindia.com"
API = "https://api.bseindia.com"
ANCHOR = WWW + "/corporates/ann.html"
IDS = ["bse_announcements", "bse_bhav_new", "bse_bhav_legacy"]
ANN_PATH = (API + "/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno={page:Table1.0.ROWCNT/50}&strCat=-1"
            "&strPrevDate={from}&strScrip=&strSearch=P&strToDate={to}&strType=C&subcategory=-1")
NEW_PATH = "/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{yyyy}{mm}{dd}_F_0000.CSV"
LEG_PATH = "/download/BhavCopy/Equity/EQ_ISINCODE_{dd}{mm}{yy}.zip"
SHELL = (b'<!DOCTYPE html><html lang="en" data-critters-container=""><head><title>\n      LIVE Stock/Share Market | Indian '
         b'Stock/Share Market LIVE | BSE SENSEX | BSE (formerly Bombay Stock Exchange)\n    </title></head><body></body></html>')
NEW_HEAD = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,"
            "FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,"
            "TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\r\n")
WEEKDAYS = [date(2026, 11, d) for d in (19, 20, 23, 24, 25, 26, 27)]       # run on Sun 29 Nov: through Sat 28 Nov
ALLDAYS = [date(2026, 11, 19) + timedelta(days=i) for i in range(10)]      # 19..28 (weekends carry announcements)


# ------------------------------------------------------------------ synthetic BSE site
def new_body(d: date, n: int = 4, stamp: date | None = None) -> bytes:
    s = (stamp or d).isoformat()
    return (NEW_HEAD + "".join(f"{s},{s},CM,BSE,STK,{500000 + i},INE{i:03d}A01022,S{i},A,,,,,NAME{i},1,2,0.5,1,1,1,,1,,,10,100,5,F1,1,,,,,\r\n"
                               for i in range(n))).encode()


def legacy_body(d: date, n: int = 3, member_day: date | None = None) -> bytes:
    m = member_day or d
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"EQ_ISINCODE_{m:%d%m%y}.CSV", "SC_CODE,SC_NAME,SC_GROUP,SC_TYPE,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,NO_TRADES,"
                   "NO_OF_SHRS,NET_TURNOV,TDCLOINDI,ISIN_CODE\n" + "".join(f"{500000 + i},N{i},A,Q,1,2,1,2,2,1,5,10,20,,INE{i}\n" for i in range(n)))
    return buf.getvalue()


def ann_row(d: date, i: int) -> dict:
    return {"NEWSID": f"{d:%Y%m%d}-{i}", "SCRIP_CD": 500000 + i, "NEWSSUB": "x", "DT_TM": f"{d.isoformat()}T10:{i % 60:02d}:00.123",
            "NEWS_DT": f"{d.isoformat()}T10:{i % 60:02d}:00.123", "DissemDT": f"{d.isoformat()}T10:{i % 60:02d}:00.123",
            "TotalPageCnt": 3}


class Site:
    """The fake BSE: bhavcopy by day (shell page for holidays), announcements with ROWCNT rows per day, 50 a page."""

    def __init__(self, holidays=(), rowcnt=120, per_day=None, special=None):
        self.holidays = {day(h) for h in holidays}
        self.rowcnt = rowcnt
        self.per_day = {day(k): v for k, v in (per_day or {}).items()}
        self.special = special or {}
        self.requests: list[tuple[str, date, int]] = []

    def __call__(self, n, url):
        p = urlsplit(url)
        m = re.search(r"BhavCopy_BSE_CM_0_0_0_(\d{4})(\d{2})(\d{2})_F_0000\.CSV$", p.path)
        if m:
            d = date(int(m[1]), int(m[2]), int(m[3]))
            self.requests.append(("bse_bhav_new", d, 1))
            if ("bse_bhav_new", d) in self.special:
                return self.special[("bse_bhav_new", d)]
            if d in self.holidays:
                return fetch_ok(SHELL, url=url, headers={"content-type": "text/html"})
            return fetch_ok(new_body(d), url=url, headers={"content-type": "application/octet-stream"})
        m = re.search(r"EQ_ISINCODE_(\d{2})(\d{2})(\d{2})\.zip$", p.path)
        if m:
            d = date(2000 + int(m[3]), int(m[2]), int(m[1]))
            self.requests.append(("bse_bhav_legacy", d, 1))
            if ("bse_bhav_legacy", d) in self.special:
                return self.special[("bse_bhav_legacy", d)]
            if d in self.holidays:
                return fetch_ok(SHELL, url=url, headers={"content-type": "text/html"})
            return fetch_ok(legacy_body(d), url=url, headers={"content-type": "application/x-zip-compressed"})
        if p.path.endswith("/AnnSubCategoryGetData/w"):
            q = parse_qs(p.query)
            d = day(f"{q['strPrevDate'][0][:4]}-{q['strPrevDate'][0][4:6]}-{q['strPrevDate'][0][6:]}")
            pg = int(q["pageno"][0])
            self.requests.append(("bse_announcements", d, pg))
            if ("bse_announcements", d) in self.special:
                return self.special[("bse_announcements", d)]
            total = self.per_day.get(d, self.rowcnt)
            if total == 0:
                return fetch_ok(b'{"Table":[],"Table1":[]}', url=url, headers={"content-type": "application/json; charset=utf-8"})
            rows = [ann_row(d, i) for i in range((pg - 1) * 50, min(total, pg * 50))]
            return fetch_ok(json.dumps({"Table": rows, "Table1": [{"ROWCNT": total}]}).encode(), url=url,
                            headers={"content-type": "application/json; charset=utf-8"})
        return None


def bse_rows(ids=IDS, start="2026-11-19"):
    spec = {"bse_announcements": (ANN_PATH, "YYYYMMDD", "Table", "DissemDT"), "bse_bhav_new": (NEW_PATH, "YYYY-MM-DD", "@csv", "TradDt"),
            "bse_bhav_legacy": (LEG_PATH, "YYYY-MM-DD", "@zip_csv_named", "")}
    return [table_row(i, page_url=ANCHOR, anchor_url=ANCHOR, api_path=spec[i][0], params="", date_format=spec[i][1],
                      max_window_days="1", rows_path=spec[i][2], date_field=spec[i][3], start_date=start,
                      to_inclusive="yes" if i == "bse_announcements" else "") for i in ids]


def bse_env(tmp_path, ids=IDS, *, start="2026-11-19", **kw):
    """A BfEnv whose NSE table is empty-ish (one NSE row, never run) plus the BSE group table, config and probes."""
    from investos.core.config import load_config, with_group
    e = BfEnv(tmp_path, **kw)
    write_table(tmp_path / "config" / "backfill_endpoints_bse.csv", bse_rows(ids, start))
    with e.toml_path.open("a", encoding="utf-8") as fh:
        for i in list(ids) + ["backfill_probe_bse"]:
            src = i if i.startswith("backfill_") else f"backfill_{i}"
            fh.write(f'\n[collect.access.{src}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg_nse = load_config(e.toml_path, repo_root=tmp_path, env={})
    e.cfg = with_group(e.cfg_nse, "bse")
    e._tr = None
    from investos.backfill.endpoints import load_endpoints, table_path
    e.eps = lambda: load_endpoints(table_path(tmp_path, "bse"))
    e.write_bse_probes(ids, start)
    e.driver.anchor_hook = lambda n, url: __import__("investos.acquire.browser", fromlist=["AnchorResult"]).AnchorResult(
        200, WWW + "/corporates/ann")
    return e


def _write_probes(self, ids, start):
    from investos.backfill.probe import probe_json_path
    out = {}
    form = {"bse_announcements": ("Table", "DissemDT", "YYYYMMDD", True), "bse_bhav_new": ("@csv", "TradDt", "YYYY-MM-DD", None),
            "bse_bhav_legacy": ("@zip_csv_named", "", "YYYY-MM-DD", None)}
    for eid, ep in self.eps().items():
        if eid in ids:
            rp, df, fmt, incl = form[eid]
            out[eid] = probe_entry(ep, probed_at=ts_text(self.now), api_origin=WWW, rows_path=rp, date_field=df,
                                   date_format=fmt, to_inclusive=incl, earliest_date=start, time_of_day="all" if incl else "")
    p = probe_json_path(self.cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 1, "endpoints": out}, sort_keys=True, separators=(",", ":")) + "\n")


BfEnv.write_bse_probes = _write_probes


def tr_bse(e, **kw):
    from investos.backfill.runner import make_transport
    if e._tr is None or kw:
        args = dict(api_origin=WWW, driver=e.driver, reaper=e.reaper, clock=e.clock, monotonic=e.mono, wall_clock=e.wall,
                    sleeper=e.sleeper)
        args.update(kw)
        e._tr = make_transport(e.cfg, **args)
    return e._tr


def run_bse(e, **kw):
    from investos.backfill.runner import run_backfill
    args = dict(browser=tr_bse(e), manifest=e.store, clock=e.clock, sleeper=e.sleeper, notifier=e.notifier,
                monotonic=e.mono, wall_clock=e.wall, hostname=e.hostname, endpoints=e.eps())
    args.update(kw)
    return run_backfill(e.cfg, **args)


def ledger_state(e, eid):
    from investos.backfill.ledger import WindowLedger
    return {k.logical_key(): s.event for k, s in WindowLedger(e.cfg, eid, clock=e.clock).state().items()}


def ledger_events(e, eid, event):
    from investos.backfill.ledger import ledger_path
    p = ledger_path(e.cfg, eid)
    ls = [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
    return [l for l in ls if l["event"] == event]


# ------------------------------------------------------------------ the tables and the group of an endpoint
def test_shipped_bse_table_exists_with_three_rows_status_to_probe_and_group_bse():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(BSE_TABLE)
    assert list(eps)[:3] == IDS and len(eps) == 7          # wave 2: S1-T21 appends bse_corp_actions, bse_gsm, bse_asm_long, bse_asm_short
    for ep in eps.values():
        assert ep.status == "to_probe" and ep.group == "bse" and ep.requestable and ep.known_at_rule
        assert ep.source == f"backfill_{ep.endpoint_id}"
    for i in IDS:                                           # the three original rows keep their 1-day windows and www anchor
        assert eps[i].anchor_url.startswith(WWW + "/") and eps[i].max_window_days == 1
    ann, new, leg = (eps[i] for i in IDS)
    assert ann.api_path.startswith(API + "/BseIndiaAPI/api/AnnSubCategoryGetData/w?") and ann.date_format == "YYYYMMDD"
    assert ann.total_path == "Table1.0.ROWCNT" and ann.page_size == 50 and ann.rows_path == "Table" and ann.date_field == "DissemDT"
    assert not ann.is_file and new.is_file and leg.is_file
    assert (new.rows_path, new.date_field) == ("@csv", "TradDt") and leg.rows_path == "@zip_csv_named"
    assert new.api_path == NEW_PATH and leg.api_path == LEG_PATH and leg.end_date is not None and new.end_date is None


def test_the_nse_table_is_untouched_every_old_row_hash_holds_and_every_nse_row_is_group_nse():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    assert list(eps)[:13] == list(EXISTING_HASHES) + ["bhav_legacy", "bhav_udiff", "mto"] and len(eps) == 32   # wave 2: + 11 rows; S1-T13: + 7 file rows; S1-T17: + ind_close_all
    for eid, h in EXISTING_HASHES.items():
        assert eps[eid].row_hash() == h, eid
    assert {ep.group for ep in eps.values()} == {"nse"}


def test_table_path_by_group_and_unknown_group_is_refused(tmp_path):
    from investos.backfill.endpoints import GROUPS, table_path
    assert GROUPS == ("nse", "bse")
    assert table_path(tmp_path) == tmp_path / "config" / "backfill_endpoints.csv"
    assert table_path(tmp_path, "nse") == table_path(tmp_path)
    assert table_path(tmp_path, "bse") == tmp_path / "config" / "backfill_endpoints_bse.csv"
    with pytest.raises(ValueError):
        table_path(tmp_path, "mcx")


def test_bse_urls_are_built_from_the_day():
    from investos.backfill.endpoints import build_url, load_endpoints
    ann, new, leg = (load_endpoints(BSE_TABLE)[i] for i in IDS)
    d = date(2026, 12, 4)
    assert build_url(ann, WWW, d, d, page=3) == (API + "/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=3&strCat=-1&strPrevDate=20261204"
                                                 "&strScrip=&strSearch=P&strToDate=20261204&strType=C&subcategory=-1")
    assert build_url(new, WWW, d, d) == WWW + "/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20261204_F_0000.CSV"
    assert build_url(leg, WWW, date(2018, 1, 4), date(2018, 1, 4)) == WWW + "/download/BhavCopy/Equity/EQ_ISINCODE_040118.zip"


def test_loader_accepts_the_bse_hosts_only_and_the_slash_page_size_form(tmp_path):
    from investos.backfill.endpoints import EndpointTableError, load_endpoints
    ok = bse_rows(["bse_announcements"])[0]
    assert load_endpoints(write_table(tmp_path / "a.csv", [ok]))["bse_announcements"].page_size == 50
    for bad in ({"api_path": ANN_PATH.replace("api.bseindia.com", "evil.example")},
                {"anchor_url": "https://evil.example/x"}, {"api_path": ANN_PATH.replace("/50}", "/}")},
                {"api_path": ANN_PATH.replace("Table1.0.ROWCNT/50", "Table1.0.ROWCNT")}):
        with pytest.raises(EndpointTableError):
            load_endpoints(write_table(tmp_path / "b.csv", [ok | bad]))
    with pytest.raises(EndpointTableError):                                   # {yy} is a day placeholder, nothing else is
        load_endpoints(write_table(tmp_path / "c.csv", [bse_rows(["bse_bhav_legacy"])[0] | {"api_path": "/d/{yyy}.zip"}]))


def test_total_of_reads_a_list_index_in_the_path():
    from investos.backfill.collector import total_of
    assert total_of(b'{"Table":[1],"Table1":[{"ROWCNT":245}]}', "Table1.0.ROWCNT") == 245
    with pytest.raises(ValueError):
        total_of(b'{"Table":[],"Table1":[]}', "Table1.0.ROWCNT")


# ------------------------------------------------------------------ group config and state isolation
def test_group_config_gives_each_group_its_own_profile_state_ledger_and_probe_paths(tmp_path):
    from investos.backfill.ledger import ledger_dir
    from investos.backfill.probe import probe_json_path
    from investos.backfill.runner import state_dir
    from investos.core.config import with_group
    e = BfEnv(tmp_path)
    nse, bse = e.cfg, with_group(e.cfg, "bse")
    assert nse.backfill.group == "nse" and bse.backfill.group == "bse"
    assert nse.backfill.profile_name == "chrome-profile-backfill" and bse.backfill.profile_name == "chrome-profile-backfill-bse"
    assert with_group(nse, "nse") == nse                                      # the default group maps to today's config exactly
    z = Path(nse.zones["ledger"])
    assert state_dir(nse) == z / ".state" / "backfill" and state_dir(bse) == z / ".state" / "backfill-bse"
    assert ledger_dir(nse) == z / "backfill" and ledger_dir(bse) == z / "backfill-bse"
    assert probe_json_path(nse) == z / "backfill" / "probe.json" and probe_json_path(bse) == z / "backfill-bse" / "probe.json"
    with pytest.raises(ValueError):
        with_group(nse, "mcx")


def test_group_hosts_and_the_bse_transport_allows_bse_hosts_only(tmp_path):
    from investos.backfill.endpoints import BSE_HOSTS, NSE_HOSTS, group_hosts
    assert group_hosts("bse") == BSE_HOSTS == frozenset({"www.bseindia.com", "api.bseindia.com"})
    assert group_hosts("nse") == NSE_HOSTS
    e = bse_env(tmp_path)
    tr = tr_bse(e)
    for url in ("https://www.nseindia.com/x", "https://nsearchives.nseindia.com/x", "https://www.nseindia.in/x"):
        with pytest.raises(ValueError):
            tr.fetch(url)
    nse_tr = BfEnv(tmp_path / "n").tr()                                       # the NSE transport refuses BSE hosts
    with pytest.raises(ValueError):
        nse_tr.fetch(API + "/BseIndiaAPI/api/x")


def test_one_anchor_serves_cross_origin_api_fetches_and_the_hosts_share_one_2_5_s_spacing(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    e.driver.fetch_hook = Site(rowcnt=10)
    assert run_bse(e).status == "complete"
    assert e.driver.anchors == [ANCHOR]                                       # api.bseindia.com fetches from the www page: no re-anchor
    assert e.driver.n_fetch == 10
    t = e.driver.starts()
    assert all(b - a >= 2.5 - 1e-9 for a, b in zip(t, t[1:]))


# ------------------------------------------------------------------ bhavcopy files
def test_new_bhavcopy_downloads_byte_exact_and_the_html_shell_is_an_empty_day(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    site = Site(holidays=["2026-11-26"])
    e.driver.fetch_hook = site
    res = run_bse(e)
    assert res.status == "complete", res.per_endpoint
    assert [d for _, d, _ in site.requests] == WEEKDAYS                       # weekdays only
    st = ledger_state(e, "bse_bhav_new")
    assert sorted(st.values()) == ["empty"] + ["fetched"] * 6 and st["bse_bhav_new/2026-11-26_2026-11-26"] == "empty"
    ent = {x.logical_key: x for x in e.store.entries("backfill_bse_bhav_new")}
    k = "bse_bhav_new/2026-11-23_2026-11-23"
    assert e.store.read_bytes("backfill_bse_bhav_new", ent[k].sha256) == new_body(date(2026, 11, 23))
    assert e.store.read_bytes("backfill_bse_bhav_new", ent["bse_bhav_new/2026-11-26_2026-11-26"].sha256) == SHELL
    assert ledger_events(e, "bse_bhav_new", "fetched")[0]["rows"] == 4
    assert ledger_events(e, "bse_bhav_new", "failed") == []


def test_legacy_bhavcopy_zip_is_checked_by_the_date_in_its_member_name(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_legacy"])
    wrong = fetch_ok(legacy_body(date(2026, 11, 24), member_day=date(2026, 11, 23)), url="",
                     headers={"content-type": "application/x-zip-compressed"})
    e.driver.fetch_hook = Site(holidays=["2026-11-26"], special={("bse_bhav_legacy", date(2026, 11, 24)): wrong})
    run_bse(e)
    st = ledger_state(e, "bse_bhav_legacy")
    assert st["bse_bhav_legacy/2026-11-24_2026-11-24"] == "failed"
    assert "bse_bhav_legacy/2026-11-24_2026-11-24" not in {x.logical_key for x in e.store.entries("backfill_bse_bhav_legacy")}
    assert st["bse_bhav_legacy/2026-11-26_2026-11-26"] == "empty"
    assert sorted(st.values()).count("fetched") == 5
    assert [l["rows"] for l in ledger_events(e, "bse_bhav_legacy", "fetched")] == [3] * 5


@pytest.mark.parametrize("body", [b"<html><body>Access Denied - please verify</body></html>", b"", b"PK\x03\x04 truncated"])
def test_an_html_page_that_is_not_the_bse_shell_and_broken_files_are_failed_not_empty(tmp_path, body):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    e.driver.fetch_hook = Site(special={("bse_bhav_new", date(2026, 11, 20)): fetch_ok(body, url="", headers={"content-type": "text/html"})})
    run_bse(e)
    assert ledger_state(e, "bse_bhav_new")["bse_bhav_new/2026-11-20_2026-11-20"] == "failed"
    assert ledger_events(e, "bse_bhav_new", "empty") == []


def test_is_missing_page_knows_the_shell_and_nothing_else():
    from investos.backfill.bse import is_missing_page
    assert is_missing_page(SHELL) and not is_missing_page(b"<html>challenge</html>") and not is_missing_page(new_body(date(2026, 12, 4)))
    assert not is_missing_page(b"")


# ------------------------------------------------------------------ announcements: one day per window, 50 rows a page
def test_announcements_plan_every_calendar_day_and_fetch_all_pages(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    site = Site(rowcnt=120, per_day={"2026-11-22": 0, "2026-11-23": 7})
    e.driver.fetch_hook = site
    res = run_bse(e)
    assert res.status == "complete", res.per_endpoint
    assert sorted({d for _, d, _ in site.requests}) == ALLDAYS                # weekends too
    assert [pg for _, d, pg in site.requests if d == date(2026, 11, 19)] == [1, 2, 3]
    assert [pg for _, d, pg in site.requests if d == date(2026, 11, 23)] == [1]
    st = ledger_state(e, "bse_announcements")
    assert st["bse_announcements/2026-11-22_2026-11-22"] == "empty" and sorted(st.values()).count("fetched") == 9
    keys = {x.logical_key for x in e.store.entries("backfill_bse_announcements")}
    assert {"bse_announcements/2026-11-19_2026-11-19", "bse_announcements/2026-11-19_2026-11-19/p2",
            "bse_announcements/2026-11-19_2026-11-19/p3"} <= keys
    assert next(l for l in ledger_events(e, "bse_announcements", "fetched") if l["start"] == "2026-11-19")["rows"] == 120


def test_an_announcement_row_dated_on_another_day_fails_the_window(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    body = json.dumps({"Table": [ann_row(date(2026, 11, 19), 1)], "Table1": [{"ROWCNT": 1}]}).encode()
    e.driver.fetch_hook = Site(rowcnt=3, special={("bse_announcements", date(2026, 11, 20)): fetch_ok(body, url="", headers={"content-type": "application/json"})})
    run_bse(e)
    assert ledger_state(e, "bse_announcements")["bse_announcements/2026-11-20_2026-11-20"] == "failed"
    assert "date outside window" in ledger_events(e, "bse_announcements", "failed")[0]["reason"]


def test_a_multi_day_empty_object_is_never_read_as_an_empty_day(tmp_path):
    e = bse_env(tmp_path, ["bse_announcements"])
    e.driver.fetch_hook = Site(special={("bse_announcements", date(2026, 11, 21)): fetch_ok(b"{}", url="", headers={"content-type": "application/json"})})
    run_bse(e)
    assert ledger_state(e, "bse_announcements")["bse_announcements/2026-11-21_2026-11-21"] == "failed"
    assert ledger_events(e, "bse_announcements", "empty") == []


# ------------------------------------------------------------------ isolation from the NSE state
def test_a_bse_run_writes_only_bse_state_and_leaves_the_nse_state_untouched(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    e.driver.fetch_hook = Site()
    assert run_bse(e).status == "complete"
    z = Path(e.cfg.zones["ledger"])
    assert (z / ".state" / "backfill-bse" / "night.2026-11-29.count").read_text().strip() == str(e.driver.n_requests())
    assert not (z / ".state" / "backfill").exists() and not (z / "backfill").exists()        # no NSE directory was even created
    assert (z / ".state" / "chrome-profile-backfill-bse").exists() or e.driver.launches[0]["profile_dir"].name == "chrome-profile-backfill-bse"
    assert e.driver.launches[0]["profile_dir"].name == "chrome-profile-backfill-bse"
    assert (z / "backfill-bse" / "bse_bhav_new.windows.jsonl").exists()


def test_the_bse_profile_lock_is_not_the_nse_lock(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    nse = BfEnv(tmp_path / "other")
    e.driver.fetch_hook = Site()
    first = tr_bse(e)
    first.fetch(WWW + "/download/BhavCopy/Equity/EQ_ISINCODE_190126.zip")     # holds chrome-profile-backfill-bse.lock
    z = Path(e.cfg.zones["ledger"]) / ".state"
    assert (z / "chrome-profile-backfill-bse.lock").exists() and not (z / "chrome-profile-backfill.lock").exists()
    first.close()
    assert nse.cfg.backfill.profile_name == "chrome-profile-backfill"


@pytest.mark.parametrize("status", [403, 429])
def test_a_bse_block_stops_the_bse_group_marks_both_bse_hosts_and_never_an_nse_host(tmp_path, status):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    blocked = fetch_ok(b"denied", url="", status=status, headers={"content-type": "text/plain"})
    e.driver.fetch_hook = Site(special={("bse_bhav_new", date(2026, 11, 24)): blocked})
    res = run_bse(e)
    assert res.status == "blocked" and res.exit_code == 3
    assert e.host_events("www.bseindia.com") and e.host_events("api.bseindia.com")
    assert e.host_events("www.nseindia.com") == [] and e.host_events("www.nseindia.in") == []
    assert (Path(e.cfg.zones["ledger"]) / ".state" / "backfill-bse" / "block.2026-11-29").exists()
    assert not (Path(e.cfg.zones["ledger"]) / ".state" / "backfill" / "block.2026-11-29").exists()
    assert [c[0] for c in e.notifier.calls] == ["Invest OS: BSE backfill blocked"]
    n = e.driver.n_requests()
    e.next_night(0)
    e.at(e.now + timedelta(minutes=1))
    assert run_bse(e).status == "blocked" and e.driver.n_requests() == n     # a blocked host: no request, no Chrome


def test_an_nse_block_does_not_stop_the_bse_group(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    from investos.acquire.access import AccessState
    AccessState(e.cfg_nse, "backfill_pit", clock=e.clock).record_block(host="www.nseindia.in", detail="http 403", run_id="r")
    e.driver.fetch_hook = Site()
    assert run_bse(e).status == "complete"


def test_the_budget_and_the_ramp_are_counted_per_group(tmp_path):
    from investos.backfill.runner import night_budget
    e = bse_env(tmp_path, ["bse_bhav_new"], bf={"ramp": [10, 20]})
    e.driver.fetch_hook = Site()
    z = Path(e.cfg.zones["ledger"]) / ".state"
    (z / "backfill").mkdir(parents=True)
    (z / "backfill" / "ran.2026-11-27").touch()                               # NSE ran clean last night: it must not lift the BSE ramp
    assert night_budget(e.cfg, "2026-11-29") == 10
    res = run_bse(e)
    assert res.requests == 8 and e.driver.n_requests() == 8
    assert night_budget(e.cfg_nse, "2026-11-29") == 20                        # NSE marker counts for NSE only
    assert night_budget(e.cfg, "2026-11-29") == 10


def test_a_bse_night_that_ends_clean_lifts_the_bse_ramp_only(tmp_path):
    from investos.backfill.runner import night_budget
    e = bse_env(tmp_path, ["bse_bhav_new"], bf={"ramp": [10, 20]})
    e.driver.fetch_hook = Site()
    run_bse(e)
    assert (Path(e.cfg.zones["ledger"]) / ".state" / "backfill-bse" / "ran.2026-11-29").exists()
    assert night_budget(e.cfg, "2026-11-30") == 20 and night_budget(e.cfg_nse, "2026-11-30") == 10


# ------------------------------------------------------------------ rules that stay: window, market hours, probe gate
def test_bse_obeys_the_window_the_market_hours_ban_and_the_probe_gate(tmp_path):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    e.driver.fetch_hook = Site()
    e.at(__import__("_rss_helpers").ist(2026, 12, 1, 12, 0))
    assert run_bse(e).status == "window_closed" and e.driver.n_requests() == 0
    assert run_bse(e, outside_window=True).status == "error"                  # Tuesday noon: market hours
    e2 = bse_env(tmp_path / "x", ["bse_bhav_new"])
    e2.driver.fetch_hook = Site()
    from investos.backfill.probe import probe_json_path
    probe_json_path(e2.cfg).unlink()
    res = run_bse(e2)
    assert e2.driver.n_requests() == 0 and res.per_endpoint["bse_bhav_new"]["status"] == "refused"


def test_the_bse_probe_of_the_two_file_endpoints_and_the_announcements_confirms_and_stores_evidence(tmp_path):
    from investos.backfill.probe import load_probe_file, probe_json_path
    from investos.backfill.runner import run_probe
    e = bse_env(tmp_path, start="2026-11-02")
    probe_json_path(e.cfg).unlink()
    e.driver.fetch_hook = Site(holidays=["2026-11-25"])
    res = run_probe(e.cfg, browser=tr_bse(e), manifest=e.store, clock=e.clock, sleeper=e.sleeper, notifier=e.notifier,
                    monotonic=e.mono, wall_clock=e.wall, hostname=e.hostname, endpoints=e.eps())
    assert res.status == "complete", res.per_endpoint
    got = load_probe_file(e.cfg)
    assert {k: v.status for k, v in got.items()} == {i: "confirmed" for i in IDS}, {k: v.reasons for k, v in got.items()}
    assert all(v.api_origin == WWW and v.max_window_days == 1 and v.row_cap is None for v in got.values())
    ann = got["bse_announcements"]
    assert (ann.rows_path, ann.date_field, ann.date_format, ann.to_inclusive) == ("Table", "DissemDT", "YYYYMMDD", True)
    assert not probe_json_path(e.cfg_nse).exists()                             # NSE probe.json untouched
    assert e.store.entries("backfill_probe")
    assert (Path(e.cfg.zones["reports"]) / "backfill-bse").is_dir()
    assert max(res.requests, 0) <= 3 * 60


def test_the_bse_probe_needs_two_valid_files_and_a_wrong_shell_is_needs_review(tmp_path):
    from investos.backfill.probe import load_probe_file, probe_json_path
    from investos.backfill.runner import run_probe
    e = bse_env(tmp_path, ["bse_bhav_new"], start="2026-11-02")
    probe_json_path(e.cfg).unlink()
    e.driver.fetch_hook = lambda n, url: fetch_ok(SHELL, url=url, headers={"content-type": "text/html"})
    run_probe(e.cfg, browser=tr_bse(e), manifest=e.store, clock=e.clock, sleeper=e.sleeper, notifier=e.notifier,
              monotonic=e.mono, wall_clock=e.wall, hostname=e.hostname, endpoints=e.eps())
    assert load_probe_file(e.cfg)["bse_bhav_new"].status == "needs_review"


# ------------------------------------------------------------------ CLI
def test_cli_group_flag_default_is_nse_and_an_unknown_group_is_usage_error(tmp_path, monkeypatch):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    monkeypatch.setenv("INVESTOS_CONFIG", str(e.toml_path))
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    code, out, err = e.cli("backfill", "status", "--group", "bse")
    assert code == 0, err
    assert "bse_bhav_new" in out and "announcements " not in out and "counter 0/" in out
    code, out, err = e.cli("backfill", "status")                               # no flag: the NSE group, as tonight's job
    assert code == 0 and "bse_bhav_new" not in out
    code, out, err = e.cli("backfill", "status", "--group", "mcx")
    assert code == 2 and "usage" in err
    code, _, err = e.cli("backfill", "run", "--group")
    assert code == 2
    code, out, _ = e.cli("backfill", "run", "--group", "bse", "--dry-run")
    assert code == 0 and "bse_bhav_new" in out


def test_cli_endpoint_flag_is_checked_against_the_group_table(tmp_path, monkeypatch):
    e = bse_env(tmp_path, ["bse_bhav_new"])
    monkeypatch.setenv("INVESTOS_CONFIG", str(e.toml_path))
    monkeypatch.setenv("INVESTOS_ROOT", str(tmp_path))
    code, _, err = e.cli("backfill", "status", "--group", "bse", "--endpoint", "pit")
    assert code == 2 and "bse_bhav_new" in err
    code, _, err = e.cli("backfill", "status", "--endpoint", "bse_bhav_new")
    assert code == 2


# ------------------------------------------------------------------ the evasion rules hold for the new code
def test_the_bse_code_has_no_forbidden_strings_and_no_random():
    src = (REPO / "src" / "investos" / "backfill" / "bse.py").read_text(encoding="utf-8")
    for bad in ("random", "jitter", "stealth", "webdriver", "user_agent", "add_init_script", "new_cdp_session", "proxy",
               "set_extra_http_headers", "captcha"):
        assert bad not in src.lower(), bad


# ------------------------------------------------------------------ ops: plist, installer, example toml, spec
def test_bse_plist_example_runs_probe_then_run_for_group_bse_at_18_07_with_caffeinate_and_its_own_label():
    p = REPO / "ops" / "launchd" / "com.investos.backfill-bse.plist.example"
    t = p.read_text(encoding="utf-8")
    assert "<string>com.investos.backfill-bse</string>" in t and "caffeinate" in t
    assert "--group bse" in t or t.count("<string>bse</string>") >= 1
    assert "backfill probe --group bse" in t and "backfill run --group bse" in t
    assert re.search(r"<key>Hour</key>\s*<integer>18</integer>\s*<key>Minute</key>\s*<integer>7</integer>", t)
    assert "backfill-bse.out.log" in t and "Aqua" in t
    nse = (REPO / "ops" / "launchd" / "com.investos.backfill.plist.example").read_text(encoding="utf-8")
    assert "--group" not in nse and "<string>com.investos.backfill</string>" in nse    # tonight's NSE job is unchanged


def test_installer_script_template_writes_the_bse_plist_bootstraps_it_and_shows_the_status():
    p = REPO / "ops" / "install_backfill_bse.command"
    t = p.read_text(encoding="utf-8")
    assert t.startswith("#!/bin/bash") and "com.investos.backfill-bse" in t
    assert "launchctl bootstrap" in t and "backfill status --group bse" in t
    assert "git pull" not in t and "git fetch" not in t                          # the pull is done by the Orchestrator
    assert "com.investos.backfill.plist" not in t.replace("com.investos.backfill-bse.plist", "")   # never touches the NSE job


def test_example_toml_has_a_commented_access_block_for_each_bse_endpoint_and_the_bse_probe_source():
    t = EXAMPLE_TOML.read_text(encoding="utf-8")
    for s in [f"backfill_{i}" for i in IDS] + ["backfill_probe_bse"]:
        assert re.search(rf"^# *\[collect\.access\.{s}\]\s*\n# *mode = \"real_browser\"\s*\n# *daily_cap = 9000", t, re.M), s


def test_spec_has_the_s1_t10_addendum_and_names_the_group_rules():
    t = SPEC.read_text(encoding="utf-8")
    assert "## S1-T10 groups and BSE" in t
    for k in ("J1", "J2", "J3", "J4", "J5", "J6"):
        assert re.search(rf"\*\*{k} ", t), k

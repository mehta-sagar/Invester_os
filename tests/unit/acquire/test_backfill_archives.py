"""S1-T9: NSE end-of-day archive FILES in the nightly backfill (spec collect_backfill, addendum "S1-T9 archives").
File endpoints: bhav_legacy (zip, TIMESTAMP), bhav_udiff (zip, TradDt), mto (DAT text). One window = one weekday; 404 =
empty (evidence stored); 401/403/429/451 = block; zip stored byte-exact; trade date in the file must equal the window."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, timedelta

import pytest

from _backfill_helpers import BfEnv, SHIPPED_TABLE, EXAMPLE_TOML, SPEC, table_row, day
from _browser_helpers import fetch_ok

HOST = "https://nsearchives.nseindia.com"
ANCHOR = HOST + "/content/RSS/Circulars.xml"
LEG_PATH = "/content/historical/EQUITIES/{yyyy}/{mon}/cm{dd}{mon}{yyyy}bhav.csv.zip"
UDI_PATH = "/content/cm/BhavCopy_NSE_CM_0_0_0_{yyyy}{mm}{dd}_F_0000.csv.zip"
MTO_PATH = "/archives/equities/mto/MTO_{dd}{mm}{yyyy}.DAT"
IDS = ["bhav_legacy", "bhav_udiff", "mto"]
EXISTING_HASHES = {
    "announcements": "2fbb157372666dc6bb4aeb6dec436a3e4dc68683127ab86941c2de8bf024b9b5",
    "pit": "a053d4bafb1091ace112dbbee6ec37aeaf8ad1a6be2fa8b08c5983d5423b5986",
    "pit_gg": "acc374b54636021e89af0bc338c35599093bdca42973983c54155b118dfe1831",
    "corporate_actions": "dedc9e907c2bbd118e8718362c8178e2a1beeae4528d0f2db97fcdbd21c0cebe",
    "shareholding": "f2222e32dcd549d7986651b32e6fcc0080b0b00dc4f331ab66a87e3db402dff4",
    "bulk_deals": "17472929c1bcc86e3bf0549b00c8450018ffa6dec97c20a23576fedc780cd0f0",
    "block_deals": "412ff54c706ea23c3e60d0061309863ff1eacea79a9d77c26994179b6d1c0088",
    "board_meetings": "b45b46f130bde2e62c89710ab32ee40ff796f56c2eb3fa9e87e8cf959c8396b1",
    "results": "6596f51f1fe70f13bcb4169813df68d5975c1d76a8dac848290377eb92b53d45",
    "results_integrated": "d96b0ab68418f5d3081f0c13e6c321124c67f73bae90224afee89b7fa15b8f9e",
}
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
HTML404 = b"<!DOCTYPE html>\r\n<html><head><title>404</title></head><body>Not Found</body></html>"


# ------------------------------------------------------------------ synthetic NSE archive site
def mk_zip(member: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, text)
    return buf.getvalue()


def legacy_body(d: date, n: int = 3, stamp: date | None = None) -> bytes:
    s = stamp or d
    ts = f"{s.day}-{MON[s.month - 1]}-{s.year}"                      # 2-JAN-1995: the day is not zero padded
    rows = "".join(f"S{i},EQ,10,11,9,10,10,10,100,1000,{ts},\n" for i in range(n))
    return mk_zip(f"cm{d.day:02d}{MON[d.month - 1]}{d.year}bhav.csv",
                  "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,\n" + rows)


def udiff_body(d: date, n: int = 4, stamp: date | None = None) -> bytes:
    s = (stamp or d).isoformat()
    rows = "".join(f"{s},{s},CM,NSE,STK,{i},INE{i:03d},S{i},EQ,,,,,NAME,1,2,0.5,1,1,1,,1,,,10,100,5,F1,1,,,,,\n"
                   for i in range(n))
    return mk_zip(f"BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv",
                  "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
                  "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
                  "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\n"
                  + rows)


def mto_body(d: date, n: int = 5, stamp: date | None = None) -> bytes:
    s = stamp or d
    head = ("Security Wise Delivery Position - Compulsory Rolling Settlement\n"
            f"Trade Date <{s.day:02d}-{MON[s.month - 1]}-{s.year}>,Settlement No <2003002>,Settlement Date <07-JAN-2003>\n"
            f"10,MTO,{s:%d%m%Y},039640114,0000730\n"
            "Record Type,Sr No,Name of Security,Quantity Traded,Deliverable Quantity(gross across client level),% of Deliverable Quantity to Traded Quantity\n")
    return (head + "".join(f"20,{i + 1},S{i},EQ,100,50,50.00\n" for i in range(n))).encode()


BUILD = {"bhav_legacy": legacy_body, "bhav_udiff": udiff_body, "mto": mto_body}


def url_day(url: str) -> tuple[str, date] | None:
    m = re.search(r"/cm(\d{2})([A-Z]{3})(\d{4})bhav\.csv\.zip$", url)
    if m:
        return "bhav_legacy", date(int(m[3]), MON.index(m[2]) + 1, int(m[1]))
    m = re.search(r"BhavCopy_NSE_CM_0_0_0_(\d{4})(\d{2})(\d{2})_F_0000\.csv\.zip$", url)
    if m:
        return "bhav_udiff", date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"/MTO_(\d{2})(\d{2})(\d{4})\.DAT$", url)
    return ("mto", date(int(m[3]), int(m[2]), int(m[1]))) if m else None


class Site:
    """The fake archive host: holidays 404 (HTML page), `special` overrides a day, every request is logged."""

    def __init__(self, holidays=(), special=None):
        self.holidays = {day(h) if isinstance(h, str) else h for h in holidays}
        self.special = {(k[0], day(k[1])): v for k, v in (special or {}).items()}      # (eid, day) -> FetchResult | bytes
        self.requests: list[tuple[str, date]] = []

    def __call__(self, n, url):
        ed = url_day(url)
        if ed is None:
            return None
        eid, d = ed
        self.requests.append(ed)
        sp = self.special.get(ed)
        if sp is not None:
            return sp if not isinstance(sp, bytes) else fetch_ok(sp, url=url, headers={"content-type": "application/zip"})
        if d in self.holidays:
            return fetch_ok(HTML404, url=url, status=404, headers={"content-type": "text/html;charset=UTF-8"})
        ct = "application/octet-stream" if eid == "mto" else "application/zip"
        return fetch_ok(BUILD[eid](d), url=url, headers={"content-type": ct})


def archive_rows(ids=IDS, start="2026-11-19"):
    spec = {"bhav_legacy": (LEG_PATH, "@zip_csv", "TIMESTAMP"), "bhav_udiff": (UDI_PATH, "@zip_csv", "TradDt"),
            "mto": (MTO_PATH, "@mto_dat", "")}
    return [table_row(i, page_url=ANCHOR, anchor_url=ANCHOR, api_path=spec[i][0], params="", date_format="YYYY-MM-DD",
                      max_window_days="1", rows_path=spec[i][1], date_field=spec[i][2], start_date=start)
            for i in ids]


def arch_env(tmp_path, ids=IDS, *, extra_ids=(), start="2026-11-19", **kw):
    from investos.core.config import load_config
    from _backfill_helpers import default_rows
    rows = default_rows(list(extra_ids)) + archive_rows(ids, start)
    e = BfEnv(tmp_path, rows=rows, **kw)
    with e.toml_path.open("a", encoding="utf-8") as fh:
        for i in ids:
            fh.write(f'\n[collect.access.backfill_{i}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg = load_config(e.toml_path, repo_root=tmp_path, env={})
    e._tr = None
    e.write_probes(list(ids) + list(extra_ids), **{i: {"api_origin": HOST, "date_field": f, "rows_path": r,
                                                    "earliest_date": start, "date_format": "YYYY-MM-DD"}
                                                for i, (r, f) in {"bhav_legacy": ("@zip_csv", "TIMESTAMP"),
                                                                  "bhav_udiff": ("@zip_csv", "TradDt"),
                                                                  "mto": ("@mto_dat", "")}.items()})
    return e


WEEKDAYS = [date(2026, 11, d) for d in (19, 20, 23, 24, 25, 26, 27)]       # run on Sun 29 Nov: through Sat 28 Nov


# ------------------------------------------------------------------ the table
def test_shipped_table_has_the_three_archive_endpoints_after_the_existing_ones_and_old_hashes_hold():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    order = list(eps)
    assert order[:10] == list(EXISTING_HASHES) and order[10:13] == IDS   # S1-T13: seven more rows follow
    for eid, h in EXISTING_HASHES.items():
        assert eps[eid].row_hash() == h, eid
    leg, udi, mto = (eps[i] for i in IDS)
    assert (leg.start_date, leg.end_date) == (date(1994, 11, 7), date(2024, 7, 5))
    assert (udi.start_date, udi.end_date) == (date(2024, 7, 8), None)
    assert (mto.start_date, mto.end_date) == (date(2003, 1, 2), None)
    for ep in (leg, udi, mto):
        assert ep.anchor_url == ANCHOR and ep.max_window_days == 1 and ep.status == "to_probe" and ep.requestable
        assert ep.source == f"backfill_{ep.endpoint_id}"


def test_file_endpoint_urls_are_built_from_the_day_with_the_real_patterns():
    from investos.backfill.endpoints import build_url
    from investos.backfill.endpoints import load_endpoints
    leg, udi, mto = (load_endpoints(SHIPPED_TABLE)[i] for i in IDS)
    assert build_url(leg, HOST, date(2015, 1, 2), date(2015, 1, 2)) == \
        HOST + "/content/historical/EQUITIES/2015/JAN/cm02JAN2015bhav.csv.zip"
    assert build_url(udi, HOST, date(2026, 12, 4), date(2026, 12, 4)) == \
        HOST + "/content/cm/BhavCopy_NSE_CM_0_0_0_20261204_F_0000.csv.zip"
    assert build_url(mto, HOST, date(2003, 1, 2), date(2003, 1, 2)) == HOST + "/archives/equities/mto/MTO_02012003.DAT"


def test_loader_still_rejects_unknown_placeholders_and_a_foreign_anchor_host(tmp_path):
    from investos.backfill.endpoints import EndpointTableError, load_endpoints
    from _backfill_helpers import write_table
    bad = archive_rows(["mto"])[0] | {"api_path": "/archives/{nope}.DAT"}
    with pytest.raises(EndpointTableError):
        load_endpoints(write_table(tmp_path / "a.csv", [bad]))
    bad = archive_rows(["mto"])[0] | {"anchor_url": "https://evil.example/x"}
    with pytest.raises(EndpointTableError):
        load_endpoints(write_table(tmp_path / "b.csv", [bad]))


# ------------------------------------------------------------------ the plan
def test_plan_is_one_window_per_weekday_never_a_weekend_and_stops_the_day_before_today(tmp_path):
    from investos.backfill.planner import plan_windows
    from _backfill_helpers import make_probe
    e = arch_env(tmp_path, ["bhav_legacy"])
    ep = e.ep("bhav_legacy")
    probe = make_probe(ep, earliest_date="2026-11-19", api_origin=HOST)
    ws = plan_windows(ep, probe, date(2026, 11, 29))
    assert [w.start for w in ws] == WEEKDAYS and all(w.start == w.end for w in ws)
    assert all(w.start.weekday() < 5 for w in ws)
    ep2 = ep.__class__(**{**ep.__dict__, "end_date": date(2026, 11, 24)})
    assert [w.start for w in plan_windows(ep2, probe, date(2026, 11, 29))] == WEEKDAYS[:4]


# ------------------------------------------------------------------ the nightly run
def test_night_downloads_every_weekday_byte_exact_records_a_holiday_as_empty_and_never_asks_for_a_weekend(tmp_path):
    e = arch_env(tmp_path, ["bhav_legacy"])
    site = Site(holidays=["2026-11-26"])
    e.driver.fetch_hook = site
    res = e.run()
    assert res.status == "complete", res.per_endpoint
    assert [d for _, d in site.requests] == WEEKDAYS
    assert e.driver.anchors == [ANCHOR] and e.driver.n_fetch == 7
    st = e.states("bhav_legacy")
    assert sorted(st.values()) == ["empty"] + ["fetched"] * 6
    assert st["bhav_legacy/2026-11-26_2026-11-26"] == "empty"
    assert e.events("bhav_legacy", "failed") == [] and e.events("bhav_legacy", "blocked") == []
    ent = {x.logical_key: x for x in e.store.entries("backfill_bhav_legacy")}
    k = "bhav_legacy/2026-11-23_2026-11-23"
    assert e.store.read_bytes("backfill_bhav_legacy", ent[k].sha256) == legacy_body(date(2026, 11, 23))   # byte exact
    assert next(l for l in e.events("bhav_legacy", "fetched") if l["start"] == "2026-11-23")["rows"] == 3
    assert next(l for l in e.events("bhav_legacy", "empty") if l["start"] == "2026-11-26")["rows"] == 0
    e.assert_counter()
    n = e.driver.n_fetch
    e.next_night()
    e.run()
    assert e.driver.n_fetch == n                                         # nothing left to ask for


@pytest.mark.parametrize("eid", IDS)
def test_each_archive_kind_downloads_and_counts_its_rows(tmp_path, eid):
    e = arch_env(tmp_path, [eid])
    e.driver.fetch_hook = Site()
    assert e.run().status == "complete"
    want = {"bhav_legacy": 3, "bhav_udiff": 4, "mto": 5}[eid]
    assert [l["rows"] for l in e.events(eid, "fetched")] == [want] * 7
    assert all(u.startswith(HOST) for u in e.driver.fetched)


@pytest.mark.parametrize("eid", IDS)
def test_a_file_whose_trade_date_is_not_the_window_date_fails_and_is_not_stored(tmp_path, eid):
    e = arch_env(tmp_path, [eid])
    bad = BUILD[eid](date(2026, 11, 24), stamp=date(2026, 11, 23))
    e.driver.fetch_hook = Site(special={(eid, "2026-11-24"): bad})
    res = e.run()
    st = e.states(eid)
    assert st[f"{eid}/2026-11-24_2026-11-24"] == "failed" and "date" in e.events(eid, "failed")[0]["reason"]
    assert f"{eid}/2026-11-24_2026-11-24" not in e.mkeys(eid)
    assert sorted(st.values()).count("fetched") == 6 and res.status in ("incomplete", "complete")


@pytest.mark.parametrize("body", [b"<html><body>Access Denied</body></html>", b"PK\x03\x04 truncated", b""])
def test_a_200_that_is_not_a_valid_file_fails_and_is_not_stored(tmp_path, body):
    e = arch_env(tmp_path, ["bhav_udiff"])
    e.driver.fetch_hook = Site(special={("bhav_udiff", "2026-11-20"): body})
    e.run()
    assert e.states("bhav_udiff")["bhav_udiff/2026-11-20_2026-11-20"] == "failed"
    assert "bhav_udiff/2026-11-20_2026-11-20" not in e.mkeys("bhav_udiff")


@pytest.mark.parametrize("status", [401, 403, 429, 451])
def test_block_statuses_stop_the_run_and_are_not_empty_days(tmp_path, status):
    e = arch_env(tmp_path, ["mto"])
    blocked = fetch_ok(b"denied", url="", status=status, headers={"content-type": "text/plain"})
    e.driver.fetch_hook = Site(special={("mto", "2026-11-24"): blocked})
    res = e.run()
    assert res.status == "blocked"
    assert e.events("mto", "empty") == [] and len(e.events("mto", "blocked")) == 1
    # 19, 20, 23, 24 and nothing after; a 401/403 gets the one F10/D3 anchor refresh + retry first (Orchestrator fix 5 Dec)
    assert e.driver.n_fetch == (5 if status in (401, 403) else 4)
    assert e.host_events("nsearchives.nseindia.com")                      # the access state recorded the block


def test_a_server_error_is_a_failure_not_an_empty_day(tmp_path):
    e = arch_env(tmp_path, ["mto"])
    err = fetch_ok(b"oops", url="", status=500, headers={"content-type": "text/plain"})
    e.driver.fetch_hook = Site(special={("mto", "2026-11-20"): err})
    e.run()
    assert e.events("mto", "empty") == []
    assert e.states("mto")["mto/2026-11-20_2026-11-20"] == "failed"


def test_archives_run_after_the_api_endpoints_in_one_night_sharing_the_budget(tmp_path):
    e = arch_env(tmp_path, ["mto"], extra_ids=["announcements"])
    site = Site()

    def hook(n, url):
        return site(n, url)
    e.driver.fetch_hook = hook
    res = e.run()
    assert res.status == "complete"
    paths = [u for u in e.driver.fetched]
    first_arch = next(i for i, u in enumerate(paths) if u.startswith(HOST))
    assert all("/api/announcements" in u for u in paths[:first_arch]) and first_arch > 0
    assert all(u.startswith(HOST) for u in paths[first_arch:])
    assert e.driver.anchor_pages() == ["/page/announcements", "/content/RSS/Circulars.xml"]
    e.assert_counter()


def test_the_budget_stops_an_archive_endpoint_like_any_other(tmp_path):
    e = arch_env(tmp_path, ["bhav_legacy"])
    e.driver.fetch_hook = Site()
    res = e.run(max_requests=4)
    assert res.status == "budget" and e.driver.n_requests() == 4
    assert len(e.events("bhav_legacy", "fetched")) == 3                   # 1 anchor + 3 files


# ------------------------------------------------------------------ the row count read back from stored bytes
def test_window_rows_of_a_file_endpoint_counts_data_rows_and_is_zero_for_the_stored_404_page(tmp_path):
    from investos.backfill.collector import window_rows
    e = arch_env(tmp_path)
    d = date(2026, 11, 23)
    assert window_rows(e.ep("bhav_legacy"), "@zip_csv", legacy_body(d)) == 3
    assert window_rows(e.ep("bhav_udiff"), "@zip_csv", udiff_body(d)) == 4
    assert window_rows(e.ep("mto"), "@mto_dat", mto_body(d)) == 5
    for i, rp in (("bhav_legacy", "@zip_csv"), ("mto", "@mto_dat")):
        assert window_rows(e.ep(i), rp, HTML404) == 0


# ------------------------------------------------------------------ the probe
def test_probe_of_a_file_endpoint_fetches_a_few_known_days_and_confirms(tmp_path):
    e = arch_env(tmp_path, ["bhav_legacy"], start="2026-11-02")
    site = Site(holidays=["2026-11-02"])                                  # the first day may be a holiday
    e.driver.fetch_hook = site
    res = e.probe_run()
    assert res.per_endpoint["bhav_legacy"]["status"] == "confirmed", res.per_endpoint
    p = e.probe("bhav_legacy")
    assert p.status == "confirmed" and p.api_origin == HOST and p.max_window_days == 1 and p.row_cap is None
    assert p.earliest_date == date(2026, 11, 2)
    assert 2 <= len(site.requests) <= 8 and all(d.weekday() < 5 for _, d in site.requests)


def test_probe_needs_review_when_the_files_are_unreadable_and_stops_on_a_block(tmp_path):
    e = arch_env(tmp_path, ["mto"], start="2026-11-02")
    e.driver.fetch_hook = lambda n, u: fetch_ok(b"<html>x</html>", url=u, headers={"content-type": "text/html"})
    res = e.probe_run()
    assert res.per_endpoint["mto"]["status"] == "needs_review"
    e2 = arch_env(tmp_path / "b", ["mto"], start="2026-11-02")
    e2.driver.fetch_hook = lambda n, u: fetch_ok(b"denied", url=u, status=403, headers={"content-type": "text/plain"})
    assert e2.probe_run().status == "blocked"


# ------------------------------------------------------------------ config and spec
def test_example_config_has_a_real_browser_access_block_for_each_archive_endpoint():
    text = EXAMPLE_TOML.read_text()
    for i in IDS:
        assert re.search(rf"# \[collect\.access\.backfill_{i}\]\n# mode = \"real_browser\"\n# daily_cap = 9000", text), i


def test_spec_has_the_archives_addendum_with_the_probe_facts():
    t = SPEC.read_text()
    assert "S1-T9 archives" in t
    for needle in ("bhav_legacy", "bhav_udiff", "mto", "404", "nsearchives.nseindia.com", "PROBE_ARCHIVES"):
        assert needle in t, needle

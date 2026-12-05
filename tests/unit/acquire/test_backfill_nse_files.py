"""S1-T13: more NSE market-data FILES in the nightly backfill (spec collect_backfill, addendum "S1-T13 more NSE files").
Day files: F&O bhavcopy legacy and UDiFF (zip_csv), participant-wise open interest (@oi_csv), F&O ban list (@ban_txt).
Snapshot files (@csv_snapshot): EQUITY_L, symbolchange, namechange: no date in the file, one window per night
(the last completed weekday), the stored body is that night's snapshot. Evidence: reports/S1-T13/PROBE_NSE_FILES.md."""
from __future__ import annotations

import re
from datetime import date

import pytest

from _backfill_helpers import BfEnv, SHIPPED_TABLE, EXAMPLE_TOML, SPEC, REPO, table_row
from _browser_helpers import fetch_ok
from test_backfill_archives import (EXISTING_HASHES, HOST, ANCHOR, HTML404, MON, WEEKDAYS, mk_zip, Site as CmSite,
                                    BUILD as CM_BUILD, url_day as cm_url_day)

NEW = ["fo_bhav_legacy", "fo_bhav_udiff", "fo_part_oi", "fo_secban", "equity_list", "symbolchange", "namechange"]
OLD3 = ["bhav_legacy", "bhav_udiff", "mto"]
OLD3_HASHES = {"bhav_legacy": "87cea6ba2ecb6f802384c52b5d3344322920379b44206026885907bb571a395b",
               "bhav_udiff": "12abeb312087241d47f23447fa701d571750e87b05e8fca862d667985db9529f",
               "mto": "f3f485099b258ee41b6b5b102720a0cddb07c9c1e90feeec2e5a02e1720afb90"}
SPECS = {   # id: (api_path, rows_path, date_field)
    "fo_bhav_legacy": ("/content/historical/DERIVATIVES/{yyyy}/{mon}/fo{dd}{mon}{yyyy}bhav.csv.zip", "@zip_csv", "TIMESTAMP"),
    "fo_bhav_udiff": ("/content/fo/BhavCopy_NSE_FO_0_0_0_{yyyy}{mm}{dd}_F_0000.csv.zip", "@zip_csv", "TradDt"),
    "fo_part_oi": ("/content/nsccl/fao_participant_oi_{dd}{mm}{yyyy}.csv", "@oi_csv", ""),
    "fo_secban": ("/archives/fo/sec_ban/fo_secban_{dd}{mm}{yyyy}.csv", "@ban_txt", ""),
    "equity_list": ("/content/equities/EQUITY_L.csv", "@csv_snapshot", "SYMBOL"),
    "symbolchange": ("/content/equities/symbolchange.csv", "@csv_snapshot", "OLD SYMBOL"),
    "namechange": ("/content/equities/namechange.csv", "@csv_snapshot", "OLD NAME OF THE COMPANY"),
}
DAY_IDS = ["fo_bhav_legacy", "fo_bhav_udiff", "fo_part_oi", "fo_secban"]
SNAP_IDS = ["equity_list", "symbolchange", "namechange"]
MONTITLE = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ------------------------------------------------------------------ bodies shaped like the live files (probe 5 Dec 2026)
def fo_legacy_body(d: date, n: int = 3, stamp: date | None = None) -> bytes:
    s = stamp or d
    ts = f"{s.day:02d}-{MON[s.month - 1]}-{s.year}"
    rows = "".join(f"FUTSTK,S{i},26-Jun-2024,0,XX,1,2,0.5,1,1,100,1000,5,1,{ts},\n" for i in range(n))
    return mk_zip(f"fo{d.day:02d}{MON[d.month - 1]}{d.year}bhav.csv",
                  "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,"
                  "OPEN_INT,CHG_IN_OI,TIMESTAMP,\n" + rows)


def fo_udiff_body(d: date, n: int = 4, stamp: date | None = None) -> bytes:
    s = (stamp or d).isoformat()
    rows = "".join(f"{s},{s},FO,NSE,STO,{i},,S{i},,2026-12-29,2026-12-29,470.00,PE,S{i}26DEC470PE,0,0,0,9,0,9,420,49,0,0,0,0,0,F1,1550,,,,,\n"
                   for i in range(n))
    return mk_zip(f"BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv",
                  "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
                  "OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
                  "ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\n" + rows)


def oi_body(d: date, n: int = 5, stamp: date | None = None, style: int = 0) -> bytes:
    s = stamp or d
    when = [f"{MONTITLE[s.month - 1]} {s.day:02d}, {s.year}", f"{MONTITLE[s.month - 1]} {s.day:02d},{s.year}"][style % 2]
    title = ('"Participant wise Open Interest (no. of contracts) in Equity Derivatives as on ' + when + '",,,,,,,,,,,,,,\r\n'
             if style < 2 else '""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on ' + when + '"",,,,,,,,,,,,,,\r\n')
    head = "Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short       ,Total Long Contracts,Total Short Contracts\r\n"
    return (title + head + "".join(f"{c},1,2,3,4,10,20\r\n" for c in ("Client", "DII", "FII", "Pro", "TOTAL")[:n])).encode()


def ban_body(d: date, n: int = 2, stamp: date | None = None, style: int = 0) -> bytes:
    s = stamp or d
    when = [f"{s.day:02d}-{MON[s.month - 1]}-{s.year}:", f"{s.day:02d}-{['January','February','March','April','May','June','July','August','September','October','November','December'][s.month - 1]}-{s.year},"][style]
    return (f"Securities in Ban For Trade Date {when}\n" + "".join(f"{i + 1},SYM{i}\n" for i in range(n))).encode()


def snap_body(eid: str, v: int = 1) -> bytes:
    if eid == "equity_list":
        return ("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
                + "".join(f"S{i},Name {i},EQ,06-OCT-2008,5,1,INE144J01027,5\n" for i in range(3 + v))).encode()
    if eid == "symbolchange":
        return ("NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE\n"
                + "".join(f"Co {i},OLD{i},NEW{i},30-OCT-2019\n" for i in range(3 + v))).encode()  # Orchestrator fix 5 Dec (row count)
    return ("SYMBOL,OLD NAME OF THE COMPANY,NEW NAME OF THE COMPANY,EFFECTIVE DATE\n"
            + "".join(f"S{i},Old {i},New {i},08-MAR-2016\n" for i in range(3 + v))).encode()  # Orchestrator fix 5 Dec (row count)


BUILD = {"fo_bhav_legacy": fo_legacy_body, "fo_bhav_udiff": fo_udiff_body, "fo_part_oi": oi_body, "fo_secban": ban_body}
ROWS = {"fo_bhav_legacy": 3, "fo_bhav_udiff": 4, "fo_part_oi": 5, "fo_secban": 2}


def url_day(url: str):
    for rx, eid, order in ((r"/fo(\d{2})([A-Z]{3})(\d{4})bhav\.csv\.zip$", "fo_bhav_legacy", "dMy"),
                           (r"BhavCopy_NSE_FO_0_0_0_(\d{4})(\d{2})(\d{2})_F_0000\.csv\.zip$", "fo_bhav_udiff", "ymd"),
                           (r"/fao_participant_oi_(\d{2})(\d{2})(\d{4})\.csv$", "fo_part_oi", "dmy"),
                           (r"/fo_secban_(\d{2})(\d{2})(\d{4})\.csv$", "fo_secban", "dmy")):
        m = re.search(rx, url)
        if m:
            a, b, c = m.groups()
            if order == "dMy":
                return eid, date(int(c), MON.index(b) + 1, int(a))
            if order == "ymd":
                return eid, date(int(a), int(b), int(c))
            return eid, date(int(c), int(b), int(a))
    return None


class Site:
    def __init__(self, holidays=(), special=None, snap_version=1):
        from _backfill_helpers import day
        self.holidays = {day(h) for h in holidays}
        self.special = {(k[0], day(k[1])): v for k, v in (special or {}).items()}
        self.requests: list[tuple[str, date]] = []
        self.snap_requests: list[str] = []
        self.snap_version = snap_version

    def __call__(self, n, url):
        for eid in SNAP_IDS:
            if url == HOST + SPECS[eid][0]:
                self.snap_requests.append(eid)
                return fetch_ok(snap_body(eid, self.snap_version), url=url, headers={"content-type": "text/csv"})
        ed = url_day(url)
        if ed is None:
            return None
        self.requests.append(ed)
        eid, d = ed
        sp = self.special.get(ed)
        if sp is not None:
            return sp if not isinstance(sp, bytes) else fetch_ok(sp, url=url, headers={"content-type": "text/csv"})
        if d in self.holidays:
            return fetch_ok(HTML404, url=url, status=404, headers={"content-type": "text/html;charset=UTF-8"})
        ct = "application/zip" if eid.startswith("fo_bhav") else "text/csv"
        return fetch_ok(BUILD[eid](d), url=url, headers={"content-type": ct})


def new_rows(ids, start="2026-11-19"):
    return [table_row(i, page_url=ANCHOR, anchor_url=ANCHOR, api_path=SPECS[i][0], params="", date_format="YYYY-MM-DD",
                      max_window_days="1", rows_path=SPECS[i][1], date_field=SPECS[i][2], start_date=start) for i in ids]


def env(tmp_path, ids, *, start="2026-11-19"):
    from investos.core.config import load_config
    e = BfEnv(tmp_path, rows=new_rows(ids, start))
    with e.toml_path.open("a", encoding="utf-8") as fh:
        for i in ids:
            fh.write(f'\n[collect.access.backfill_{i}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg = load_config(e.toml_path, repo_root=tmp_path, env={})
    e._tr = None
    e.write_probes(list(ids), **{i: {"api_origin": HOST, "date_field": SPECS[i][2], "rows_path": SPECS[i][1],
                                     "earliest_date": start, "date_format": "YYYY-MM-DD"} for i in ids})
    return e


# ------------------------------------------------------------------ the table
def test_shipped_table_has_seven_more_rows_after_the_thirteen_and_every_old_hash_holds():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    order = list(eps)
    assert order[:10] == list(EXISTING_HASHES) and order[10:13] == OLD3 and order[13:20] == NEW and order[20] == "ind_close_all" and len(eps) == 32   # S1-T17 appended ind_close_all; wave 2 + 11
    for eid, h in {**EXISTING_HASHES, **OLD3_HASHES}.items():
        assert eps[eid].row_hash() == h, eid
    for i in NEW:
        ep = eps[i]
        assert (ep.api_path, ep.rows_path, ep.date_field) == SPECS[i] and ep.is_file
        assert ep.anchor_url == ANCHOR and ep.max_window_days == 1 and ep.status == "to_probe" and ep.requestable
        assert ep.source == f"backfill_{i}" and ep.group == "nse"
    assert (eps["fo_bhav_legacy"].start_date, eps["fo_bhav_legacy"].end_date) == (date(2010, 1, 4), date(2024, 7, 5))
    assert (eps["fo_bhav_udiff"].start_date, eps["fo_bhav_udiff"].end_date) == (date(2024, 7, 8), None)
    assert (eps["fo_part_oi"].start_date, eps["fo_part_oi"].end_date) == (date(2015, 1, 2), None)
    assert (eps["fo_secban"].start_date, eps["fo_secban"].end_date) == (date(2013, 1, 2), None)
    assert all(eps[i].end_date is None for i in SNAP_IDS) and all(eps[i].is_snapshot for i in SNAP_IDS)
    assert not any(eps[i].is_snapshot for i in DAY_IDS + OLD3)


def test_urls_are_built_from_the_day_with_the_real_patterns_and_snapshots_have_no_day():
    from investos.backfill.endpoints import build_url, load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    d = date(2026, 12, 4)
    assert build_url(eps["fo_bhav_legacy"], HOST, date(2024, 6, 3), date(2024, 6, 3)) == \
        HOST + "/content/historical/DERIVATIVES/2024/JUN/fo03JUN2024bhav.csv.zip"
    assert build_url(eps["fo_bhav_udiff"], HOST, d, d) == HOST + "/content/fo/BhavCopy_NSE_FO_0_0_0_20261204_F_0000.csv.zip"
    assert build_url(eps["fo_part_oi"], HOST, d, d) == HOST + "/content/nsccl/fao_participant_oi_04122026.csv"
    assert build_url(eps["fo_secban"], HOST, d, d) == HOST + "/archives/fo/sec_ban/fo_secban_04122026.csv"
    assert build_url(eps["equity_list"], HOST, d, d) == HOST + "/content/equities/EQUITY_L.csv"
    assert build_url(eps["symbolchange"], HOST, d, d) == HOST + "/content/equities/symbolchange.csv"
    assert build_url(eps["namechange"], HOST, d, d) == HOST + "/content/equities/namechange.csv"


# ------------------------------------------------------------------ in-file checks
def test_new_file_kinds_are_registered():
    from investos.backfill.archives import FILE_KINDS
    assert {"@oi_csv", "@ban_txt", "@csv_snapshot"} <= set(FILE_KINDS)


@pytest.mark.parametrize("style", [0, 1, 2])
def test_participant_oi_reads_the_title_day_in_every_live_spelling(style):
    from investos.backfill.archives import parse_file
    assert parse_file("@oi_csv", "", oi_body(date(2024, 6, 3), style=style)) == (5, {date(2024, 6, 3)})
    assert parse_file("@oi_csv", "", oi_body(date(2026, 12, 4), style=style)) == (5, {date(2026, 12, 4)})


@pytest.mark.parametrize("body", [b"<html>x</html>", b"", b"Client Type,a\r\nClient,1\r\n",
                                  oi_body(date(2026, 12, 4), n=0)])
def test_participant_oi_rejects_what_is_not_the_file(body):
    from investos.backfill.archives import parse_file
    with pytest.raises(ValueError):
        parse_file("@oi_csv", "", body)


@pytest.mark.parametrize("style", [0, 1])
def test_ban_list_reads_the_trade_date_in_both_spellings_and_counts_the_symbols(style):
    from investos.backfill.archives import parse_file
    assert parse_file("@ban_txt", "", ban_body(date(2013, 1, 2), style=style)) == (2, {date(2013, 1, 2)})
    assert parse_file("@ban_txt", "", ban_body(date(2026, 12, 4), n=3, style=style)) == (3, {date(2026, 12, 4)})


def test_ban_list_with_no_symbol_is_a_valid_empty_ban_day_but_a_page_or_wrong_text_is_not():
    from investos.backfill.archives import parse_file
    assert parse_file("@ban_txt", "", ban_body(date(2026, 12, 4), n=0)) == (0, {date(2026, 12, 4)})
    for bad in (b"<html>x</html>", b"", b"1,SUZLON\n"):
        with pytest.raises(ValueError):
            parse_file("@ban_txt", "", bad)


@pytest.mark.parametrize("eid", SNAP_IDS)
def test_snapshot_needs_its_header_column_and_a_data_row_and_carries_no_day(eid):
    from investos.backfill.archives import parse_file
    f = SPECS[eid][2]
    assert parse_file("@csv_snapshot", f, snap_body(eid)) == (4, set())
    for bad in (b"<html>x</html>", b"", b"A,B\n1,2\n", snap_body(eid).split(b"\n")[0] + b"\n"):
        with pytest.raises(ValueError):
            parse_file("@csv_snapshot", f, bad)


def test_file_rows_of_the_new_kinds_read_back_from_stored_bytes_and_are_zero_for_the_404_page():
    from investos.backfill.archives import file_rows
    assert file_rows("@oi_csv", "", oi_body(date(2026, 12, 4))) == 5 and file_rows("@ban_txt", "", ban_body(date(2026, 12, 4))) == 2
    assert file_rows("@csv_snapshot", "SYMBOL", snap_body("equity_list")) == 4
    for k, f in (("@oi_csv", ""), ("@ban_txt", ""), ("@csv_snapshot", "SYMBOL")):
        assert file_rows(k, f, HTML404) == 0


# ------------------------------------------------------------------ the plan
def test_snapshot_plan_is_one_window_the_last_completed_weekday_and_day_files_stay_one_per_weekday():
    from investos.backfill.endpoints import load_endpoints
    from investos.backfill.planner import plan_windows
    from investos.backfill.ledger import WindowKey
    eps = load_endpoints(SHIPPED_TABLE)

    class P:                                                      # a confirmed probe stub
        earliest_date = date(2010, 1, 4)
        mode = ""
    ep = eps["equity_list"]
    got = lambda today: [(w.start, w.end) for w in plan_windows(ep, P, today)]
    assert got(date(2026, 12, 7)) == [(date(2026, 12, 4), date(2026, 12, 4))]      # Mon: the last completed weekday is Fri
    assert got(date(2026, 12, 8)) == [(date(2026, 12, 7), date(2026, 12, 7))]
    # Orchestrator fix 5 Dec: equity_list starts 2026-12-04, so use today = Sat 5 Dec
    assert got(date(2026, 12, 5)) == [(date(2026, 12, 4), date(2026, 12, 4))]
    assert plan_windows(ep, P, date(2026, 12, 5), done=[WindowKey("equity_list", date(2026, 12, 4), date(2026, 12, 4))]) == []
    d = eps["fo_part_oi"]
    ws = plan_windows(d, type("Q", (), {"earliest_date": date(2026, 11, 30), "mode": ""}), date(2026, 12, 7))
    assert [w.start for w in ws] == [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)]


# ------------------------------------------------------------------ a night
@pytest.mark.parametrize("eid", DAY_IDS)
def test_each_day_file_downloads_byte_exact_counts_rows_and_records_a_holiday_as_empty(eid, tmp_path):
    e = env(tmp_path, [eid])
    site = Site(holidays=["2026-11-26"])
    e.driver.fetch_hook = site
    res = e.run()
    assert res.status == "complete", res.per_endpoint
    assert [d for _, d in site.requests] == WEEKDAYS and e.driver.n_fetch == 7
    st = e.states(eid)
    assert st[f"{eid}/2026-11-26_2026-11-26"] == "empty" and sorted(st.values()).count("fetched") == 6
    assert [l["rows"] for l in e.events(eid, "fetched")] == [ROWS[eid]] * 6
    ent = {x.logical_key: x for x in e.store.entries(f"backfill_{eid}")}
    assert e.store.read_bytes(f"backfill_{eid}", ent[f"{eid}/2026-11-23_2026-11-23"].sha256) == BUILD[eid](date(2026, 11, 23))
    assert e.events(eid, "failed") == [] and all(u.startswith(HOST) for u in e.driver.fetched)


@pytest.mark.parametrize("eid", DAY_IDS)
def test_a_day_file_dated_another_day_fails_and_is_not_stored(eid, tmp_path):
    e = env(tmp_path, [eid])
    e.driver.fetch_hook = Site(special={(eid, "2026-11-24"): BUILD[eid](date(2026, 11, 24), stamp=date(2026, 11, 23))})
    e.run()
    assert e.states(eid)[f"{eid}/2026-11-24_2026-11-24"] == "failed"
    assert f"{eid}/2026-11-24_2026-11-24" not in e.mkeys(eid)


@pytest.mark.parametrize("eid", SNAP_IDS)
def test_a_snapshot_endpoint_makes_one_request_a_night_and_stores_that_nights_file(eid, tmp_path):
    e = env(tmp_path, [eid], start="2026-11-01")
    site = Site()
    e.driver.fetch_hook = site
    assert e.run().status == "complete"
    assert site.snap_requests == [eid] and e.driver.n_fetch == 1       # run on Sun 29 Nov: the window is Fri 27 Nov
    key = f"{eid}/2026-11-27_2026-11-27"
    assert e.states(eid) == {key: "fetched"} and e.events(eid, "fetched")[0]["rows"] == 4
    ent = {x.logical_key: x for x in e.store.entries(f"backfill_{eid}")}
    assert e.store.read_bytes(f"backfill_{eid}", ent[key].sha256) == snap_body(eid)
    n = e.driver.n_fetch
    e.run()
    assert e.driver.n_fetch == n                                         # the same window is not asked twice


def test_snapshot_a_new_night_asks_again_and_a_changed_file_is_stored_as_a_new_body(tmp_path):
    from datetime import timedelta
    e = env(tmp_path, ["equity_list"], start="2026-11-01")
    site = Site()
    e.driver.fetch_hook = site
    e.run()
    site.snap_version = 2
    e.next_night(2)                                                      # Tue 1 Dec: the last completed weekday is Mon 30 Nov
    e.run()
    assert site.snap_requests == ["equity_list"] * 2
    assert sorted(e.states("equity_list")) == ["equity_list/2026-11-27_2026-11-27", "equity_list/2026-11-30_2026-11-30"]
    assert [l["rows"] for l in e.events("equity_list", "fetched")] == [4, 5]


@pytest.mark.parametrize("bad", [b"<html>Access Denied</html>", b"", b"A,B\n1,2\n"])
def test_a_snapshot_that_is_not_the_file_fails_and_is_not_stored(bad, tmp_path):
    e = env(tmp_path, ["symbolchange"], start="2026-11-01")
    e.driver.fetch_hook = lambda n, u: fetch_ok(bad, url=u, headers={"content-type": "text/csv"})
    e.run()
    assert list(e.states("symbolchange").values()) == ["failed"] and not e.mkeys("symbolchange")


def test_a_404_snapshot_is_an_empty_window_and_a_403_is_a_block(tmp_path):
    e = env(tmp_path, ["namechange"], start="2026-11-01")
    e.driver.fetch_hook = lambda n, u: fetch_ok(HTML404, url=u, status=404, headers={"content-type": "text/html"})
    e.run()
    assert list(e.states("namechange").values()) == ["empty"]
    e2 = env(tmp_path / "b", ["namechange"], start="2026-11-01")
    e2.driver.fetch_hook = lambda n, u: fetch_ok(b"denied", url=u, status=403, headers={"content-type": "text/plain"})
    assert e2.run().status == "blocked"


# ------------------------------------------------------------------ the probe
@pytest.mark.parametrize("eid", DAY_IDS)
def test_probe_of_a_day_file_confirms(eid, tmp_path):
    e = env(tmp_path, [eid], start="2026-11-02")
    site = Site(holidays=["2026-11-02"])
    e.driver.fetch_hook = site
    assert e.probe_run().per_endpoint[eid]["status"] == "confirmed"
    assert 2 <= len(site.requests) <= 8


@pytest.mark.parametrize("eid", SNAP_IDS)
def test_probe_of_a_snapshot_is_one_request_and_confirms(eid, tmp_path):
    e = env(tmp_path, [eid], start="2026-11-02")
    site = Site()
    e.driver.fetch_hook = site
    assert e.probe_run().per_endpoint[eid]["status"] == "confirmed"
    assert site.snap_requests == [eid]


def test_probe_of_a_snapshot_that_is_a_page_needs_review(tmp_path):
    e = env(tmp_path, ["equity_list"], start="2026-11-02")
    e.driver.fetch_hook = lambda n, u: fetch_ok(b"<html>x</html>", url=u, headers={"content-type": "text/html"})
    assert e.probe_run().per_endpoint["equity_list"]["status"] == "needs_review"


# ------------------------------------------------------------------ config, spec, report
def test_example_config_has_a_real_browser_access_block_for_each_new_endpoint():
    text = EXAMPLE_TOML.read_text()
    for i in NEW:
        assert re.search(rf"# \[collect\.access\.backfill_{i}\]\n# mode = \"real_browser\"\n# daily_cap = 9000", text), i


def test_spec_has_the_s1_t13_addendum_and_the_probe_report_exists_with_dropped_candidates():
    t = SPEC.read_text()
    assert "S1-T13" in t
    for needle in NEW + ["@oi_csv", "@ban_txt", "@csv_snapshot", "PROBE_NSE_FILES"]:
        assert needle in t, needle
    rep = (REPO / "reports" / "S1-T13" / "PROBE_NSE_FILES.md").read_text()
    for needle in ("EQUITY_L.csv", "fao_participant_oi", "fo_secban", "BhavCopy_NSE_FO", "VIX", "FII", "ASM"):
        assert needle in rep, needle

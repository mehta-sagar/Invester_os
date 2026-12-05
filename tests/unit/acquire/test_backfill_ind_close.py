"""S1-T17: the daily all-index close file (`ind_close_all_DDMMYYYY.csv` on nsearchives) as a nightly backfill file endpoint.
One weekday per window, 404 = empty day, in-file check kind `@ind_close` (header `Index Name` + `Index Date`, every row dated the
window day, at least 20 rows: the 2012 files hold about 30). Evidence: reports/S1-T17/PROBE_IND_CLOSE.md."""
from __future__ import annotations

import re
from datetime import date

import pytest

from _backfill_helpers import BfEnv, SHIPPED_TABLE, EXAMPLE_TOML, SPEC, REPO, table_row
from _browser_helpers import fetch_ok
from test_backfill_archives import EXISTING_HASHES, HOST, ANCHOR, HTML404, WEEKDAYS
from test_backfill_nse_files import NEW as T13_NEW, OLD3, OLD3_HASHES

EID = "ind_close_all"
HEAD = ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,"
        "Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield")
API = "/content/indices/ind_close_all_{dd}{mm}{yyyy}.csv"


def body(d: date, n: int = 30, stamp: date | None = None, eol: str = "\n") -> bytes:
    s = stamp or d
    ds = f"{s.day:02d}-{s.month:02d}-{s.year}"
    rows = [f"Nifty 50,{ds},100,110,90,105,5,.5,1000,10.5,20,3,1.3"] + \
           [f"Index {i},{ds},-,-,-,{1000 + i},1.5,.1,-,-,-,-,-" for i in range(n - 1)]
    return (eol.join([HEAD] + rows) + eol).encode()


def url_day(url: str):
    m = re.search(r"/content/indices/ind_close_all_(\d{2})(\d{2})(\d{4})\.csv$", url)
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


class Site:
    def __init__(self, holidays=(), special=None):
        from _backfill_helpers import day
        self.holidays = {day(h) for h in holidays}
        self.special = {day(k): v for k, v in (special or {}).items()}
        self.requests: list[date] = []

    def __call__(self, n, url):
        d = url_day(url)
        if d is None:
            return None
        self.requests.append(d)
        if d in self.special:
            return fetch_ok(self.special[d], url=url, headers={"content-type": "text/csv"})
        if d in self.holidays:
            return fetch_ok(HTML404, url=url, status=404, headers={"content-type": "text/html;charset=UTF-8"})
        return fetch_ok(body(d), url=url, headers={"content-type": "text/csv"})


def env(tmp_path, start="2026-11-19"):
    from investos.core.config import load_config
    row = table_row(EID, page_url=ANCHOR, anchor_url=ANCHOR, api_path=API, params="", date_format="YYYY-MM-DD",
                    max_window_days="1", rows_path="@ind_close", date_field="Index Date", start_date=start)
    e = BfEnv(tmp_path, rows=[row])
    with e.toml_path.open("a", encoding="utf-8") as fh:
        fh.write(f'\n[collect.access.backfill_{EID}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg = load_config(e.toml_path, repo_root=tmp_path, env={})
    e._tr = None
    e.write_probes([EID], **{EID: {"api_origin": HOST, "date_field": "Index Date", "rows_path": "@ind_close",
                                   "earliest_date": start, "date_format": "YYYY-MM-DD"}})
    return e


# ------------------------------------------------------------------ the table
def test_shipped_table_appends_one_row_after_the_twenty_and_every_old_hash_holds():
    from investos.backfill.endpoints import load_endpoints, build_url
    eps = load_endpoints(SHIPPED_TABLE)
    order = list(eps)
    assert order[:10] == list(EXISTING_HASHES) and order[10:13] == OLD3 and order[13:20] == T13_NEW
    assert order[20] == EID and len(eps) == 32   # wave 2 appended 11 rows after it
    for eid, h in {**EXISTING_HASHES, **OLD3_HASHES}.items():
        assert eps[eid].row_hash() == h, eid
    ep = eps[EID]
    assert (ep.api_path, ep.rows_path, ep.date_field) == (API, "@ind_close", "Index Date") and ep.is_file
    assert ep.anchor_url == ANCHOR and ep.max_window_days == 1 and ep.status == "to_probe" and ep.requestable
    assert ep.source == f"backfill_{EID}" and ep.group == "nse" and not ep.is_snapshot
    assert (ep.start_date, ep.end_date) == (date(2012, 4, 2), None)     # earliest day verified live
    d = date(2026, 12, 4)
    assert build_url(ep, HOST, d, d) == HOST + "/content/indices/ind_close_all_04122026.csv"


# ------------------------------------------------------------------ the in-file check
def test_the_kind_is_registered():
    from investos.backfill.archives import FILE_KINDS
    assert "@ind_close" in FILE_KINDS


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_a_good_file_reads_rows_and_the_one_day_in_both_line_endings(eol):
    from investos.backfill.archives import parse_file
    assert parse_file("@ind_close", "Index Date", body(date(2026, 12, 4), 169, eol=eol)) == (169, {date(2026, 12, 4)})
    assert parse_file("@ind_close", "Index Date", body(date(2012, 4, 2), 20)) == (20, {date(2012, 4, 2)})


def test_the_day_set_carries_every_rows_date_so_a_mixed_file_is_visible():
    from investos.backfill.archives import parse_file
    mixed = body(date(2026, 12, 4), 25) + body(date(2026, 12, 3), 25).split(b"\n", 1)[1]
    assert parse_file("@ind_close", "Index Date", mixed)[1] == {date(2026, 12, 3), date(2026, 12, 4)}


@pytest.mark.parametrize("bad", [b"<html>x</html>", b"", HEAD.encode() + b"\n",
                                 body(date(2026, 12, 4), 19),                              # under the 20-row floor
                                 b"A,B\n1,2\n", body(date(2026, 12, 4)).replace(b"Index Name", b"Name"),
                                 body(date(2026, 12, 4)).replace(b"04-12-2026", b"-", 1)])   # a row with no usable day
def test_what_is_not_the_file_is_rejected(bad):
    from investos.backfill.archives import parse_file
    with pytest.raises(ValueError):
        parse_file("@ind_close", "Index Date", bad)


def test_rows_read_back_from_stored_bytes_and_zero_for_the_404_page():
    from investos.backfill.archives import file_rows
    assert file_rows("@ind_close", "Index Date", body(date(2026, 12, 4), 40)) == 40
    assert file_rows("@ind_close", "Index Date", HTML404) == 0


# ------------------------------------------------------------------ a night
def test_a_night_downloads_byte_exact_records_a_holiday_as_empty_and_counts_rows(tmp_path):
    e = env(tmp_path)
    site = Site(holidays=["2026-11-26"])
    e.driver.fetch_hook = site
    res = e.run()
    assert res.status == "complete", res.per_endpoint
    assert site.requests == WEEKDAYS and e.driver.n_fetch == 7
    st = e.states(EID)
    assert st[f"{EID}/2026-11-26_2026-11-26"] == "empty" and sorted(st.values()).count("fetched") == 6
    assert [l["rows"] for l in e.events(EID, "fetched")] == [30] * 6
    ent = {x.logical_key: x for x in e.store.entries(f"backfill_{EID}")}
    assert e.store.read_bytes(f"backfill_{EID}", ent[f"{EID}/2026-11-23_2026-11-23"].sha256) == body(date(2026, 11, 23))
    assert e.events(EID, "failed") == [] and all(u.startswith(HOST) for u in e.driver.fetched)


def test_a_file_dated_another_day_fails_and_is_not_stored(tmp_path):
    e = env(tmp_path)
    e.driver.fetch_hook = Site(special={"2026-11-24": body(date(2026, 11, 24), stamp=date(2026, 11, 23))})
    e.run()
    assert e.states(EID)[f"{EID}/2026-11-24_2026-11-24"] == "failed"
    assert f"{EID}/2026-11-24_2026-11-24" not in e.mkeys(EID)


def test_a_short_file_fails_and_an_access_denied_page_is_not_stored(tmp_path):
    e = env(tmp_path)
    e.driver.fetch_hook = Site(special={"2026-11-24": body(date(2026, 11, 24), 5),
                                        "2026-11-25": b"<html>Access Denied</html>"})
    e.run()
    st = e.states(EID)
    assert st[f"{EID}/2026-11-24_2026-11-24"] == "failed" and st[f"{EID}/2026-11-25_2026-11-25"] == "failed"
    assert not {f"{EID}/2026-11-24_2026-11-24", f"{EID}/2026-11-25_2026-11-25"} & set(e.mkeys(EID))


def test_a_403_is_a_block(tmp_path):
    e = env(tmp_path)
    e.driver.fetch_hook = lambda n, u: fetch_ok(b"denied", url=u, status=403, headers={"content-type": "text/plain"})
    assert e.run().status == "blocked"


# ------------------------------------------------------------------ the probe
def test_probe_confirms_with_holidays_among_the_samples(tmp_path):
    e = env(tmp_path, start="2026-11-02")
    site = Site(holidays=["2026-11-02"])
    e.driver.fetch_hook = site
    assert e.probe_run().per_endpoint[EID]["status"] == "confirmed"
    assert 2 <= len(site.requests) <= 8


def test_probe_of_pages_needs_review(tmp_path):
    e = env(tmp_path, start="2026-11-02")
    e.driver.fetch_hook = lambda n, u: fetch_ok(b"<html>x</html>", url=u, headers={"content-type": "text/html"})
    assert e.probe_run().per_endpoint[EID]["status"] == "needs_review"


# ------------------------------------------------------------------ config, spec, report
def test_example_config_has_a_real_browser_access_block():
    text = EXAMPLE_TOML.read_text()
    assert re.search(rf"# \[collect\.access\.backfill_{EID}\]\n# mode = \"real_browser\"\n# daily_cap = 9000", text)


def test_spec_has_the_s1_t17_addendum_and_the_reports_exist():
    t = SPEC.read_text()
    for needle in ("S1-T17", EID, "@ind_close", "PROBE_IND_CLOSE", "2012-04-02", "ind_close_all_{dd}{mm}{yyyy}.csv"):
        assert needle in t, needle
    rep = (REPO / "reports" / "S1-T17" / "PROBE_IND_CLOSE.md").read_text()
    for needle in ("ind_close_all", "2012-04-02", "TRI", "404"):
        assert needle in rep, needle
    assert (REPO / "reports" / "S1-T17" / "BUILD.md").is_file()

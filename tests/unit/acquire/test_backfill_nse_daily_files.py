"""S1-T19: ten more NSE daily archive files (short selling, category turnover, CM/FO volatility, FII derivative stats, price
bands, band changes, surveillance indicator x2, PE) as nightly backfill file endpoints. Same pattern as mto / ind_close_all:
one weekday per window, 404 = empty day. Two new in-file kinds for formats no existing kind handles: `@text_file` (plain
csv/dat text, no day inside) and `@xls_file` (an Excel file by its magic bytes). The day then comes from the URL."""
from __future__ import annotations

import re
from datetime import date

import pytest

from _backfill_helpers import BfEnv, SHIPPED_TABLE, EXAMPLE_TOML, REPO, table_row
from _browser_helpers import fetch_ok
from test_backfill_archives import EXISTING_HASHES, HOST, ANCHOR, HTML404, WEEKDAYS
from test_backfill_nse_files import NEW as T13_NEW, OLD3, OLD3_HASHES

NEW_IDS = ["short_selling", "cat_turnover", "cm_volatility", "fo_volatility", "fii_stats", "price_bands", "band_changes",
           "surv_indicator", "surv_indicator_1", "pe_detail"]
PATHS = {
    "short_selling": ("/archives/equities/shortSelling/shortselling_{dd}{mm}{yyyy}.csv", "@text_file", "2024-01-02"),
    "cat_turnover": ("/archives/equities/cat/cat_turnover_{dd}{mm}{yy}.xls", "@xls_file", "2024-01-02"),
    "cm_volatility": ("/archives/nsccl/volt/CMVOLT_{dd}{mm}{yyyy}.CSV", "@text_file", "2024-01-02"),
    "fo_volatility": ("/archives/nsccl/volt/FOVOLT_{dd}{mm}{yyyy}.csv", "@text_file", "2024-01-02"),
    "fii_stats": ("/content/fo/fii_stats_{dd}-{Mon}-{yyyy}.xls", "@xls_file", "2024-01-02"),
    "price_bands": ("/content/equities/sec_list_{dd}{mm}{yyyy}.csv", "@text_file", "2024-01-02"),
    "band_changes": ("/content/equities/eq_band_changes_{dd}{mm}{yyyy}.csv", "@text_file", "2026-12-04"),
    "surv_indicator": ("/content/cm/REG_IND{dd}{mm}{yy}.csv", "@text_file", "2026-12-04"),
    "surv_indicator_1": ("/content/cm/REG1_IND{dd}{mm}{yy}.csv", "@text_file", "2026-12-04"),
    "pe_detail": ("/content/equities/peDetail/PE_{dd}{mm}{yy}.csv", "@text_file", "2026-12-04"),
}
XLS = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
TEXT = b"Symbol,Security Name,Quantity\nABC,Abc Ltd,100\nXYZ,Xyz Ltd,5\n"


def good(kind):
    return XLS if kind == "@xls_file" else TEXT


def env(tmp_path, eid="short_selling", start="2026-11-19"):
    from investos.core.config import load_config
    api, kind, _ = PATHS[eid]
    row = table_row(eid, page_url=ANCHOR, anchor_url=ANCHOR, api_path=api, params="", date_format="YYYY-MM-DD",
                    max_window_days="1", rows_path=kind, date_field="", start_date=start)
    e = BfEnv(tmp_path, rows=[row])
    with e.toml_path.open("a", encoding="utf-8") as fh:
        fh.write(f'\n[collect.access.backfill_{eid}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg = load_config(e.toml_path, repo_root=tmp_path, env={})
    e._tr = None
    e.write_probes([eid], **{eid: {"api_origin": HOST, "date_field": "", "rows_path": kind, "earliest_date": start,
                                   "date_format": "YYYY-MM-DD"}})
    return e


class Site:
    def __init__(self, kind, holidays=(), special=None):
        from _backfill_helpers import day
        self.kind, self.holidays = kind, {day(h) for h in holidays}
        self.special = special or {}
        self.n = 0

    def __call__(self, n, url):
        self.n += 1
        m = re.search(r"(\d{2})(\d{2})(\d{4})\.csv$", url)
        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
        if d in self.holidays:
            return fetch_ok(HTML404, url=url, status=404, headers={"content-type": "text/html;charset=UTF-8"})
        if d in self.special:
            return fetch_ok(self.special[d], url=url, headers={"content-type": "text/csv"})
        return fetch_ok(good(self.kind), url=url, headers={"content-type": "application/octet-stream"})


# ------------------------------------------------------------------ the table
def test_shipped_table_appends_ten_rows_and_every_old_hash_holds():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(SHIPPED_TABLE)
    order = list(eps)
    assert order[:10] == list(EXISTING_HASHES) and order[10:13] == OLD3 and order[13:20] == T13_NEW
    assert order[20] == "ind_close_all" and order[21] == "sast_reg29" and order[22:32] == NEW_IDS   # S1-T23 merged first
    for eid, h in {**EXISTING_HASHES, **OLD3_HASHES}.items():
        assert eps[eid].row_hash() == h, eid


@pytest.mark.parametrize("eid", NEW_IDS)
def test_each_row_has_its_path_kind_floor_and_the_shared_pattern(eid):
    from investos.backfill.endpoints import load_endpoints
    ep = load_endpoints(SHIPPED_TABLE)[eid]
    api, kind, start = PATHS[eid]
    assert (ep.api_path, ep.rows_path, ep.start_date.isoformat()) == (api, kind, start)
    assert ep.anchor_url == ANCHOR and ep.max_window_days == 1 and ep.status == "to_probe" and ep.requestable
    assert ep.end_date is None and ep.is_file and not ep.is_snapshot and ep.group == "nse" and ep.date_field == ""
    assert "404" in ep.notes


def test_var_is_not_in_the_table_the_n_suffix_is_unproven():
    assert "C_VAR1" not in SHIPPED_TABLE.read_text()


def test_the_mon_placeholder_is_title_case_and_the_upper_one_is_unchanged():
    from investos.backfill.endpoints import load_endpoints, build_url
    eps = load_endpoints(SHIPPED_TABLE)
    d = date(2026, 12, 4)
    assert build_url(eps["fii_stats"], HOST, d, d) == HOST + "/content/fo/fii_stats_04-Dec-2026.xls"
    assert build_url(eps["cat_turnover"], HOST, d, d) == HOST + "/archives/equities/cat/cat_turnover_041226.xls"
    assert build_url(eps["surv_indicator_1"], HOST, d, d) == HOST + "/content/cm/REG1_IND041226.csv"
    assert build_url(eps["cm_volatility"], HOST, d, d) == HOST + "/archives/nsccl/volt/CMVOLT_04122026.CSV"
    assert build_url(eps["bhav_legacy"], HOST, date(2015, 1, 2), date(2015, 1, 2)).endswith("/2015/JAN/cm02JAN2015bhav.csv.zip")


# ------------------------------------------------------------------ the in-file checks
def test_kinds_are_registered():
    from investos.backfill.archives import FILE_KINDS
    assert "@text_file" in FILE_KINDS and "@xls_file" in FILE_KINDS


def test_text_file_reads_lines_and_carries_no_day():
    from investos.backfill.archives import parse_file
    assert parse_file("@text_file", "", TEXT) == (3, set())
    assert parse_file("@text_file", "", TEXT.replace(b"\n", b"\r\n"))[0] == 3
    assert parse_file("@text_file", "", b"20,1,SYM,EQ,10,5,50.0\n")[0] == 1


@pytest.mark.parametrize("bad", [b"", b"  \n\n", b"<html>Access Denied</html>", HTML404, b"\xff\xfe\x00\x01"])
def test_text_file_rejects_pages_empty_and_binary(bad):
    from investos.backfill.archives import parse_file
    with pytest.raises(ValueError):
        parse_file("@text_file", "", bad)


def test_xls_file_accepts_ole2_and_xlsx_zip_and_counts_one():
    from investos.backfill.archives import parse_file
    assert parse_file("@xls_file", "", XLS) == (1, set())
    assert parse_file("@xls_file", "", b"PK\x03\x04" + b"\x00" * 600)[1] == set()


@pytest.mark.parametrize("bad", [b"", b"<html>x</html>", HTML404, TEXT, XLS[:100], b"Symbol,a\n" + b"x" * 700])
def test_xls_file_rejects_pages_text_and_stubs(bad):
    from investos.backfill.archives import parse_file
    with pytest.raises(ValueError):
        parse_file("@xls_file", "", bad)


def test_file_rows_is_zero_for_the_404_page():
    from investos.backfill.archives import file_rows
    assert file_rows("@text_file", "", HTML404) == 0 and file_rows("@xls_file", "", HTML404) == 0
    assert file_rows("@text_file", "", TEXT) == 3


# ------------------------------------------------------------------ a night
@pytest.mark.parametrize("eid", ["short_selling", "cat_turnover", "fii_stats"])
def test_a_night_stores_bytes_exact_and_records_a_holiday_as_empty(tmp_path, eid):
    e = env(tmp_path, eid)
    kind = PATHS[eid][1]
    site = Site(kind, holidays=["2026-11-26"] if kind == "@text_file" else [])
    if kind == "@xls_file":
        def site(n, url, _s=Site(kind)):
            if "26112026" in url or "26-Nov-2026" in url or "261126" in url:
                return fetch_ok(HTML404, url=url, status=404, headers={"content-type": "text/html"})
            return fetch_ok(XLS, url=url, headers={"content-type": "application/vnd.ms-excel"})
    e.driver.fetch_hook = site
    res = e.run()
    assert res.status == "complete", res.per_endpoint
    st = e.states(eid)
    assert st[f"{eid}/2026-11-26_2026-11-26"] == "empty" and sorted(st.values()).count("fetched") == 6
    ent = e.store.entries(f"backfill_{eid}")
    assert ent and e.store.read_bytes(f"backfill_{eid}", ent[0].sha256) == good(kind)
    assert e.events(eid, "failed") == [] and all(u.startswith(HOST) for u in e.driver.fetched)


def test_an_access_denied_page_fails_and_is_not_stored(tmp_path):
    e = env(tmp_path, "short_selling")
    e.driver.fetch_hook = Site("@text_file", special={date(2026, 11, 24): b"<html>Access Denied</html>"})
    e.run()
    assert e.states("short_selling")["short_selling/2026-11-24_2026-11-24"] == "failed"
    assert "short_selling/2026-11-24_2026-11-24" not in e.mkeys("short_selling")


def test_a_403_is_a_block(tmp_path):
    e = env(tmp_path, "price_bands")
    e.driver.fetch_hook = lambda n, u: fetch_ok(b"denied", url=u, status=403, headers={"content-type": "text/plain"})
    assert e.run().status == "blocked"


def test_probe_confirms_a_text_file_endpoint(tmp_path):
    e = env(tmp_path, "cm_volatility", start="2026-11-02")
    e.driver.fetch_hook = Site("@text_file", holidays=["2026-11-02"])
    assert e.probe_run().per_endpoint["cm_volatility"]["status"] == "confirmed"


# ------------------------------------------------------------------ config and report
def test_example_config_has_an_access_block_per_new_row():
    text = EXAMPLE_TOML.read_text()
    for eid in NEW_IDS:
        assert re.search(rf"# \[collect\.access\.backfill_{eid}\]\n# mode = \"real_browser\"\n# daily_cap = 9000", text), eid


def test_build_report_exists_with_budget_and_var_note():
    t = (REPO / "reports" / "S1-T19" / "BUILD.md").read_text()
    for needle in ("S1-T19", "C_VAR1", "to_probe", "requests per night", "@xls_file", "@text_file", "{Mon}"):
        assert needle in t, needle

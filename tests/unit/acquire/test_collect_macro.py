"""S1-T22: honest-GET macro / public collectors (MOSPI CPI, OEA WPI, CGA, PPAC, coal ministry, AMFI market-cap lists,
FADA, IBBI, EIA WTI) in src/investos/acquire/gov_macro.py. investos imports happen inside functions so each test fails
individually while the module is absent. Fake transport, no network. Page shapes come from the live probes of 5 Dec 2026."""
from __future__ import annotations

import io
import json
import os
import tomllib
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from _collector_helpers import resp
from _s1_helpers import HOSTNAME, S1Env

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "src" / "investos" / "acquire" / "gov_macro.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
NOW = datetime(2026, 12, 5, 4, 47, tzinfo=timezone.utc)          # 10:17 IST, Sat 5 Dec 2026
TODAY = "2026-12-05"
RDAY = date.fromisoformat(TODAY)
HOSTS = {h: 1.0 for h in ("api.mospi.gov.in", "eaindustry.nic.in", "cga.nic.in", "ppac.gov.in", "coal.gov.in",
                          "www.amfiindia.com", "portal.amfiindia.com", "fada.in", "ibbi.gov.in", "www.eia.gov")}
SOURCES = ("macro_index", "mospi_cpi", "oea_wpi", "cga_accounts", "ppac_consumption", "coal_msg", "amfi_mcap",
           "fada_press", "ibbi_pa", "eia_wti")

L_OEA = "https://eaindustry.nic.in/download_data_2223.asp"
L_PPAC = "https://ppac.gov.in/consumption/products-wise"
L_COAL = "https://coal.gov.in/public-information/monthly-statistics-at-glance"
L_AMFI = "https://www.amfiindia.com/otherdata/categorisation-of-stocks"
L_FADA = "https://fada.in/press-release-list.php"
OEA_WPI = "https://eaindustry.nic.in/indx_download_2223/wpi_monthly_index_202611.xlsx"
OEA_OLD = "https://eaindustry.nic.in/indx_download_7071/index_7071.xls"
OEA_ICI = "https://eaindustry.nic.in/eight_core_infra/Core%20Industries%202004-05.xlsx"
PPAC_X = "https://ppac.gov.in/download.php?file=reports/1793962806_PT%20Consumption.xlsx"
COAL_OCT = "https://coal.gov.in/sites/default/files/2026-11/msg-oct26_0.pdf"
COAL_SEP = "https://coal.gov.in/sites/default/files/2026-10/msg-sept26.pdf"
MCAP_JUN26 = "https://portal.amfiindia.com/spages/AverageMarketCapitalization30Jun2026.xlsx"
MCAP_DEC25 = "https://www.amfiindia.com/Themes/Theme1/downloads/AverageMarketCapitalization31Dec2025.xlsx"
MCAP_2020 = "https://www.amfiindia.com/Themes/Theme1/downloads/Average%20Market%20Capitalization%20of%20Listed%20Companies%20during%20Jan%20-%20Jun%202020_Final.xlsx"
FADA_A = "https://fada.in/images/press-release/16ac46ad2e0388FADA%20Releases%20September%202026%20Vehicle%20Retail%20Data.pdf"
FADA_B = "https://fada.in/images/press-release/16ad896132aebfFADA_Press_Release_Navratri'26_(Provisional).pdf"
EIA = "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls"
IBBI = "https://ibbi.gov.in/public-announcement"


def xlsx() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/sharedStrings.xml", "x" * 6000)
    return b.getvalue()


def xls(n=9000) -> bytes:
    return bytes.fromhex("d0cf11e0a1b11ae1") + b"\x00" * n


def pdf(n=4000) -> bytes:
    return b"%PDF-1.7\n" + b"0" * n


OEA_PAGE = (b'<a href="indx_download_2223/wpi_monthly_index_202611.xlsx">w</a>'
            b'<a href="indx_download_2223/wpi_monthly_index_202611.xlsx">dup</a>'
            b'<a href="indx_download_7071/index_7071.xls">o</a><a href="eight_core_infra/Core Industries 2004-05.xlsx">c</a>'
            b'<a href="press_release/press_release_202610.pdf">p</a><a href="uploaded_files/wpi/WPI_Manual.pdf">m</a>')
PPAC_PAGE = (b'<a href="https://ppac.gov.in/download.php?file=menu/1796124665_WEB_UPLOAD_FLASH_REPORT_NOV26.pdf">f</a>'
             b'<a href="https://ppac.gov.in/download.php?file=reports/1793962806_PT Consumption.xlsx">x</a>')
COAL_PAGE = (b'<a href="https://coal.gov.in/sites/default/files/2024-03/15-03-2024csr.pdf">Photo</a>'
             b'<a href="/sites/default/files/2026-11/msg-oct26_0.pdf">Downloads</a>'
             b'<a href="/sites/default/files/2026-10/msg-sept26.pdf">Downloads</a>')
AMFI_PAGE = ('<a href="https://portal.amfiindia.com/spages/AverageMarketCapitalization30Jun2026.pdf">p</a>'
             f'<a href="{MCAP_JUN26}">x</a><a href="{MCAP_DEC25}">x</a><a href="{MCAP_2020}">x</a>'
             '<a href="https://www.amfiindia.com/Themes/Theme1/downloads/other_report.xlsx">no</a>').encode()
AMFI_PAGE_JSON = AMFI_PAGE.replace(b"/", b"\\/")
FADA_PAGE = ('<a href="images/press-release/16ac46ad2e0388FADA Releases September 2026 Vehicle Retail Data.pdf">Download</a>'
             "<a href=\"images/press-release/16ad896132aebfFADA_Press_Release_Navratri'26_(Provisional).pdf\">Download</a>"
             '<a href="press-release-list.php?page=1">1</a><a href="press-release-list.php?page=6">6</a>'
             '<a href="images/other/logo.png">l</a>').encode()
IBBI_ROWS = "".join(f"<tr><td>Public Announcement of CIRP</td><td>0{d}-12-2026</td><td>0{d}-11-2026</td></tr>" for d in range(1, 6))
IBBI_PAGE = (f"<table><tr><th>Type of PA</th></tr>{IBBI_ROWS}</table>"
             '<a href="/public-announcement?page=2">2</a><a href="/public-announcement?page=756">&gt;&gt;</a>').encode()
CPI_JSON = json.dumps({"data": [{"baseyear": "2012", "year": 2026, "month": "October", "state": "All India",
                                 "sector": "Combined", "group": "General", "subgroup": "General Index", "index": "200.1",
                                 "inflation": "3.1", "status": "P"}] * 3}).encode()
CPI_EMPTY = b'{"data":[],"msg":"No Data Found","statusCode":true}'
CGA_HTML = b"<html><body><table><tr><td>Receipts</td></tr></table>" + b"x" * 3000 + b"</body></html>"
PAGES = {"oea": (L_OEA, OEA_PAGE), "ppac": (L_PPAC, PPAC_PAGE), "coal": (L_COAL, COAL_PAGE),
         "amfi_mcap": (L_AMFI, AMFI_PAGE), "fada": (L_FADA, FADA_PAGE)}


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, hosts=HOSTS)
    env.now = NOW
    return env


def kw(e) -> dict:
    return dict(transport=e.transport, manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper,
                wall_clock=e.wall, hostname=lambda: HOSTNAME)


def script_pages(e):
    for _, (u, b) in PAGES.items():
        e.transport.set(u, resp(200, b))
    for s in ("1112", "0405", "9394", "8182"):
        e.transport.set(f"https://eaindustry.nic.in/download_data_{s}.asp", resp(200, b"<a href=\"x.pdf\">x</a>" + OEA_PAGE))


def script_files(e):
    for u in (OEA_WPI, OEA_OLD, OEA_ICI, PPAC_X, MCAP_JUN26, MCAP_DEC25, MCAP_2020):
        e.transport.set(u, resp(200, xls() if u.endswith(".xls") else xlsx()))
    for u in (COAL_OCT, COAL_SEP, FADA_A, FADA_B):
        e.transport.set(u, resp(200, pdf()))


def called(e):
    return [c["url"] for c in e.transport.calls]


# ================================================================== B1 identity
@pytest.mark.parametrize("cls_name,source", [
    ("MacroIndexCollector", "macro_index"), ("MospiCpiCollector", "mospi_cpi"), ("OeaWpiCollector", "oea_wpi"),
    ("CgaAccountsCollector", "cga_accounts"), ("PpacConsumptionCollector", "ppac_consumption"),
    ("CoalMsgCollector", "coal_msg"), ("AmfiMcapCollector", "amfi_mcap"), ("FadaPressCollector", "fada_press"),
    ("IbbiAnnouncementCollector", "ibbi_pa"), ("EiaWtiCollector", "eia_wti")])
def test_B1_identity(cls_name, source):
    from investos.acquire import gov_macro
    from investos.acquire.base import AccessMode
    cls = getattr(gov_macro, cls_name)
    assert cls.source == source and cls.source_version == f"{source.replace('_', '-')}-v1"
    assert cls.access_mode is AccessMode.HONEST and cls.date_keyed is False and cls.date_check_waiver is None
    assert cls.archive is False and cls.page_limit is None and dict(cls.extra_headers) == {}
    assert gov_macro.MACRO_SOURCES == SOURCES


# ================================================================== B2 extraction
def keys_of(code, body):
    from investos.acquire.gov_macro import extract_files
    return {f.key: f for f in extract_files(code, body)}


def test_B2_oea_workbooks_only_deduplicated_and_encoded():
    fs = keys_of("oea", OEA_PAGE)
    assert set(fs) == {"oea/indx_download_2223/wpi_monthly_index_202611.xlsx", "oea/indx_download_7071/index_7071.xls",
                       "oea/eight_core_infra/Core Industries 2004-05.xlsx"}
    assert fs["oea/indx_download_2223/wpi_monthly_index_202611.xlsx"].url == OEA_WPI
    assert fs["oea/eight_core_infra/Core Industries 2004-05.xlsx"].url == OEA_ICI
    assert fs["oea/indx_download_7071/index_7071.xls"].kind == "xls"


def test_B2_ppac_reports_xlsx_only():
    fs = keys_of("ppac", PPAC_PAGE)
    assert set(fs) == {"ppac/1793962806"} and fs["ppac/1793962806"].url == PPAC_X and fs["ppac/1793962806"].kind == "xlsx"


def test_B2_coal_msg_pdfs_only():
    fs = keys_of("coal", COAL_PAGE)
    assert set(fs) == {"coal/2026-11/msg-oct26_0", "coal/2026-10/msg-sept26"}
    assert fs["coal/2026-11/msg-oct26_0"].url == COAL_OCT and fs["coal/2026-11/msg-oct26_0"].kind == "pdf"


@pytest.mark.parametrize("body", [AMFI_PAGE, AMFI_PAGE_JSON])
def test_B2_amfi_mcap_workbooks_with_market_cap_names(body):
    fs = keys_of("amfi_mcap", body)
    assert len(fs) == 3 and {f.url for f in fs.values()} == {MCAP_JUN26, MCAP_DEC25, MCAP_2020}
    assert all(f.kind == "xlsx" for f in fs.values())


def test_B2_fada_pdfs_with_spaces_and_apostrophes():
    fs = keys_of("fada", FADA_PAGE)
    assert len(fs) == 2 and {f.url for f in fs.values()} == {FADA_A, FADA_B}


def test_B2_pager_maxima():
    from investos.acquire.gov_macro import fada_max_page, ibbi_max_page
    assert fada_max_page(FADA_PAGE) == 6 and ibbi_max_page(IBBI_PAGE) == 756
    assert fada_max_page(b"x") == 0 and ibbi_max_page(b"x") == 1


def test_B2_empty_page_gives_nothing():
    from investos.acquire.gov_macro import INDEX_CODES, extract_files
    for code in INDEX_CODES:
        assert extract_files(code, b"<html>script only</html>") == []


# ================================================================== B3 index
def run_index(e, code, page, body, status=200):
    from investos.acquire.base import RunRange
    from investos.acquire.gov_macro import MacroIndexCollector
    c = e.make(MacroIndexCollector, codes=[code], pages={code: [page]})
    key = f"{code}/{page}/{TODAY}"
    e.transport.set(c.url(key), resp(status, body))
    return c.run(RunRange(RDAY, RDAY)), key, c


def test_B3_index_urls_and_byte_exact(e):
    r, key, c = run_index(e, "fada", "0", FADA_PAGE)
    assert c.url(key) == L_FADA and r.outcomes[key].value == "fetched"
    assert [p.read_bytes() for p in e.raw_files()] == [FADA_PAGE]
    assert c.url("fada/3/" + TODAY) == L_FADA + "?page=3"
    assert c.url("oea/1112/" + TODAY) == "https://eaindustry.nic.in/download_data_1112.asp"


@pytest.mark.planted
@pytest.mark.parametrize("body,status", [(b"<html>JS only</html>", 200), (FADA_PAGE, 404)])
def test_B3_bad_index_is_unreadable_and_not_stored(e, body, status):
    r, key, _ = run_index(e, "fada", "0", body, status)
    assert r.outcomes[key].value == "unreadable" and e.raw_files() == []


# ================================================================== B4 direct sources
def run_one(e, cls_name, key, body, status=200, rday=RDAY, **ckw):
    from investos.acquire import gov_macro
    from investos.acquire.base import RunRange
    c = e.make(getattr(gov_macro, cls_name), **ckw)
    e.transport.set(c.url(key), resp(status, body))
    return c.run(RunRange(rday, rday)), c


def test_B4_cpi_url_empty_year_and_bad_body(e):
    r, c = run_one(e, "MospiCpiCollector", "cpi/2026/" + TODAY, CPI_JSON)
    assert c.url("cpi/2026/" + TODAY) == "https://api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year=2026"
    assert c.url("cpi/2019") == "https://api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year=2019"
    assert r.outcomes["cpi/2026/" + TODAY].value == "fetched" and [p.read_bytes() for p in e.raw_files()] == [CPI_JSON]
    r2, _ = run_one(e, "MospiCpiCollector", "cpi/2030", CPI_EMPTY, years=[2030])
    assert r2.outcomes["cpi/2030"].value == "fetched_empty"
    r3, _ = run_one(e, "MospiCpiCollector", "cpi/2025", b"<html>error</html>", years=[2025])
    assert r3.outcomes["cpi/2025"].value == "unreadable"


def test_B4_cga_url_fiscal_year_and_not_published(e):
    from investos.acquire.gov_macro import CgaAccountsCollector
    c = e.make(CgaAccountsCollector)
    assert c.url("cga/Oct2026") == "https://cga.nic.in/writereaddata/MonthAccount/Oct2026/DATA2627.htm"
    assert c.url("cga/Mar2026") == "https://cga.nic.in/writereaddata/MonthAccount/Mar2026/DATA2526.htm"
    r, _ = run_one(e, "CgaAccountsCollector", "cga/Oct2026", CGA_HTML, months=["cga/Oct2026"])
    assert r.outcomes["cga/Oct2026"].value == "fetched"
    r2, _ = run_one(e, "CgaAccountsCollector", "cga/Nov2026", b"404 - File or directory not found.", 404, months=["cga/Nov2026"])
    assert r2.outcomes["cga/Nov2026"].value == "missing_holiday"
    r3, _ = run_one(e, "CgaAccountsCollector", "cga/Sep2026", b"<html>no tables</html>", months=["cga/Sep2026"])
    assert r3.outcomes["cga/Sep2026"].value == "unreadable"


def test_B4_ibbi_urls_and_check(e):
    from investos.acquire.gov_macro import IbbiAnnouncementCollector
    c = e.make(IbbiAnnouncementCollector)
    assert c.url("p1/" + TODAY) == IBBI and c.url("p3/" + TODAY) == IBBI + "?page=3" and c.url("page/9") == IBBI + "?page=9"
    r, _ = run_one(e, "IbbiAnnouncementCollector", "p1/" + TODAY, IBBI_PAGE, only_keys=["p1/" + TODAY])
    assert r.outcomes["p1/" + TODAY].value == "fetched"
    r2, _ = run_one(e, "IbbiAnnouncementCollector", "page/5", b"<html>blank</html>", pages=[5])
    assert r2.outcomes["page/5"].value == "unreadable"


def test_B4_eia_xls_checked(e):
    good = xls(150_000)
    r, c = run_one(e, "EiaWtiCollector", "wti/" + TODAY, good)
    assert c.url("wti/" + TODAY) == EIA and r.outcomes["wti/" + TODAY].value == "fetched"
    r2, _ = run_one(e, "EiaWtiCollector", "wti/2026-12-04", b"<html>" + b"x" * 200_000, rday=date(2026, 12, 4))
    assert r2.outcomes["wti/2026-12-04"].value == "unreadable"


@pytest.mark.planted
@pytest.mark.parametrize("cls_name,f,body,status", [
    ("OeaWpiCollector", ("oea", "a.xlsx", OEA_WPI, "xlsx"), xls(), 200),
    ("OeaWpiCollector", ("oea", "a.xlsx", OEA_WPI, "xlsx"), xlsx(), 404),
    ("OeaWpiCollector", ("oea", "a.xlsx", OEA_WPI, "xlsx"), b"PK", 200),
    ("CoalMsgCollector", ("coal", "a", COAL_OCT, "pdf"), b"<html>" + b"x" * 5000, 200),
    ("CoalMsgCollector", ("coal", "a", COAL_OCT, "pdf"), b"%PDF", 200),
])
def test_B4_bad_file_not_stored(e, cls_name, f, body, status):
    from investos.acquire.gov_macro import MacroFile
    mf = MacroFile(*f)
    r, _ = run_one(e, cls_name, mf.key, body, status, files=[mf])
    assert r.outcomes[mf.key].value == "unreadable" and e.raw_files() == []


# ================================================================== B5 daily
def test_B5_daily_runs_every_source_once(e):
    from investos.acquire import gov_macro
    script_pages(e)
    script_files(e)
    e.transport.set("https://api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year=2026", resp(200, CPI_JSON))
    e.transport.set(IBBI, resp(200, IBBI_PAGE))
    for n in (2, 3):
        e.transport.set(f"{IBBI}?page={n}", resp(200, IBBI_PAGE))
    e.transport.set(EIA, resp(200, xls(150_000)))
    e.transport.set("https://cga.nic.in/writereaddata/MonthAccount/Nov2026/DATA2627.htm", resp(200, CGA_HTML))
    e.transport.set("https://cga.nic.in/writereaddata/MonthAccount/Dec2026/DATA2627.htm", resp(404, b"nf"))
    out = gov_macro.run_macro_daily(e.cfg, now=e.now, **kw(e))
    assert {"macro_index", "mospi_cpi", "oea_wpi", "cga_accounts", "ppac_consumption", "coal_msg", "amfi_mcap",
            "fada_press", "ibbi_pa", "eia_wti"} <= set(out)
    urls = called(e)
    assert len(urls) == len(set(urls))
    for u in (L_OEA, L_PPAC, L_COAL, L_AMFI, L_FADA, OEA_WPI, PPAC_X, COAL_OCT, MCAP_JUN26, FADA_A, EIA):
        assert u in urls


def test_B5_daily_second_run_makes_no_request(e):
    from investos.acquire import gov_macro
    script_pages(e)
    script_files(e)
    gov_macro.run_macro_daily(e.cfg, now=e.now, sources=["oea_wpi", "ppac_consumption"], **kw(e))
    n = e.transport.n()
    gov_macro.run_macro_daily(e.cfg, now=e.now, sources=["oea_wpi", "ppac_consumption"], **kw(e))
    assert e.transport.n() == n


def test_B5_daily_file_cap_and_subset_and_unknown(e, monkeypatch):
    from investos.acquire import gov_macro
    script_pages(e)
    script_files(e)
    monkeypatch.setattr(gov_macro, "DAILY_FILE_CAP", 1)
    out = gov_macro.run_macro_daily(e.cfg, now=e.now, sources=["amfi_mcap"], **kw(e))
    assert set(out) == {"macro_index", "amfi_mcap"}
    assert [u for u in called(e) if u.endswith(".xlsx")] == [MCAP_JUN26]
    assert called(e)[0] == L_AMFI
    with pytest.raises(ValueError):
        gov_macro.run_macro_daily(e.cfg, now=e.now, sources=["nope"], **kw(e))


def test_B5_block_aborts_the_run(e):
    from investos.acquire import gov_macro
    script_pages(e)
    script_files(e)
    e.transport.set(L_PPAC, resp(403, b"Access Denied"))
    out = gov_macro.run_macro_daily(e.cfg, now=e.now, sources=["ppac_consumption"], **kw(e))
    assert out["macro_index"].status == "aborted" and PPAC_X not in called(e)


# ================================================================== B6 history
def test_B6_history_bounded_resumable_and_ledgered(e):
    from investos.acquire import gov_macro
    from investos.acquire.gov import WindowLedger
    script_pages(e)
    script_files(e)
    r = gov_macro.run_macro_history(e.cfg, now=e.now, max_files=3, sources=["oea_wpi", "coal_msg"], **kw(e))
    assert r.todo_keys == 5 and r.groups_run == 3 and r.stopped is None
    got = [u for u in called(e) if u.endswith((".xls", ".xlsx", ".pdf")) and "/download_data" not in u]
    assert len(got) == 3
    assert len(WindowLedger(e.cfg, "oea_wpi").read()) + len(WindowLedger(e.cfg, "coal_msg").read()) == 3
    r2 = gov_macro.run_macro_history(e.cfg, now=e.now, max_files=50, sources=["oea_wpi", "coal_msg"], **kw(e))
    got2 = [u for u in called(e) if u.endswith((".xls", ".xlsx", ".pdf")) and "/download_data" not in u]
    assert r2.todo_keys == 2 and len(got2) == 5 and len(set(got2)) == 5
    assert gov_macro.run_macro_history(e.cfg, now=e.now, sources=["oea_wpi", "coal_msg"], **kw(e)).todo_keys == 0


def test_B6_history_walks_fada_and_ibbi_pages_and_cpi_years(e):
    from investos.acquire import gov_macro
    script_pages(e)
    script_files(e)
    for n in range(1, 7):
        e.transport.set(f"{L_FADA}?page={n}", resp(200, FADA_PAGE))
    r = gov_macro.run_macro_history(e.cfg, now=e.now, dry_run=True, sources=["mospi_cpi", "ibbi_pa"], **kw(e))
    assert r.http_calls == 0 and e.transport.n() == 0
    assert r.todo_keys >= 15                                    # CPI years 2011..2025 at least
    e.transport.set(IBBI, resp(200, IBBI_PAGE))
    r2 = gov_macro.run_macro_history(e.cfg, now=e.now, sources=["fada_press"], max_files=0, **kw(e))
    assert all(f"{L_FADA}?page={n}" in called(e) for n in range(1, 7))
    assert r2.http_calls >= 7


def test_B6_failed_file_retried_and_bad_ledger_refuses(e):
    from investos.acquire import gov_macro
    from investos.acquire.gov import GovLedgerError, WindowLedger
    script_pages(e)
    script_files(e)
    e.transport.set(COAL_OCT, resp(404, b"nope"))
    gov_macro.run_macro_history(e.cfg, now=e.now, max_files=50, sources=["coal_msg"], **kw(e))
    assert "coal/2026-11/msg-oct26_0" not in WindowLedger(e.cfg, "coal_msg").read()
    e.transport.set(COAL_OCT, resp(200, pdf()))
    gov_macro.run_macro_history(e.cfg, now=e.now, max_files=50, sources=["coal_msg"], **kw(e))
    assert "coal/2026-11/msg-oct26_0" in WindowLedger(e.cfg, "coal_msg").read()
    p = Path(e.cfg.zones["ledger"]) / "gov" / "coal_msg.windows.jsonl"
    p.write_text("garbage\n")
    n = e.transport.n()
    with pytest.raises(GovLedgerError):
        gov_macro.run_macro_history(e.cfg, now=e.now, sources=["coal_msg"], **kw(e))
    assert e.transport.n() == n


def test_B6_cga_history_months_skip_the_last_two(e):
    from investos.acquire import gov_macro
    r = gov_macro.run_macro_history(e.cfg, now=e.now, dry_run=True, sources=["cga_accounts"], **kw(e))
    keys = gov_macro.cga_history_keys(RDAY)
    assert keys[0] == "cga/Oct2026" and keys[-1] == "cga/Apr2019" and "cga/Nov2026" not in keys
    assert r.todo_keys == len(keys)


# ================================================================== B7 dry run, smoke
def test_B7_dry_run_no_request_no_file(e):
    from investos.acquire import gov_macro
    plan = gov_macro.run_macro_daily(e.cfg, now=e.now, dry_run=True, **kw(e))
    assert f"eia_wti" in plan and plan["eia_wti"] == ["wti/" + TODAY] and plan["ibbi_pa"] == [f"p{n}/{TODAY}" for n in (1, 2, 3)]
    assert plan["mospi_cpi"] == ["cpi/2026/" + TODAY] and plan["cga_accounts"] == ["cga/Nov2026", "cga/Dec2026"]
    assert e.transport.n() == 0 and e.raw_files() == [] and not (e.ledger / "gov").exists()


def test_B7_smoke_one_request_each_and_classifies_block(e):
    from investos.acquire import gov_macro
    script_pages(e)
    e.transport.set("https://api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year=2026", resp(200, CPI_JSON))
    e.transport.set("https://cga.nic.in/writereaddata/MonthAccount/Nov2026/DATA2627.htm", resp(200, CGA_HTML))
    e.transport.set(IBBI, resp(200, IBBI_PAGE))
    e.transport.set(EIA, resp(403, b"Denied"))
    out = gov_macro.run_macro_smoke(e.cfg, now=e.now, **kw(e))
    assert set(out) == set(SOURCES) - {"macro_index"}
    assert out["oea_wpi"] == "ok" and out["mospi_cpi"] == "ok" and out["eia_wti"] == "needs real browser"
    assert len(called(e)) == len(set(called(e))) <= 10


# ================================================================== B8 CLI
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
    from investos.acquire import gov, gov_macro, gov_mf
    monkeypatch.setattr(gov, "run_daily", lambda cfg, **k: env.calls.append(("daily", k.get("sources"))) or {})
    monkeypatch.setattr(gov, "run_history", lambda cfg, **k: env.calls.append(("history", k.get("max_windows"))) or None)
    monkeypatch.setattr(gov_mf, "run_mf_daily", lambda cfg, **k: env.calls.append(("mf_daily", k.get("sources"))) or {})
    monkeypatch.setattr(gov_mf, "run_mf_history", lambda cfg, **k: env.calls.append(("mf_history", k.get("sources"))) or
                        gov_mf.HistoryResult(0, 0, 0, 0, None))
    monkeypatch.setattr(gov_macro, "run_macro_daily",
                        lambda cfg, **k: env.calls.append(("macro_daily", k.get("sources"), k.get("dry_run"))) or {})
    monkeypatch.setattr(gov_macro, "run_macro_history",
                        lambda cfg, **k: env.calls.append(("macro_history", k.get("sources"), k.get("max_files"))) or
                        gov.HistoryResult(0, 0, 0, 0, None))
    monkeypatch.setattr(gov_macro, "run_macro_smoke", lambda cfg, **k: env.calls.append(("macro_smoke",)) or {"oea_wpi": "ok"})
    monkeypatch.setattr(gov, "run_smoke", lambda cfg, **k: env.calls.append(("smoke",)) or {"rbi_rates": "ok"})
    return env


def cmd(*a):
    from investos.cli import main
    return main(["collect", "gov", *a])


def test_B8_default_daily_and_history_include_macro_last(cli):
    assert cmd() == 0
    assert cli.calls == [("daily", None), ("mf_daily", None), ("macro_daily", None, False)]
    cli.calls.clear()
    assert cmd("--history") == 0
    assert cli.calls == [("history", 5), ("mf_history", None), ("macro_history", None, 40)]


def test_B8_macro_sources_route_only_to_macro(cli):
    assert cmd("--source", "oea_wpi") == 0 and cli.calls == [("macro_daily", ["oea_wpi"], False)]
    cli.calls.clear()
    assert cmd("--source", "macro", "--dry-run") == 0 and cli.calls == [("macro_daily", None, True)]
    cli.calls.clear()
    assert cmd("--history", "--source", "mospi_cpi", "--max-windows", "7") == 0
    assert cli.calls == [("macro_history", ["mospi_cpi"], 7)]


def test_B8_smoke_runs_macro_smoke_too(cli):
    assert cmd("--smoke") == 0 and cli.calls == [("smoke",), ("macro_smoke",)]


@pytest.mark.planted
@pytest.mark.parametrize("args", [("--smoke", "--source", "eia_wti"), ("--source", "macro_nope"),
                                  ("--daily", "--history", "--source", "macro")])
def test_B8_usage_errors_exit_2_and_do_nothing(cli, args):
    assert cmd(*args) == 2 and cli.calls == [] and cli.gets == []


# ================================================================== B9 static
def test_B9_registry_lists_the_macro_adapters():
    from investos.acquire.registry import adapters, waived_adapters
    names = {c.source for c in adapters()}
    assert set(SOURCES) <= names
    assert not [s for s, _ in waived_adapters() if s in SOURCES]


def test_B9_example_config_comments_and_host_intervals():
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in SOURCES:
        assert f"# [collect.access.{s}]" in raw, s
        assert s not in t.get("collect", {}).get("access", {})
    for h in HOSTS:
        assert t["rate_limits"]["hosts"][h] >= 1.0, h


def test_B9_module_uses_no_parser_library():
    src = SRC.read_text()
    for banned in ("import csv", "import xml", "html.parser", "bs4", "lxml", "openpyxl", "pandas", "xlrd", "pdfminer"):
        assert banned not in src, banned

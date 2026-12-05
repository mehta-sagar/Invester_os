"""S1-T12: mutual-fund portfolio files and AMFI monthly note (spec collect_gov, S1-T12 addendum). investos imports happen
inside functions so each test fails individually while src/investos/acquire/gov_mf.py is absent. Fake transport, no network."""
from __future__ import annotations

import io
import os
import re
import tomllib
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from _collector_helpers import resp
from _s1_helpers import HOSTNAME, S1Env

REPO = Path(__file__).resolve().parents[3]
MF_SRC = REPO / "src" / "investos" / "acquire" / "gov_mf.py"
EXAMPLE_TOML = REPO / "config" / "investos.example.toml"
NOW = datetime(2026, 12, 5, 4, 47, tzinfo=timezone.utc)          # 10:17 IST, Sat 5 Dec 2026
TODAY = "2026-12-05"
HOSTS = {h: 1.0 for h in ("www.amfiindia.com", "portal.amfiindia.com", "www.sbimf.com", "mf.nipponindiaim.com",
                          "www.hdfcfund.com", "files.hdfcfund.com", "www.miraeassetmf.co.in")}

L_AMFI = "https://www.amfiindia.com/research-information/amfi-data"
L_SBI = "https://www.sbimf.com/portfolios"
L_NIP = "https://mf.nipponindiaim.com/investor-service/downloads/factsheet-portfolio-and-other-disclosures"
L_HDFC = "https://www.hdfcfund.com/statutory-disclosure/portfolio/monthly-portfolio"
L_MIRAE = "https://www.miraeassetmf.co.in/downloads/portfolio"

NOTE = lambda mon, y: f"https://portal.amfiindia.com/spages/am{mon}{y}repo.xls"            # noqa: E731
SBI_NOV = "https://www.sbimf.com/docs/default-source/scheme-portfolios/all-schemes-monthly-portfolio---as-on-30th-november-2026.xlsx?sfvrsn=aa11_2"
SBI_OCT = "https://www.sbimf.com/docs/default-source/scheme-portfolios/all-schemes-monthly-portfolio---as-on-31st-october-2026.xlsx?sfvrsn=95fe7a7e_2"
SBI_JAN23 = "https://www.sbimf.com/docs/default-source/scheme-portfolios/all-schemes-monthly-portfolio---as-on-31st-january-2023.xlsx?sfvrsn=d1e53b07_8"
NIP_NOV = "https://mf.nipponindiaim.com/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-30-Nov-26.xls"
NIP_JUL = "https://mf.nipponindiaim.com/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-31-July-26.xls"
NIP_OCT12 = "https://mf.nipponindiaim.com/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-31-Oct-12.xls"
HDFC_VAL = "https://files.hdfcfund.com/s3fs-public/2026-11/Monthly%20HDFC%20Value%20Fund%20-%2031%20October%202026.xlsx?VersionId=v1e.7sQq_Q2w"
HDFC_TECH = "https://files.hdfcfund.com/s3fs-public/2026-11/Monthly%20HDFC%20Technology%20Fund%20-%2031%20October%202026.xlsx?VersionId=1qc6HdS8xy1Z"
MIRAE_A = "https://www.miraeassetmf.co.in/docs/default-source/portfolios/alphafof_oct2026.xlsx"


def xlsx(extra=b"") -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/sharedStrings.xml", "x" * 6000 + extra.decode())
    return b.getvalue()


def xls(n=9000) -> bytes:
    return bytes.fromhex("d0cf11e0a1b11ae1") + b"\x00" * n


# ------------------------------------------------------------------ pages
AMFI_PAGE = ('<script>self.__next_f.push([1,"..\\"monthlyData\\":[{\\"Year\\":\\"x\\",\\"Pages\\":['
             '{\\"Title\\":\\"October 2026\\",\\"month\\":\\"10\\",\\"year\\":\\"2026\\",\\"pdf_url\\":\\"https://portal.amfiindia.com/spages/amoct2026repo.pdf\\",'
             '\\"excel_url\\":\\"https://portal.amfiindia.com/spages/amoct2026repo.xls\\"},'
             '{\\"Title\\":\\"January 2022\\",\\"excel_url\\":\\"https://portal.amfiindia.com/spages/amjan2022reporevised.xls\\"},'
             '{\\"Title\\":\\"April 2018\\",\\"excel_url\\":\\"https://portal.amfiindia.com/spages/amapr2018repo.xls\\"}]}]"])</script>').encode()
SBI_PAGE = (f'<a href="{SBI_NOV}">Download</a><a href="/docs/default-source/scheme-portfolios/all-schemes-monthly-portfolio---as-on-31st-october-2026.xlsx?sfvrsn=95fe7a7e_2">x</a>'
            f'<a href="{SBI_JAN23.replace("&", "&amp;")}">old</a>'
            '<a href="https://www.sbimf.com/docs/default-source/scheme-portfolios/sdfs-(fmps)-and-other-close-ended-scheme-portfolios---as-on-30-november-2013.xlsx?sfvrsn=2b">other</a>').encode()
NIP_PAGE = ('<label><a class="xls" href="/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-30-Nov-26.xls">D</a></label>'
            '<a class="xls" href="/InvestorServices/FactsheetsDocuments/NIMF-FORTNIGHTLY-PORTFOLIO-15-Nov-26.xls">f</a>'
            '<a class="xls" href="/InvestorServices/FactsheetsDocuments/RiskParameter-Oct-2026.xls">r</a>'
            '<a class="xls" href="/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-31-July-26.xls">j</a>'
            '<a class="xls" href="/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-31-Oct-12.xls">o</a>'
            '<a href="/InvestorServices/FactsheetsDocuments/Weblink-file-October-2026.zip">z</a>').encode()
HDFC_PAGE = f'<a href="{HDFC_VAL}">v</a><a href="{HDFC_TECH}">t</a><a href="{HDFC_VAL}">dup</a>'.encode()
MIRAE_PAGE = (b'<a href="/docs/default-source/portfolios/alphafof_oct2026.xlsx">a</a>'
              b'<a href="/docs/default-source/portfolios/tm750_oct2026.xlsx">b</a>')

PAGES = {"amfi_note": (L_AMFI, AMFI_PAGE), "sbi": (L_SBI, SBI_PAGE), "nippon": (L_NIP, NIP_PAGE),
         "hdfc": (L_HDFC, HDFC_PAGE), "mirae": (L_MIRAE, MIRAE_PAGE)}


@pytest.fixture
def e(tmp_path):
    env = S1Env(tmp_path, hosts=HOSTS)
    env.now = NOW
    return env


def kw(e: S1Env) -> dict:
    return dict(transport=e.transport, manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper,
                wall_clock=e.wall, hostname=lambda: HOSTNAME)


def script_pages(e):
    for _, (u, b) in PAGES.items():
        e.transport.set(u, resp(200, b))


def script_files(e, urls=None):
    for u in urls or (NOTE("oct", 2026), SBI_NOV, SBI_OCT, NIP_NOV, HDFC_VAL, HDFC_TECH, MIRAE_A,
                      "https://www.miraeassetmf.co.in/docs/default-source/portfolios/tm750_oct2026.xlsx"):
        e.transport.set(u, resp(200, xls() if u.endswith(".xls") else xlsx()))


ALL_FILES = (NOTE("oct", 2026), "https://portal.amfiindia.com/spages/amjan2022reporevised.xls", NOTE("apr", 2018),
             SBI_NOV, SBI_OCT, SBI_JAN23, NIP_NOV, NIP_JUL, NIP_OCT12, HDFC_VAL, HDFC_TECH, MIRAE_A,
             "https://www.miraeassetmf.co.in/docs/default-source/portfolios/tm750_oct2026.xlsx")


def urls_called(e):
    return [c["url"] for c in e.transport.calls]


# ================================================================== B1 identity
@pytest.mark.parametrize("cls_name,source", [("MfIndexCollector", "mf_index"),
                                              ("AmfiMonthlyNoteCollector", "amfi_monthly_note"),
                                              ("MfPortfolioCollector", "mf_portfolio")])
def test_B1_identity(cls_name, source):
    from investos.acquire import gov_mf
    from investos.acquire.base import AccessMode
    cls = getattr(gov_mf, cls_name)
    assert cls.source == source and cls.source_version == f"{source.replace('_', '-')}-v1"
    assert cls.access_mode is AccessMode.HONEST and cls.date_keyed is False and cls.date_check_waiver is None
    assert cls.archive is False and cls.page_limit is None and dict(cls.extra_headers) == {}
    assert gov_mf.MF_SOURCES == ("mf_index", "amfi_monthly_note", "mf_portfolio")


# ================================================================== B2 extraction
def keyset(code, body):
    from investos.acquire.gov_mf import extract_files
    return {f.key: f for f in extract_files(code, body)}


def test_B2_amfi_note_json_escaped_payload():
    fs = keyset("amfi_note", AMFI_PAGE)
    assert set(fs) == {"amfi_note/2026-10", "amfi_note/2022-01", "amfi_note/2018-04"}
    assert fs["amfi_note/2026-10"].url == NOTE("oct", 2026) and fs["amfi_note/2026-10"].kind == "xls"
    assert fs["amfi_note/2022-01"].url.endswith("amjan2022reporevised.xls")


def test_B2_sbi_relative_and_amp_links_and_ignores_other_files():
    fs = keyset("sbi", SBI_PAGE)
    assert set(fs) == {"sbi/2026-11", "sbi/2026-10", "sbi/2023-01"}
    assert fs["sbi/2026-10"].url == SBI_OCT and fs["sbi/2026-11"].url == SBI_NOV and fs["sbi/2023-01"].url == SBI_JAN23
    assert all(f.kind == "xlsx" and f.slug is None for f in fs.values())


def test_B2_nippon_monthly_only_and_july_spelling():
    fs = keyset("nippon", NIP_PAGE)
    assert set(fs) == {"nippon/2026-11", "nippon/2026-07", "nippon/2012-10"}
    assert fs["nippon/2026-07"].url == NIP_JUL and fs["nippon/2026-11"].url == NIP_NOV and fs["nippon/2026-11"].kind == "xls"


def test_B2_hdfc_one_file_per_scheme_deduplicated():
    fs = keyset("hdfc", HDFC_PAGE)
    assert set(fs) == {"hdfc/2026-10/hdfc-value-fund", "hdfc/2026-10/hdfc-technology-fund"}
    assert fs["hdfc/2026-10/hdfc-value-fund"].url == HDFC_VAL


def test_B2_mirae_per_scheme_relative():
    fs = keyset("mirae", MIRAE_PAGE)
    assert set(fs) == {"mirae/2026-10/alphafof", "mirae/2026-10/tm750"}
    assert fs["mirae/2026-10/alphafof"].url == MIRAE_A


def test_B2_no_links_gives_empty_list():
    from investos.acquire.gov_mf import MF_CODES, extract_files
    for code in MF_CODES:
        assert extract_files(code, b"<html>nothing here</html>") == []


# ================================================================== B3 index
def run_index(e, code, body, status=200):
    from investos.acquire.base import RunRange
    from investos.acquire.gov_mf import MfIndexCollector
    c = e.make(MfIndexCollector, codes=[code])
    key = f"{code}/{TODAY}"
    e.transport.set(c.url(key), resp(status, body))
    r = c.run(RunRange(date.fromisoformat(TODAY), date.fromisoformat(TODAY)))
    return r, key, c


def test_B3_index_urls_keys_and_good_page_is_byte_exact(e):
    r, key, c = run_index(e, "sbi", SBI_PAGE)
    assert c.url(key) == L_SBI and r.outcomes[key].value == "fetched" and r.status == "complete"
    assert [p.read_bytes() for p in e.raw_files()] == [SBI_PAGE]


@pytest.mark.planted
@pytest.mark.parametrize("body,status", [(b"<html>JS only</html>", 200), (SBI_PAGE, 404)])
def test_B3_index_bad_is_unreadable_and_not_stored(e, body, status):
    r, key, _ = run_index(e, "sbi", body, status)
    assert r.outcomes[key].value == "unreadable" and e.raw_files() == [] and e.manifest_lines() == []


# ================================================================== B4 files
def run_file(e, cls_name, f, body, status=200):
    from investos.acquire import gov_mf
    from investos.acquire.base import RunRange
    c = e.make(getattr(gov_mf, cls_name), files=[f])
    e.transport.set(c.url(f.key), resp(status, body))
    r = c.run(RunRange(date.fromisoformat(TODAY), date.fromisoformat(TODAY)))
    return r, c


def mkfile(code, month, slug, url, kind):
    from investos.acquire.gov_mf import MfFile
    return MfFile(code, month, slug, url, kind)


def test_B4_good_xls_and_xlsx_stored_byte_exact(e):
    b1, b2 = xls(), xlsx()
    r1, c1 = run_file(e, "AmfiMonthlyNoteCollector", mkfile("amfi_note", "2026-10", None, NOTE("oct", 2026), "xls"), b1)
    r2, c2 = run_file(e, "MfPortfolioCollector", mkfile("sbi", "2026-10", None, SBI_OCT, "xlsx"), b2)
    assert r1.outcomes["amfi_note/2026-10"].value == "fetched" and r2.outcomes["sbi/2026-10"].value == "fetched"
    assert sorted(p.read_bytes() for p in e.raw_files()) == sorted([b1, b2])
    assert c1.url("amfi_note/2026-10") == NOTE("oct", 2026) and c2.url("sbi/2026-10") == SBI_OCT


@pytest.mark.planted
@pytest.mark.parametrize("kind,body,status", [
    ("xls", xlsx(), 200),                      # wrong type for the key
    ("xlsx", xls(), 200),
    ("xls", b"<html>" + b"x" * 9000, 200),     # html error page
    ("xlsx", b"PK", 200),                      # too small
    ("xlsx", xlsx(), 404),
    ("xlsx", b"PK\x03\x04" + b"junk" * 2000, 200),   # zip magic but not a workbook
])
def test_B4_bad_file_is_unreadable_and_not_stored(e, kind, body, status):
    f = mkfile("sbi", "2026-10", None, SBI_OCT, kind)
    r, _ = run_file(e, "MfPortfolioCollector", f, body, status)
    assert r.outcomes[f.key].value == "unreadable" and e.raw_files() == [] and e.manifest_lines() == []


# ================================================================== B5 daily
def test_B5_daily_stores_pages_and_recent_files_only(e):
    from investos.acquire import gov_mf
    script_pages(e)
    script_files(e)
    out = gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    assert set(out) == {"mf_index", "mf_portfolio"}          # the October note is not recent: no note run
    called = urls_called(e)
    assert {L_AMFI, L_SBI, L_NIP, L_HDFC, L_MIRAE} <= set(called)
    # current (Dec) and previous (Nov) month only: SBI Nov yes, Oct no; Nippon Nov yes, Jul and 2012 no; AMFI note Oct is not Nov: no
    assert SBI_NOV in called and NIP_NOV in called
    for old in (SBI_OCT, SBI_JAN23, NIP_JUL, NIP_OCT12, NOTE("oct", 2026), HDFC_VAL, MIRAE_A):
        assert old not in called
    assert len(called) == len(set(called))


def test_B5_daily_second_run_makes_no_request(e):
    from investos.acquire import gov_mf
    script_pages(e)
    script_files(e)
    gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    n = e.transport.n()
    gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    assert e.transport.n() == n


def test_B5_daily_new_month_picked_up_on_a_later_day(e):
    from investos.acquire import gov_mf
    script_pages(e)
    script_files(e)
    gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    e.at_ist("2026-12-10")
    e.transport.set(L_SBI, resp(200, SBI_PAGE + f'<a href="{SBI_NOV[:-8]}bb22_9">x</a>'.replace("november", "december").replace("30th", "31st").encode()))
    before = urls_called(e)
    gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    new = urls_called(e)[len(before):]
    assert L_SBI in new and L_NIP in new                       # a new IST day: the listing pages again
    assert SBI_NOV not in new and NIP_NOV not in new           # stored files are not requested again


def test_B5_daily_sources_subset_and_unknown(e):
    from investos.acquire import gov_mf
    script_pages(e)
    script_files(e)
    out = gov_mf.run_mf_daily(e.cfg, now=e.now, sources=["amfi_monthly_note"], **kw(e))
    assert set(urls_called(e)) <= {L_AMFI}                     # the note listing only; October note is not recent
    assert "mf_portfolio" not in out
    with pytest.raises(ValueError):
        gov_mf.run_mf_daily(e.cfg, now=e.now, sources=["nope"], **kw(e))


# ================================================================== B6 history
def test_B6_history_newest_first_bounded_ledger_and_resume(e):
    from investos.acquire import gov_mf
    from investos.acquire.gov import WindowLedger
    script_pages(e)
    script_files(e, ALL_FILES)
    r = gov_mf.run_mf_history(e.cfg, now=e.now, max_files=4, **kw(e))
    assert r.todo_keys == 13 and r.groups_run == 4 and r.stopped is None
    fetched = [u for u in urls_called(e) if re.search(r"\.xlsx?(\?|$)", u)]
    assert len(fetched) == 4
    assert SBI_NOV in fetched and NIP_NOV in fetched          # the two newest months (2026-11) first
    led = WindowLedger(e.cfg, "mf_portfolio").read()
    assert set(led.values()) == {"fetched"} and "sbi/2026-11" in led and "nippon/2026-11" in led
    n = len(fetched)
    r2 = gov_mf.run_mf_history(e.cfg, now=e.now, max_files=100, **kw(e))
    again = [u for u in urls_called(e) if re.search(r"\.xlsx?(\?|$)", u)]
    assert r2.todo_keys == 9 and len(again) == n + 9 and len(set(again)) == len(again)
    r3 = gov_mf.run_mf_history(e.cfg, now=e.now, **kw(e))
    assert r3.todo_keys == 0 and len([u for u in urls_called(e) if re.search(r"\.xlsx?(\?|$)", u)]) == len(again)


def test_B6_failed_file_is_retried_next_call(e):
    from investos.acquire import gov_mf
    from investos.acquire.gov import WindowLedger
    script_pages(e)
    script_files(e, ALL_FILES)
    e.transport.set(SBI_NOV, resp(404, b"nope"))
    gov_mf.run_mf_history(e.cfg, now=e.now, max_files=100, **kw(e))
    assert "sbi/2026-11" not in WindowLedger(e.cfg, "mf_portfolio").read()
    e.transport.set(SBI_NOV, resp(200, xlsx()))
    before = urls_called(e).count(SBI_NOV)
    gov_mf.run_mf_history(e.cfg, now=e.now, max_files=100, **kw(e))
    assert urls_called(e).count(SBI_NOV) == before + 1
    assert "sbi/2026-11" in WindowLedger(e.cfg, "mf_portfolio").read()


def test_B6_bad_ledger_refuses_before_any_request(e):
    from investos.acquire import gov_mf
    from investos.acquire.gov import GovLedgerError
    p = Path(e.cfg.zones["ledger"]) / "gov" / "mf_portfolio.windows.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("not json\n")
    with pytest.raises(GovLedgerError):
        gov_mf.run_mf_history(e.cfg, now=e.now, **kw(e))
    assert e.transport.n() == 0


# ================================================================== B7 block, B8 dry run
def test_B7_block_aborts_and_later_files_are_untouched(e):
    from investos.acquire import gov_mf
    script_pages(e)
    script_files(e)
    e.transport.set(NIP_NOV, resp(403, b"Access Denied"))
    e.transport.set(SBI_NOV, resp(403, b"Access Denied"))
    out = gov_mf.run_mf_daily(e.cfg, now=e.now, **kw(e))
    assert out["mf_portfolio"].status == "aborted"
    assert not any(u in urls_called(e) for u in (MIRAE_A,))


def test_B8_dry_run_makes_no_request_and_no_file(e):
    from investos.acquire import gov_mf
    plan = gov_mf.run_mf_daily(e.cfg, now=e.now, dry_run=True, **kw(e))
    assert sorted(plan["mf_index"]) == sorted(f"{c}/{TODAY}" for c in gov_mf.MF_CODES)
    h = gov_mf.run_mf_history(e.cfg, now=e.now, dry_run=True, **kw(e))
    assert h.http_calls == 0 and e.transport.n() == 0 and e.raw_files() == [] and not (e.ledger / "gov").exists()


# ================================================================== B9 CLI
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
    from investos.acquire import gov, gov_mf
    monkeypatch.setattr(gov, "run_daily", lambda cfg, **k: env.calls.append(("daily", k.get("sources"))) or {})
    monkeypatch.setattr(gov, "run_history", lambda cfg, **k: env.calls.append(("history", k.get("max_windows"))) or None)
    monkeypatch.setattr(gov_mf, "run_mf_daily", lambda cfg, **k: env.calls.append(("mf_daily", k.get("sources"), k.get("dry_run"))) or {})
    monkeypatch.setattr(gov_mf, "run_mf_history",
                        lambda cfg, **k: env.calls.append(("mf_history", k.get("sources"), k.get("max_files"))) or
                        gov_mf.HistoryResult(0, 0, 0, 0, None))
    return env


def cmd(*a):
    from investos.cli import main
    return main(["collect", "gov", *a])


def test_B9_default_daily_runs_gov_then_mf(cli):
    assert cmd() == 0
    assert cli.calls == [("daily", None), ("mf_daily", None, False)]


def test_B9_history_default_runs_nav_slice_then_mf_slice(cli):
    assert cmd("--history") == 0
    assert cli.calls == [("history", 5), ("mf_history", None, 40)]


def test_B9_mf_sources_route_only_to_mf(cli):
    assert cmd("--source", "mf_portfolio") == 0 and cli.calls == [("mf_daily", ["mf_portfolio"], False)]
    cli.calls.clear()
    assert cmd("--source", "mf", "--dry-run") == 0 and cli.calls == [("mf_daily", None, True)]
    cli.calls.clear()
    assert cmd("--history", "--source", "amfi_monthly_note", "--max-windows", "7") == 0
    assert cli.calls == [("mf_history", ["amfi_monthly_note"], 7)]
    cli.calls.clear()
    assert cmd("--source", "rbi_rates") == 0 and cli.calls == [("daily", ["rbi_rates"])]


@pytest.mark.planted
@pytest.mark.parametrize("args", [("--smoke", "--source", "mf_index"), ("--history", "--source", "nsdl_fpi"),
                                  ("--source", "mf_nope"), ("--daily", "--history", "--source", "mf")])
def test_B9_usage_errors_exit_2_and_do_nothing(cli, args):
    assert cmd(*args) == 2 and cli.calls == [] and cli.gets == []


# ================================================================== B10 .. B12 static
def test_B10_registry_lists_the_mf_adapters():
    from investos.acquire.registry import adapters, waived_adapters
    names = {c.source for c in adapters()}
    assert {"mf_index", "amfi_monthly_note", "mf_portfolio"} <= names
    assert not [s for s, _ in waived_adapters() if s.startswith("mf_") or s == "amfi_monthly_note"]


def test_B11_example_config_comments_and_host_intervals():
    raw = EXAMPLE_TOML.read_text()
    t = tomllib.loads(raw)
    for s in ("mf_index", "amfi_monthly_note", "mf_portfolio"):
        assert f"# [collect.access.{s}]" in raw, s
        assert s not in t.get("collect", {}).get("access", {})
    for h in HOSTS:
        assert t["rate_limits"]["hosts"][h] >= 1.0, h


def test_B12_gov_mf_module_uses_no_parser_library():
    src = MF_SRC.read_text()
    for banned in ("import csv", "import xml", "html.parser", "bs4", "lxml", "openpyxl", "pandas", "xlrd"):
        assert banned not in src, banned

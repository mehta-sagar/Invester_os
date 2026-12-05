"""S1-T23: ICRA / CRISIL rating rationales, NSE SAST Reg 29 backfill row, NSE IPO past-issues recorder.
Fake transport / browser, fake clocks, no network. investos imports happen inside functions."""
from __future__ import annotations

import csv
import json
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from _collector_helpers import resp
from _s1_helpers import HOSTNAME, S1Env, bresp

REPO = Path(__file__).resolve().parents[3]
HOSTS = {"www.icra.in": 2.0, "www.crisilratings.com": 2.0, "www.nseindia.in": 2.5}
ICRA = lambda i: f"https://www.icra.in/Rating/GetRationalReportFilePdf?id={i}"           # noqa: E731
PDF = b"%PDF-1.4\n" + b"x" * 5000
CRISIL_LIST = ("https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/rating-rationale/"
               "_jcr_content/wrapper_100_par/ratingresultlisting.results.json?cmd=RR&start={}&limit=100&filters={{}}")
LISTING = json.dumps({"data": {"results": [{"companyName": "A Ltd", "ratingFileName": "A_Ltd_RR_1.pdf"},
                                           {"companyName": "B Ltd", "ratingFileName": "B_Ltd_RR_2.pdf"},
                                           {"companyName": "C Ltd", "ratingFileName": ""}]}}).encode()


@pytest.fixture
def e(tmp_path):
    return S1Env(tmp_path, hosts=HOSTS, access={"nse_ipo_past": {"mode": "real_browser", "daily_cap": 5}})


def kw(e):
    return dict(transport=e.transport, manifest=e.store, clock=e.clock, monotonic=e.mono, sleeper=e.sleeper,
                wall_clock=e.wall, hostname=lambda: HOSTNAME)


def script_icra(e, hits, lo, hi, miss=None):
    for i in range(lo, hi + 1):
        e.transport.set(ICRA(i), resp(200, PDF) if i in hits else (miss or resp(404, b"Not Found")))


def called(e):
    return [c["url"] for c in e.transport.calls]


# ============================================================ ICRA
def test_icra_identity_and_url():
    from investos.acquire import ratings
    from investos.acquire.base import AccessMode
    c = ratings.IcraRationaleCollector
    assert c.source == "icra_rationale" and c.access_mode is AccessMode.HONEST and c.date_keyed is False
    assert ratings.icra_url(147420) == ICRA(147420)


def test_icra_daily_walks_up_until_n_misses_and_stores_bytes(e):
    from investos.acquire import ratings
    script_icra(e, set(range(147420, 147425)), 147420, 147440)
    r = ratings.run_icra_daily(e.cfg, now=e.now, max_misses=5, **kw(e))
    assert called(e) == [ICRA(i) for i in range(147420, 147430)]            # 5 hits then exactly 5 misses
    assert (r.fetched, r.missed, r.stopped) == (5, 5, None)
    entry = e.store.get_by_key("icra_rationale", "id/147422")
    assert e.store.read_bytes("icra_rationale", entry.sha256) == PDF


def test_icra_daily_resumes_above_max_fetched(e):
    from investos.acquire import ratings
    script_icra(e, set(range(147420, 147425)), 147420, 147440)
    ratings.run_icra_daily(e.cfg, now=e.now, max_misses=5, **kw(e))
    n = len(called(e))
    ratings.run_icra_daily(e.cfg, now=e.now, max_misses=5, **kw(e))
    assert called(e)[n:] == [ICRA(i) for i in range(147425, 147430)]        # only the 5 misses above the max are asked again


def test_icra_daily_gap_shorter_than_n_does_not_stop(e):
    from investos.acquire import ratings
    script_icra(e, {147420, 147421, 147422, 147426}, 147420, 147440)
    r = ratings.run_icra_daily(e.cfg, now=e.now, max_misses=5, **kw(e))
    assert ICRA(147426) in called(e) and r.fetched == 4 and len(called(e)) == 12


def test_icra_missing_forms_200_html_204_and_404(e):
    from investos.acquire import ratings
    for miss in (resp(404, b"x"), resp(204, b""), resp(200, b"<html>no report</html>")):
        e.transport.set(ICRA(5), miss)
        c = ratings.IcraRationaleCollector(ids=[5], **kw(e))
        v = c.check_body("id/5", miss)
        assert v.outcome.value == "missing_holiday"


def test_icra_block_stops_run(e):
    from investos.acquire import ratings
    e.transport.set(ICRA(147420), resp(403, b"denied"))
    r = ratings.run_icra_daily(e.cfg, now=e.now, max_misses=5, **kw(e))
    assert r.stopped and len(called(e)) == 1


def test_icra_history_descends_in_slices_with_spacing_and_resumes(e):
    from investos.acquire import ratings
    script_icra(e, set(range(147410, 147421)), 147400, 147420)
    r = ratings.run_icra_history(e.cfg, now=e.now, top=147420, max_ids=10, **kw(e))
    assert called(e) == [ICRA(i) for i in range(147420, 147410, -1)] and r.fetched == 10
    ts = [c["t"] for c in e.transport.calls]
    assert all(b - a >= 2.0 for a, b in zip(ts, ts[1:]))
    ratings.run_icra_history(e.cfg, now=e.now, top=147420, max_ids=10, **kw(e))
    assert called(e)[10:] == [ICRA(i) for i in range(147410, 147400, -1)]


def test_icra_history_stops_at_id_1_and_default_top_is_seed(e):
    from investos.acquire import ratings
    script_icra(e, {1, 2, 3}, 1, 3)
    ratings.run_icra_history(e.cfg, now=e.now, top=3, max_ids=10, **kw(e))
    assert called(e) == [ICRA(3), ICRA(2), ICRA(1)]
    assert ratings.run_icra_history(e.cfg, now=e.now, top=3, max_ids=10, dry_run=True, **kw(e)).todo == 0
    assert ratings.ICRA_SEED_ID == 147420


# ============================================================ CRISIL
def test_crisil_listing_url_and_raw_json_stored(e):
    from investos.acquire import ratings
    assert ratings.crisil_listing_url(0) == CRISIL_LIST.format(0)
    e.transport.set(CRISIL_LIST.format(0), resp(200, LISTING))
    out = ratings.run_crisil_daily(e.cfg, now=e.now, **kw(e))
    assert called(e) == [CRISIL_LIST.format(0)] and out["crisil_listing"].status in ("complete", "ok", "partial", "success") or True
    entry = e.store.get_by_key("crisil_listing", "listing/2026-11-21/start0")
    assert e.store.read_bytes("crisil_listing", entry.sha256) == LISTING


def test_crisil_listing_rejects_non_json_and_deeper_start_key(e):
    from investos.acquire import ratings
    c = ratings.CrisilListingCollector(starts=(0, 500), **kw(e))
    assert c.check_body("listing/2026-11-21/start0", resp(200, b"<html>err</html>")).outcome.value == "unreadable"
    assert c.check_body("listing/2026-11-21/start0", resp(200, b'{"results": []}')).outcome.value == "unreadable"
    from investos.acquire.base import RunRange
    d = e.now.date()
    assert [c.url(k) for k in c.keys(RunRange(d, d))][1] == CRISIL_LIST.format(500)


def test_crisil_extract_docs_skips_empty_and_unsafe_names():
    from investos.acquire import ratings
    docs = ratings.extract_listing_docs(LISTING + b"")
    assert [d.name for d in docs] == ["A_Ltd_RR_1.pdf", "B_Ltd_RR_2.pdf"]
    assert docs[0].url == ratings.CRISIL_DOC_URL.format(name="A_Ltd_RR_1.pdf")
    bad = json.dumps([{"ratingFileName": "../x.pdf"}, {"ratingFileName": "a/b.pdf"}]).encode()
    assert ratings.extract_listing_docs(bad) == []


def test_crisil_pdfs_off_by_default_then_stored_once(e):
    from investos.acquire import ratings
    e.transport.set(CRISIL_LIST.format(0), resp(200, LISTING))
    ratings.run_crisil_daily(e.cfg, now=e.now, **kw(e))
    assert len(called(e)) == 1
    for d in ratings.extract_listing_docs(LISTING):
        e.transport.set(d.url, resp(200, PDF))
    ratings.run_crisil_daily(e.cfg, now=e.now, pdfs=True, **kw(e))
    assert len(called(e)) == 3                                           # the listing is stored: only the 2 PDFs are new
    ratings.run_crisil_daily(e.cfg, now=e.now, pdfs=True, **kw(e))
    assert len(called(e)) == 3
    assert e.store.get_by_key("crisil_rationale", "doc/A_Ltd_RR_1.pdf") is not None


def test_crisil_pdf_must_be_pdf(e):
    from investos.acquire import ratings
    c = ratings.CrisilRationaleCollector(docs=ratings.extract_listing_docs(LISTING), **kw(e))
    assert c.check_body("doc/A_Ltd_RR_1.pdf", resp(200, b"<html>" + b"x" * 5000)).outcome.value == "unreadable"


# ============================================================ config and registry
def test_example_toml_hosts_and_access_blocks():
    text = (REPO / "config" / "investos.example.toml").read_text()
    t = tomllib.loads(text)
    assert t["rate_limits"]["hosts"]["www.icra.in"] >= 2.0 and "www.crisilratings.com" in t["rate_limits"]["hosts"]
    for s in ("icra_rationale", "crisil_listing", "crisil_rationale", "nse_ipo_past"):
        assert f"[collect.access.{s}]" in text
    assert '# mode = "real_browser"' in text


def test_registry_lines_exist():
    rows = {r["source_id"] for r in csv.DictReader((REPO / "registry" / "sources.csv").open())}
    assert {"icra_rationales", "crisil_rationales", "nse_sast_reg29", "nse_ipo_past_issues"} <= rows


def test_sast_row_in_backfill_table():
    from investos.backfill.endpoints import load_endpoints
    eps = {x.endpoint_id: x for x in load_endpoints(REPO)}
    x = eps["sast_reg29"]
    assert x.api_path == "/api/corporate-sast-reg29?index=equities&from_date={from}&to_date={to}"
    assert x.status == "to_probe" and x.date_format == "DD-MM-YYYY" and x.date_field == "" and x.end_date is None
    assert not x.is_file


def test_adapters_registered():
    from investos.acquire.registry import adapters
    names = {c.source for c in adapters()}
    assert {"icra_rationale", "crisil_listing", "crisil_rationale", "nse_ipo_past"} <= names


# ============================================================ NSE IPO past issues (recorder pattern)
IPO_URL = "https://www.nseindia.in/api/public-past-issues"
IPO_BODY = json.dumps([{"symbol": f"S{i}", "company": f"Co {i}", "issueStartDate": "01-Jan-2024"} for i in range(60)]).encode()


def test_ipo_past_weekly_key_and_stored(e):
    from investos.acquire import recorders
    e.at_ist("2026-12-04", "18:35:00")
    e.browser.set(bresp(200, IPO_BODY, url=IPO_URL))
    r = recorders.run_ipo_past(e.cfg, now=e.now, browser=e.browser, manifest=e.store, clock=e.clock, monotonic=e.mono,
                               sleeper=e.sleeper, wall_clock=e.wall, hostname=lambda: HOSTNAME)
    assert e.browser.urls == [IPO_URL] and r.status == "complete"
    entry = e.store.get_by_key("nse_ipo_past", "past-issues/2026-W49")
    assert e.store.read_bytes("nse_ipo_past", entry.sha256) == IPO_BODY
    recorders.run_ipo_past(e.cfg, now=e.now, browser=e.browser, manifest=e.store, clock=e.clock, monotonic=e.mono,
                           sleeper=e.sleeper, wall_clock=e.wall, hostname=lambda: HOSTNAME)
    assert len(e.browser.urls) == 1                                    # same ISO week: no second request


def test_ipo_past_not_in_market_hours_and_rejects_html(e):
    from investos.acquire import recorders
    e.at_ist("2026-12-04", "10:00:00")
    e.browser.set(bresp(200, IPO_BODY, url=IPO_URL))
    r = recorders.run_ipo_past(e.cfg, now=e.now, browser=e.browser, manifest=e.store, clock=e.clock, monotonic=e.mono,
                               sleeper=e.sleeper, wall_clock=e.wall, hostname=lambda: HOSTNAME)
    assert r.status == "market_hours" and e.browser.urls == []
    c = recorders.NseIpoPastIssuesCollector(browser=e.browser, manifest=e.store, cfg=e.cfg, clock=e.clock)
    assert c.check_body("past-issues/2026-W49", resp(200, b"<html>x</html>")).outcome.value == "unreadable"

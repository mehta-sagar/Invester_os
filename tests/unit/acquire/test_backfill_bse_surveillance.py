"""S1-T21: BSE corporate actions (DefaultData, date-windowed JSON array) and the BSE GSM / long-term ASM / short-term ASM
dated list archive (/downloads1/List_of_..._DDMMYYYY.CSV, weekday files) as rows of the BSE backfill group.
Evidence: _evidence/VERIFY_SWEEP_A.md rows 1, 3c (no live BSE request was made for this task). New file kind `@list_csv`:
a list file whose rows carry no date, so the day-in-file check is skipped (the URL carries the day); an HTML body is
unreadable, the BSE site page is a missing day (by content). ReductionPriceBand_ng/w is documented and skipped (BUILD.md)."""
from __future__ import annotations

import json
import re
from datetime import date

import pytest

from _backfill_helpers import BfEnv, EXAMPLE_TOML, REPO, probe_entry, table_row, write_table
from _browser_helpers import fetch_ok
from test_backfill_groups_bse import (ANCHOR, API, BSE_TABLE, SHELL, WEEKDAYS, WWW, ledger_events, ledger_state, run_bse,
                                      tr_bse)

OLD = {"bse_announcements": "6e90dfc6c9ffeb8451581b69df7b66678b3628f1194cbeca5c96c0ac2c64955b",
       "bse_bhav_new": "0dd77c9386d0d837a4cb99504bea7d9ef26b69e5092a8c6ee2b26c5e6278e31b",
       "bse_bhav_legacy": "278f480025e33e5006d63b2baf14b06f5f1885803a531f4b8a23c7b860d5db82"}
CA = "bse_corp_actions"
SURV = {"bse_gsm": "List_of_GSM_Securities", "bse_asm_long": "List_of_Long_Term_ASM_Securities",
        "bse_asm_short": "List_of_Short_Term_ASM_Securities"}
CA_PATH = (API + "/BseIndiaAPI/api/DefaultData/w?scripcode=&Fdate={from}&Purposecode=&TDate={to}&ddlcategorys=E"
           "&ddlindustrys=&segment=0&strSearch=S")
LIST_HEAD = "Security Code,Security Name,Stage\r\n"


def list_body(n: int = 3) -> bytes:
    return (LIST_HEAD + "".join(f"{500000 + i},NAME{i},{i % 4}\r\n" for i in range(n))).encode()


def ca_row(i: int) -> dict:
    return {"scrip_code": 500000 + i, "short_name": f"N{i}", "Purpose": "Dividend - Rs. -  2.0000", "Ex_date": "05 Nov 2026"}


# ------------------------------------------------------------------ the table
def test_four_rows_are_appended_and_the_three_old_row_hashes_hold():
    from investos.backfill.endpoints import load_endpoints
    eps = load_endpoints(BSE_TABLE)
    assert list(eps) == list(OLD) + [CA] + list(SURV)
    for k, h in OLD.items():
        assert eps[k].row_hash() == h, k
    for i in [CA, *SURV]:
        ep = eps[i]
        assert ep.status == "to_probe" and ep.group == "bse" and ep.requestable and ep.known_at_rule and ep.notes
        assert ep.anchor_url == ANCHOR and ep.source == f"backfill_{i}" and ep.end_date is None


def test_corp_actions_row_is_a_date_windowed_json_array_on_the_api_host():
    from investos.backfill.endpoints import build_url, load_endpoints
    ep = load_endpoints(BSE_TABLE)[CA]
    assert ep.api_path == CA_PATH and ep.date_format == "YYYYMMDD" and ep.rows_path == "" and ep.to_inclusive is True
    assert not ep.is_file and not ep.is_snapshot and ep.total_path is None and ep.max_window_days > 1
    assert ep.start_date == date(2018, 1, 1)                                  # "2018+ seen"; the probe decides the depth
    assert build_url(ep, WWW, date(2024, 1, 1), date(2024, 1, 31)) == CA_PATH.replace("{from}", "20240101").replace("{to}", "20240131")


def test_surveillance_rows_are_weekday_files_on_the_www_host():
    from investos.backfill.endpoints import build_url, load_endpoints
    eps = load_endpoints(BSE_TABLE)
    d = date(2024, 1, 2)
    for i, stem in SURV.items():
        ep = eps[i]
        assert ep.api_path == f"/downloads1/{stem}_{{dd}}{{mm}}{{yyyy}}.CSV" and ep.is_file and not ep.is_snapshot
        assert (ep.rows_path, ep.max_window_days, ep.start_date) == ("@list_csv", 1, date(2024, 1, 2))
        assert build_url(ep, WWW, d, d) == f"{WWW}/downloads1/{stem}_02012024.CSV"


def test_reduction_price_band_is_not_a_row():
    assert "ReductionPriceBand" not in BSE_TABLE.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the file kind
def test_list_csv_kind_is_registered_and_reads_rows_without_a_day():
    from investos.backfill.archives import FILE_KINDS, file_rows, parse_file
    assert "@list_csv" in FILE_KINDS
    assert parse_file("@list_csv", "", list_body(3)) == (3, set())
    assert parse_file("@list_csv", "", LIST_HEAD.encode()) == (0, set())      # a header-only list is a valid file
    assert file_rows("@list_csv", "", list_body(5)) == 5 and file_rows("@list_csv", "", SHELL) == 0


@pytest.mark.parametrize("body", [b"", b"\r\n \r\n", SHELL, b"<html>x</html>", b"\xff\xfe\x00bad"])
def test_list_csv_refuses_html_empty_and_non_text(body):
    from investos.backfill.archives import parse_file
    with pytest.raises(ValueError):
        parse_file("@list_csv", "", body)


def test_both_bse_hosts_already_share_one_limiter_key():
    from investos.acquire.access import LIMITER_GROUPS, limiter_key
    assert limiter_key("www.bseindia.com") == limiter_key("api.bseindia.com") == "bseindia.com"
    assert {"www.bseindia.com", "api.bseindia.com"} <= set(LIMITER_GROUPS)


# ------------------------------------------------------------------ runs through the BSE group
class Site:
    def __init__(self, holidays=(), special=None):
        self.holidays, self.special, self.requests = {date.fromisoformat(h) for h in holidays}, special or {}, []

    def __call__(self, n, url):
        m = re.search(r"/downloads1/(List_of_\w+?)_(\d{2})(\d{2})(\d{4})\.CSV$", url)
        if m:
            d = date(int(m[4]), int(m[3]), int(m[2]))
            self.requests.append((m[1], d))
            if (m[1], d) in self.special:
                return self.special[(m[1], d)]
            if d in self.holidays:
                return fetch_ok(SHELL, url=url, headers={"content-type": "text/html"})
            return fetch_ok(list_body(3 if "GSM" in m[1] else 2), url=url, headers={"content-type": "text/csv"})
        m = re.search(r"Fdate=(\d{8}).*TDate=(\d{8})", url)
        if m and "/DefaultData/w" in url:
            self.requests.append(("ca", m[1], m[2]))
            if m[1] == "20261101":
                return fetch_ok(b"[]", url=url, headers={"content-type": "application/json; charset=utf-8"})
            return fetch_ok(json.dumps([ca_row(i) for i in range(3)]).encode(), url=url,
                            headers={"content-type": "application/json; charset=utf-8"})
        return None


def env(tmp_path, ids, start="2026-11-19"):
    from investos.backfill.endpoints import load_endpoints, table_path
    from investos.backfill.probe import probe_json_path
    from investos.core.config import load_config, with_group
    e = BfEnv(tmp_path)
    rows = []
    for i in ids:
        if i == CA:
            rows.append(table_row(i, page_url=ANCHOR, anchor_url=ANCHOR, api_path=CA_PATH, params="", date_format="YYYYMMDD",
                                  to_inclusive="yes", max_window_days="31", rows_path="", date_field="", start_date=start))
        else:
            rows.append(table_row(i, page_url=ANCHOR, anchor_url=ANCHOR, api_path=f"/downloads1/{SURV[i]}_{{dd}}{{mm}}{{yyyy}}.CSV",
                                  params="", date_format="YYYY-MM-DD", max_window_days="1", rows_path="@list_csv", date_field="",
                                  start_date=start))
    write_table(tmp_path / "config" / "backfill_endpoints_bse.csv", rows)
    with e.toml_path.open("a", encoding="utf-8") as fh:
        for i in list(ids) + ["backfill_probe_bse"]:
            fh.write(f'\n[collect.access.{i if i.startswith("backfill_") else "backfill_" + i}]\nmode = "real_browser"\ndaily_cap = 9000\n')
    e.cfg_nse = load_config(e.toml_path, repo_root=tmp_path, env={})
    e.cfg = with_group(e.cfg_nse, "bse")
    e._tr = None
    e.eps = lambda: load_endpoints(table_path(tmp_path, "bse"))
    out = {}
    for eid, ep in e.eps().items():
        ca = eid == CA
        out[eid] = probe_entry(ep, probed_at=e.clock().strftime("%Y-%m-%dT%H:%M:%S.%fZ"), api_origin=WWW,
                               rows_path="" if ca else "@list_csv", date_field="", date_format=ep.date_format,
                               to_inclusive=True if ca else None, earliest_date=start, max_window_days=31 if ca else 1,
                               max_safe_rows=1000, time_of_day="")
    p = probe_json_path(e.cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 1, "endpoints": out}, sort_keys=True, separators=(",", ":")) + "\n")
    e.driver.anchor_hook = lambda n, url: __import__("investos.acquire.browser", fromlist=["AnchorResult"]).AnchorResult(
        200, WWW + "/corporates/ann")
    return e


def test_the_three_list_endpoints_fetch_weekdays_only_store_bytes_exact_and_call_the_shell_page_an_empty_day(tmp_path):
    e = env(tmp_path, list(SURV))
    site = Site(holidays=["2026-11-26"])
    e.driver.fetch_hook = site
    res = run_bse(e)
    assert res.status == "complete", res.per_endpoint
    assert len(site.requests) == 3 * len(WEEKDAYS)
    for i, stem in SURV.items():
        assert sorted(d for s, d in site.requests if s == stem) == WEEKDAYS
        st = ledger_state(e, i)
        assert sorted(st.values()) == ["empty"] + ["fetched"] * 6 and st[f"{i}/2026-11-26_2026-11-26"] == "empty"
        ent = {x.logical_key: x for x in e.store.entries(f"backfill_{i}")}
        k = f"{i}/2026-11-23_2026-11-23"
        assert e.store.read_bytes(f"backfill_{i}", ent[k].sha256) == list_body(3 if "GSM" in stem else 2)
        assert e.store.read_bytes(f"backfill_{i}", ent[f"{i}/2026-11-26_2026-11-26"].sha256) == SHELL
        assert ledger_events(e, i, "failed") == []


@pytest.mark.parametrize("body", [b"<html><body>Server error</body></html>", b""])
def test_a_list_day_that_is_html_but_not_the_site_page_or_empty_is_failed_not_empty(tmp_path, body):
    e = env(tmp_path, ["bse_gsm"])
    e.driver.fetch_hook = Site(special={("List_of_GSM_Securities", date(2026, 11, 20)): fetch_ok(body, url=WWW, headers={"content-type": "text/html"})})
    run_bse(e)
    st = ledger_state(e, "bse_gsm")
    assert st["bse_gsm/2026-11-20_2026-11-20"] == "failed" and "empty" not in st.values()


def test_corp_actions_windows_are_requested_on_the_api_host_stored_byte_exact_and_an_empty_array_is_empty(tmp_path):
    e = env(tmp_path, [CA], start="2026-10-01")
    site = Site()
    e.driver.fetch_hook = site
    res = run_bse(e)
    assert res.status == "complete", res.per_endpoint
    wins = [(a, b) for k, a, b in site.requests if k == "ca"]
    assert wins and wins[0][0] == "20261001" and wins[-1][1] == "20261128" and all(a <= b for a, b in wins)
    st = ledger_state(e, CA)
    assert set(st.values()) <= {"fetched", "empty"} and "fetched" in st.values()
    assert ledger_events(e, CA, "failed") == []
    ent = e.store.entries(f"backfill_{CA}")
    assert e.store.read_bytes(f"backfill_{CA}", ent[0].sha256) in (b"[]", json.dumps([ca_row(i) for i in range(3)]).encode())


def test_corp_actions_object_instead_of_array_is_failed(tmp_path):
    e = env(tmp_path, [CA], start="2026-10-01")
    e.driver.fetch_hook = lambda n, url: fetch_ok(b'{"Table":[]}', url=url, headers={"content-type": "application/json"})
    run_bse(e)
    assert "failed" in ledger_state(e, CA).values() and "fetched" not in ledger_state(e, CA).values()


def test_the_probe_of_a_list_endpoint_does_not_look_for_a_day_in_the_file(tmp_path):
    from investos.backfill.probe import load_probe_file, probe_json_path
    from investos.backfill.runner import run_probe
    e = env(tmp_path, ["bse_gsm"], start="2026-11-02")
    probe_json_path(e.cfg).unlink()
    e.driver.fetch_hook = Site(holidays=["2026-11-25"])
    run_probe(e.cfg, browser=tr_bse(e), manifest=e.store, clock=e.clock, sleeper=e.sleeper, notifier=e.notifier,
              monotonic=e.mono, wall_clock=e.wall, hostname=e.hostname, endpoints=e.eps())
    got = load_probe_file(e.cfg)["bse_gsm"]
    assert got.status == "confirmed", got.reasons


def test_example_toml_has_a_commented_access_block_for_each_new_source():
    t = EXAMPLE_TOML.read_text(encoding="utf-8")
    for s in [f"backfill_{i}" for i in [CA, *SURV]]:
        assert re.search(rf"^# *\[collect\.access\.{s}\]\s*\n# *mode = \"real_browser\"\s*\n# *daily_cap = 9000", t, re.M), s

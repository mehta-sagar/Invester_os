"""Government / industry adapters (spec: specs/collect_gov.md, task S1-T11). All honest, GET only.

AMFI NAVAll snapshot and per-AMC NAV history windows, NSDL FPI daily trends pages, RBI current-rates pages, SEBI
newest orders listings. The collector base does the HTTP, the byte-exact storing and the access rules; here each class
only names its keys and URLs and refuses bodies that are not the data (``check_body``, regular expressions only).
History is AMFI only: the other sites page by POST, which the GET-only Transport cannot do (spec, "Why only AMFI").
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

from investos.acquire.base import (AccessMode, BodyVerdict, Collector, Outcome, Response, RunRange, RunResult)
from investos.acquire.registry import register_adapter

__all__ = ["AmfiNavAllCollector", "AmfiNavHistoryCollector", "NsdlFpiCollector", "RbiRatesCollector",
           "SebiOrdersCollector", "HistWindow", "history_windows", "AMFI_MF_IDS", "WindowLedger", "GovLedgerError",
           "HistoryResult", "run_daily", "run_history", "run_smoke", "main", "ADAPTERS", "SOURCES", "DAILY_SOURCES",
           "HIST_FIRST", "HIST_SPAN"]

IST = ZoneInfo("Asia/Kolkata")
HIST_FIRST = date(2006, 4, 1)
HIST_SPAN = 90
SOURCES = ("amfi_navall", "amfi_navhist", "nsdl_fpi", "rbi_rates", "sebi_orders")
DAILY_SOURCES = ("amfi_navall", "nsdl_fpi", "rbi_rates", "sebi_orders")
_MONTHS = {m: i + 1 for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_MON3 = tuple(_MONTHS)
_FULL = {m: i + 1 for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                         "September", "October", "November", "December"])}
_DMY_ROW = re.compile(rb";(\d{2})-([A-Z][a-z]{2})-(\d{4})[ \t]*\r?$", re.M)
_DMY_ANY = re.compile(rb"\b(\d{2})-([A-Z][a-z]{2})-(\d{4})\b")
_TAG = re.compile(rb"<[^>]*>")
_SEBI_ROW = re.compile(rb"<td[^>]*>\s*([A-Z][a-z]{2}) (\d{2}), (\d{4})\s*</td>")
_SEBI_TOTAL = re.compile(rb"of\s+[\d,]+\s+records")
_RBI_ASAT = re.compile(rb"As at [^)]*?of ([A-Za-z]+) (\d{1,2}), (\d{4})")
_BLOCK_REASON = re.compile(r"^(blocked http|challenge page|host .* blocked)")
NAVALL_HEADER = b"Scheme Code;ISIN Div Payout/ ISIN Growth;"
HIST_HEADER = b"Scheme Code;NAV Name;Plan;Option;"
FORM_MARKER = b"ctl00_amfiHomeContent_"

AMFI_MF_IDS: tuple[tuple[int, str], ...] = (
    (62, '360 ONE Mutual Fund'),
    (85, 'Abakkus Mutual Fund'),
    (39, 'ABN AMRO Mutual Fund'),
    (3, 'Aditya Birla Sun Life Mutual Fund'),
    (50, 'AEGON Mutual Fund'),
    (1, 'Alliance Capital Mutual Fund'),
    (86, 'AlphaGrep Mutual Fund'),
    (80, 'Angel One Mutual Fund'),
    (87, 'ASK MUTUAL FUND'),
    (53, 'Axis Mutual Fund'),
    (75, 'Bajaj Finserv Mutual Fund'),
    (48, 'Bandhan Mutual Fund'),
    (46, 'Bank of India Mutual Fund'),
    (4, 'Baroda BNP Paribas Mutual Fund'),
    (36, 'Benchmark Mutual Fund'),
    (59, 'BNP Paribas Mutual Fund'),
    (32, 'Canara Robeco Mutual Fund'),
    (81, 'Capitalmind Mutual Fund'),
    (91, 'Carnelian Mutual Fund'),
    (84, 'Choice Mutual Fund'),
    (60, 'Daiwa Mutual Fund'),
    (31, 'DBS Chola Mutual Fund'),
    (38, 'Deutsche Mutual Fund'),
    (6, 'DSP Mutual Fund'),
    (47, 'Edelweiss Mutual Fund'),
    (40, 'Fidelity Mutual Fund'),
    (51, 'Fortis Mutual Fund'),
    (27, 'Franklin Templeton Mutual Fund'),
    (8, 'GIC Mutual Fund'),
    (49, 'Goldman Sachs Mutual Fund'),
    (63, 'Groww Mutual Fund'),
    (9, 'HDFC Mutual Fund'),
    (76, 'Helios Mutual Fund'),
    (37, 'HSBC Mutual Fund'),
    (20, 'ICICI Prudential Mutual Fund'),
    (57, 'IDBI Mutual Fund'),
    (11, 'IL&F S Mutual Fund'),
    (65, 'IL&FS Mutual Fund (IDF)'),
    (14, 'ING Mutual Fund'),
    (42, 'Invesco Mutual Fund'),
    (70, 'ITI Mutual Fund'),
    (82, 'Jio BlackRock Mutual Fund'),
    (16, 'JM Financial Mutual Fund'),
    (43, 'JPMorgan Mutual Fund'),
    (17, 'Kotak Mahindra Mutual Fund'),
    (56, 'L&T Mutual Fund'),
    (88, 'Lakshya Mutual Fund'),
    (18, 'LIC Mutual Fund'),
    (69, 'Mahindra Manulife Mutual Fund'),
    (92, 'Marcellus Mutual Fund'),
    (45, 'Mirae Asset Mutual Fund'),
    (89, 'Monarch Mutual Fund'),
    (19, 'Morgan Stanley Mutual Fund'),
    (55, 'Motilal Oswal Mutual Fund'),
    (54, 'Navi Mutual Fund'),
    (93, 'NEO MUTUAL FUND'),
    (21, 'Nippon India Mutual Fund'),
    (73, 'NJ Mutual Fund'),
    (90, 'Nuvama Mutual Fund'),
    (78, 'Old Bridge Mutual Fund'),
    (58, 'PGIM India Mutual Fund'),
    (44, 'PineBridge Mutual Fund'),
    (34, 'PNB Mutual Fund'),
    (64, 'PPFAS Mutual Fund'),
    (10, 'Principal Mutual Fund'),
    (13, 'quant Mutual Fund'),
    (41, 'Quantum Mutual Fund'),
    (74, 'Samco Mutual Fund'),
    (22, 'SBI Mutual Fund'),
    (52, 'Shinsei Mutual Fund'),
    (67, 'Shriram Mutual Fund'),
    (2, 'Standard Chartered Mutual Fund'),
    (24, 'SUN F&C Mutual Fund'),
    (33, 'Sundaram Mutual Fund'),
    (25, 'Tata Mutual Fund'),
    (26, 'Taurus Mutual Fund'),
    (72, 'Trust Mutual Fund'),
    (79, 'Unifi Mutual Fund'),
    (61, 'Union Mutual Fund'),
    (28, 'UTI Mutual Fund'),
    (83, 'The Wealth Company Mutual Fund'),
    (71, 'WhiteOak Capital Mutual Fund'),
    (77, 'Zerodha CASE Mutual Fund'),
    (29, 'Zurich India Mutual Fund'),
)


def _dmy(d: date) -> str:
    return f"{d.day:02d}-{_MON3[d.month - 1]}-{d.year}"


def _text(body: bytes) -> bytes:
    return re.sub(rb"\s+", b" ", _TAG.sub(b" ", body.replace(b"&nbsp;", b" ")))


def _dates(rx: re.Pattern, body: bytes) -> list[date]:
    out = []
    for m in rx.finditer(body):
        try:
            out.append(date(int(m.group(3)), _MONTHS[m.group(2).decode()], int(m.group(1))))
        except (KeyError, ValueError):
            pass
    return out


def _unreadable(why: str) -> BodyVerdict:
    return BodyVerdict(Outcome.UNREADABLE, "check: " + why)


class _GovCollector(Collector):
    access_mode = AccessMode.HONEST
    date_keyed = False
    date_check_waiver = None
    archive = False
    page_limit = None
    extra_headers: Mapping[str, str] = {}

    def __init__(self, *a, only_keys: Sequence[str] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._only = None if only_keys is None else tuple(only_keys)

    def keys(self, run_range: RunRange) -> Iterable[str]:
        ks = list(self._keys(run_range))
        return ks if self._only is None else [k for k in ks if k in self._only]

    def _today(self) -> date:
        return self._clock().astimezone(IST).date()

    def _days(self, rr: RunRange) -> Iterable[date]:
        d = rr.start
        while d <= rr.end:
            yield d
            d += timedelta(days=1)

    @staticmethod
    def _http(resp: Response) -> BodyVerdict | None:
        if not 200 <= resp.status <= 299:
            return BodyVerdict(Outcome.UNREADABLE, f"http {resp.status}")
        return None


@register_adapter
class AmfiNavAllCollector(_GovCollector):
    source = "amfi_navall"
    source_version = "amfi-navall-v1"
    URL = "https://portal.amfiindia.com/spages/NAVAll.txt"

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"navall/{d.isoformat()}" for d in self._days(run_range)]

    def url(self, key: str) -> str:
        return self.URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if not resp.body.startswith(NAVALL_HEADER):
            return _unreadable("NAVAll header line missing")
        dates = _dates(_DMY_ROW, resp.body)
        if len(dates) < 1000:
            return _unreadable(f"only {len(dates)} NAV rows")
        today = self._today()
        if not today - timedelta(days=10) <= max(dates) <= today + timedelta(days=1):
            return _unreadable(f"newest NAV date {max(dates)} outside 10 days before {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(dates))


@dataclass(frozen=True)
class HistWindow:
    mf_id: int
    start: date
    end: date

    @property
    def key(self) -> str:
        return f"{self.mf_id}/{self.start.isoformat()}_{self.end.isoformat()}"


def history_windows(today: date, first: date = HIST_FIRST, span: int = HIST_SPAN) -> list[tuple[date, date]]:
    """Consecutive span-day windows from ``first`` whose end is at most yesterday (only complete windows)."""
    out, a = [], first
    while a + timedelta(days=span - 1) <= today - timedelta(days=1):
        out.append((a, a + timedelta(days=span - 1)))
        a += timedelta(days=span)
    return out


@register_adapter
class AmfiNavHistoryCollector(_GovCollector):
    source = "amfi_navhist"
    source_version = "amfi-navhist-v1"
    URL = "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx"

    def __init__(self, windows: Sequence[HistWindow], **kw) -> None:
        super().__init__(**kw)
        self._windows = {w.key: w for w in windows}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return list(self._windows)

    def url(self, key: str) -> str:
        w = self._windows[key]
        return f"{self.URL}?mf={w.mf_id}&frmdt={_dmy(w.start)}&todt={_dmy(w.end)}"

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        w = self._windows.get(key)
        if w is None:
            return _unreadable("unknown window key")
        body = resp.body
        if body.startswith(HIST_HEADER):
            dates = _dates(_DMY_ROW, body)
            if not dates:
                return BodyVerdict(Outcome.FETCHED_EMPTY, "header only", 0)
            if min(dates) < w.start or max(dates) > w.end:
                return _unreadable(f"row date {min(dates)}..{max(dates)} outside window {w.start}..{w.end}")
            return BodyVerdict(Outcome.FETCHED, "", len(dates))
        if FORM_MARKER in body[:50000] and not _dates(_DMY_ROW, body):
            return BodyVerdict(Outcome.MISSING_HOLIDAY, "no data for window")
        return _unreadable("not a NAV history report")


@register_adapter
class NsdlFpiCollector(_GovCollector):
    source = "nsdl_fpi"
    source_version = "nsdl-fpi-v1"
    URLS = {"latest": "https://www.fpi.nsdl.co.in/Reports/Latest.aspx",
            "monthly": "https://www.fpi.nsdl.co.in/web/Reports/Monthly.aspx"}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"{k}/{d.isoformat()}" for d in self._days(run_range) for k in self.URLS]

    def url(self, key: str) -> str:
        return self.URLS[key.split("/", 1)[0]]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        text = _text(resp.body)
        need = b"Daily Trends in FPI Investments" if key.startswith("latest/") else b"Reporting Date"
        if b"FPI Investments" not in text or need not in text:
            return _unreadable(f"{need.decode()} not on the page")
        dates = _dates(_DMY_ANY, text)
        if not dates:
            return _unreadable("no report date on the page")
        today = self._today()
        if min(dates) < today - timedelta(days=45) or max(dates) > today + timedelta(days=1):
            return _unreadable(f"report dates {min(dates)}..{max(dates)} outside 45 days around {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(dates))


@register_adapter
class RbiRatesCollector(_GovCollector):
    source = "rbi_rates"
    source_version = "rbi-rates-v1"
    HOME = "https://www.rbi.org.in/home.aspx"
    NSDP = "https://www.rbi.org.in/scripts/BS_NSDPDisplay.aspx?param=4"

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        out: list[str] = []
        for d in self._days(run_range):
            iso = d.isocalendar()
            out += [f"home/{d.isoformat()}", f"nsdp/{iso[0]}-W{iso[1]:02d}"]
        return out

    def url(self, key: str) -> str:
        return self.HOME if key.startswith("home/") else self.NSDP

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        text = _text(resp.body)
        if key.startswith("nsdp/"):
            if b"Policy Repo Rate" not in text or b"Treasury Bill" not in text:
                return _unreadable("weekly supplement rows missing")
            return BodyVerdict(Outcome.FETCHED)
        if b"Policy Repo Rate" not in text or b"INR / 1 USD" not in text:
            return _unreadable("current-rates box missing")
        m = _RBI_ASAT.search(text)
        month = _FULL.get(m.group(1).decode()) if m else None
        if m is None or month is None:
            return _unreadable("'As at' rate date missing")
        d = date(int(m.group(3)), month, int(m.group(2)))
        today = self._today()
        if not today - timedelta(days=10) <= d <= today + timedelta(days=1):
            return _unreadable(f"rate date {d} outside 10 days before {today}")
        return BodyVerdict(Outcome.FETCHED)


@register_adapter
class SebiOrdersCollector(_GovCollector):
    source = "sebi_orders"
    source_version = "sebi-orders-v1"
    SMID = {"ao": 6, "chair_members": 2, "settlement_board": 3, "ed_cgm": 133}
    URL = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid={n}"

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"{k}/{d.isoformat()}" for d in self._days(run_range) for k in self.SMID]

    def url(self, key: str) -> str:
        return self.URL.format(n=self.SMID[key.split("/", 1)[0]])

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        rows = []
        for m in _SEBI_ROW.finditer(resp.body):
            try:
                rows.append(date(int(m.group(3)), _MONTHS[m.group(1).decode()], int(m.group(2))))
            except (KeyError, ValueError):
                pass
        if not rows or not _SEBI_TOTAL.search(_text(resp.body)):
            return _unreadable("no order rows or record count")
        today = self._today()
        if not today - timedelta(days=400) <= max(rows) <= today + timedelta(days=1):
            return _unreadable(f"newest order date {max(rows)} outside 400 days before {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


ADAPTERS = (AmfiNavAllCollector, AmfiNavHistoryCollector, NsdlFpiCollector, RbiRatesCollector, SebiOrdersCollector)
_CLASS = {c.source: c for c in ADAPTERS}


# --------------------------------------------------------------------------- window ledger
class GovLedgerError(Exception):
    pass


def _fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class WindowLedger:
    """Append-only per-source ledger of finished history keys (spec R3, R4). Strict reader: fail closed."""
    _KEYS = {"schema", "key", "status", "run_id", "ts"}

    def __init__(self, cfg, source: str) -> None:
        self.path = Path(cfg.zones["ledger"]) / "gov" / f"{source}.windows.jsonl"

    def read(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        out: dict[str, str] = {}
        data = self.path.read_bytes()
        if data and not data.endswith(b"\n"):
            raise GovLedgerError(f"{self.path}: torn last line")
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            try:
                obj = json.loads(line)
                ok = isinstance(obj, dict) and set(obj) == self._KEYS and obj["schema"] == 1 \
                    and obj["status"] in ("fetched", "empty") and isinstance(obj["key"], str)
            except ValueError:
                ok = False
            if not ok:
                raise GovLedgerError(f"{self.path}: bad line {n}")
            out[obj["key"]] = obj["status"]
        return out

    def append(self, key: str, status: str, run_id: str, ts: datetime) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"schema": 1, "key": key, "status": status, "run_id": run_id, "ts": _fmt_ts(ts)},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
        existed = self.path.exists()
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        if not existed:
            dfd = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)


# --------------------------------------------------------------------------- runs
def _today_of(now: datetime) -> date:
    return now.astimezone(IST).date()


def run_daily(cfg, *, now: datetime, transport, manifest, sources: Sequence[str] | None = None,
              dry_run: bool = False, **ckw):
    """One collector per selected daily source over today's IST date (spec R6)."""
    chosen = list(sources) if sources else list(DAILY_SOURCES)
    for s in chosen:
        if s not in DAILY_SOURCES:
            raise ValueError(f"{s!r} is not a daily source (daily sources: {', '.join(DAILY_SOURCES)})")
    day = _today_of(now)
    rr = RunRange(day, day)
    out: dict = {}
    for s in chosen:
        c = _CLASS[s](transport=transport, manifest=manifest, cfg=cfg, **ckw)
        if dry_run:
            out[s] = list(c.keys(rr))
        else:
            out[s] = c.run(rr)
    return out


@dataclass(frozen=True)
class HistoryResult:
    todo_windows: int          # window groups with at least one key left
    todo_keys: int
    groups_run: int
    http_calls: int
    stopped: str | None        # reason when a group aborted, else None


def run_history(cfg, *, now: datetime, transport, manifest, first: date = HIST_FIRST,
                mf_ids: Sequence[int] | None = None, max_windows: int | None = None, dry_run: bool = False,
                **ckw) -> HistoryResult:
    """AMFI NAV history, time-major, resumable through the manifest and the window ledger (spec R2 to R5)."""
    ledger = WindowLedger(cfg, "amfi_navhist")
    done = ledger.read()                                             # GovLedgerError before any request
    ids = list(mf_ids) if mf_ids is not None else [i for i, _ in AMFI_MF_IDS]
    groups = []
    for a, b in history_windows(_today_of(now), first):
        todo = [HistWindow(i, a, b) for i in ids]
        todo = [w for w in todo if w.key not in done and manifest.get_by_key("amfi_navhist", w.key) is None]
        if todo:
            groups.append((a, b, todo))
    total_keys = sum(len(g[2]) for g in groups)
    if dry_run:
        return HistoryResult(len(groups), total_keys, 0, 0, None)
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "gov-history"
    calls, ran, stopped = 0, 0, None
    for a, b, wins in groups:
        if max_windows is not None and ran >= max_windows:
            break
        c = AmfiNavHistoryCollector(windows=wins, transport=transport, manifest=manifest, cfg=cfg, **ckw)
        res = c.run(RunRange(a, b))
        ran += 1
        calls += res.http_calls
        for key, o in res.outcomes.items():
            if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY):
                ledger.append(key, "fetched", run_id, clock())
            elif o is Outcome.MISSING_HOLIDAY:
                ledger.append(key, "empty", run_id, clock())
        if res.status == "aborted":
            stopped = f"window {a}..{b} aborted"
            break
    return HistoryResult(len(groups), total_keys, ran, calls, stopped)


def _gap_reasons(res: RunResult) -> list[str]:
    try:
        return [g.get("reason", "") for g in json.loads(Path(res.sidecar_path).read_text())["gaps"]]
    except (OSError, ValueError, KeyError):
        return []


def run_smoke(cfg, *, now: datetime, transport, manifest, **ckw) -> dict[str, str]:
    """One honest request per source (spec R10). A block means the source needs a real browser."""
    day = _today_of(now)
    out: dict[str, str] = {}
    for s in SOURCES:
        if s == "amfi_navhist":
            wins = history_windows(day)
            if not wins:
                out[s] = "failed no complete window"
                continue
            w = HistWindow(3, *wins[-1])               # 3 = Aditya Birla Sun Life, always has data
            c = AmfiNavHistoryCollector(windows=[w], transport=transport, manifest=manifest, cfg=cfg, **ckw)
            rr, key = RunRange(w.start, w.end), w.key
        else:
            rr = RunRange(day, day)
            key = next(iter(_CLASS[s](transport=transport, manifest=manifest, cfg=cfg, **ckw).keys(rr)))
            c = _CLASS[s](transport=transport, manifest=manifest, cfg=cfg, only_keys=[key], **ckw)
        res = c.run(rr)
        o = res.outcomes.get(key)
        if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY, Outcome.MISSING_HOLIDAY, Outcome.SKIPPED):
            out[s] = "ok"
        elif any(_BLOCK_REASON.match(r) for r in _gap_reasons(res)):
            out[s] = "needs real browser"
        else:
            out[s] = "failed " + "; ".join(_gap_reasons(res))[:120]
    return out


# --------------------------------------------------------------------------- CLI
USAGE = ("usage: investos collect gov [--source S] [--daily|--history] [--dry-run] [--max-windows N]\n"
         "       investos collect gov --smoke\n"
         f"sources: {', '.join(SOURCES)}, mf, mf_index, amfi_monthly_note, mf_portfolio (S1-T12)\n"
         "macro (S1-T22): macro_index, mospi_cpi, oea_wpi, cga_accounts, ppac_consumption, coal_msg, amfi_mcap, "
         "fada_press, ibbi_pa, eia_wti")


def main(args: list[str], *, notifier=None) -> int:
    """Exit 0 ran, 1 start refused (contact, config, access state, bad ledger), 2 usage (spec R7)."""
    source = None
    flags: set[str] = set()
    max_windows = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--source" and i + 1 < len(args):
            source = args[i + 1]
            i += 2
            continue
        if a == "--max-windows" and i + 1 < len(args) and args[i + 1].isdigit() and int(args[i + 1]) >= 1:
            max_windows = int(args[i + 1])
            i += 2
            continue
        if a in ("--daily", "--history", "--dry-run", "--smoke"):
            flags.add(a)
            i += 1
            continue
        print(USAGE)
        return 2
    history = "--history" in flags
    from investos.acquire.gov_mf import MF_HISTORY_SLICE, MF_SOURCES
    mf_only = source in MF_SOURCES or source == "mf"                 # S1-T12: MF sources run through gov_mf
    from investos.acquire.gov_macro import MACRO_HISTORY_SLICE, MACRO_SOURCES
    macro_only = source in MACRO_SOURCES or source == "macro"        # S1-T22: macro sources run through gov_macro
    macro_srcs = None if source in (None, "macro") else [source]
    any_only = mf_only or macro_only
    mf_srcs = None if source in (None, "mf") else [source]
    if ("--daily" in flags and history) or ("--smoke" in flags and (flags - {"--smoke"} or source or max_windows)) \
            or (source is not None and source not in SOURCES and not any_only) or (max_windows is not None and not history) \
            or (history and source not in (None, "amfi_navhist") and not any_only) \
            or ("--smoke" in flags and any_only) \
            or (not history and "--smoke" not in flags and source == "amfi_navhist"):
        print(USAGE)
        return 2
    from types import SimpleNamespace
    from investos.core.config import ConfigError, load_config
    try:
        if "INVESTOS_ROOT" in os.environ or "INVESTOS_CONFIG" in os.environ:
            cfg = load_config()
        else:
            cwd = Path.cwd()
            top = next((d for d in [cwd, *cwd.parents] if (d / "pyproject.toml").is_file()), None)
            cfg = load_config(repo_root=top)
    except ConfigError as e:
        print(f"investos collect gov: {e}", file=sys.stderr)
        return 1
    from investos.acquire.access import AccessState, AccessStateError
    from investos.acquire.base import _check_contact
    try:
        _check_contact(cfg.collect.contact, SimpleNamespace(real_network=True))
    except ValueError as e:
        print(f"investos collect gov: {e}", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    involved = ["amfi_navhist"] if history else ([source] if source else list(SOURCES if "--smoke" in flags else DAILY_SOURCES))
    if any_only:
        involved = [s for s in involved if s in SOURCES]
    if "--smoke" not in flags and (source is None or mf_only):
        involved += list(MF_SOURCES)
    if "--smoke" in flags or source is None or macro_only:
        involved += list(MACRO_SOURCES)
    try:
        for s in involved:
            AccessState(cfg, s, clock=lambda: now).events()
    except AccessStateError as e:
        print(f"investos collect gov: access state unreadable: {e}", file=sys.stderr)
        return 1
    from investos.acquire.manifest import ManifestStore
    from investos.acquire.transport import UrllibTransport
    from investos.core.notify import NullNotifier
    transport = UrllibTransport(max_body_bytes=cfg.collect.max_body_bytes)
    notifier = notifier if notifier is not None else NullNotifier()      # the CLI entry wires the macOS notifier
    manifest = ManifestStore.from_config(cfg)
    dry = "--dry-run" in flags
    if history and max_windows is None:
        max_windows = MF_HISTORY_SLICE if mf_only else (MACRO_HISTORY_SLICE if macro_only else 5)     # one hourly slice (spec R10); pass --max-windows N for more
    try:
        if "--smoke" in flags:
            for s, v in run_smoke(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier).items():
                print(f"{s}: {v}")
            from investos.acquire import gov_macro
            for s, v in gov_macro.run_macro_smoke(cfg, now=now, transport=transport, manifest=manifest,
                                                  notifier=notifier).items():
                print(f"{s}: {v}")
            return 0
        if history and macro_only:
            return _macro_history(cfg, now, transport, manifest, notifier, max_windows, dry, macro_srcs, MACRO_HISTORY_SLICE)
        if history and mf_only:
            return _mf_history(cfg, now, transport, manifest, notifier, max_windows, dry, mf_srcs, MF_HISTORY_SLICE)
        if history:
            res = run_history(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                              max_windows=max_windows, dry_run=dry)
            if res is not None:
                print(f"history: {res.todo_windows} windows / {res.todo_keys} keys left, ran {res.groups_run}, "
                      f"{res.http_calls} requests" + (f", stopped: {res.stopped}" if res.stopped else ""))
            if source is None:
                rc = _mf_history(cfg, now, transport, manifest, notifier, None, dry, None, MF_HISTORY_SLICE)
                return _macro_history(cfg, now, transport, manifest, notifier, None, dry, None, MACRO_HISTORY_SLICE) or rc
            return 0
        if mf_only:
            return _mf_daily(cfg, now, transport, manifest, notifier, dry, mf_srcs)
        if macro_only:
            return _macro_daily(cfg, now, transport, manifest, notifier, dry, macro_srcs)
        res = run_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                        sources=[source] if source else None, dry_run=dry)
    except GovLedgerError as e:
        print(f"investos collect gov: {e}", file=sys.stderr)
        return 1
    for s, r in (res or {}).items():
        if dry:
            print(f"daily {s}: {', '.join(r)}")
        else:
            print(f"{s}: {r.status} ({r.http_calls} requests)")
    if source is None:
        rc = _mf_daily(cfg, now, transport, manifest, notifier, dry, None)
        return _macro_daily(cfg, now, transport, manifest, notifier, dry, None) or rc
    return 0


def _mf_daily(cfg, now, transport, manifest, notifier, dry, sources) -> int:
    from investos.acquire import gov_mf
    res = gov_mf.run_mf_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                              sources=sources, dry_run=dry)
    for s, r in res.items():
        if dry:
            print(f"daily {s}: {', '.join(r)}")
        else:
            print(f"{s}: {r.status} ({r.http_calls} requests)")
    return 0


def _mf_history(cfg, now, transport, manifest, notifier, max_files, dry, sources, default_slice) -> int:
    from investos.acquire import gov_mf
    res = gov_mf.run_mf_history(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                                sources=sources, dry_run=dry, max_files=max_files or default_slice)
    print(f"mf history: {res.todo_keys} files left, ran {res.groups_run}, {res.http_calls} requests"
          + (f", stopped: {res.stopped}" if res.stopped else ""))
    return 0


def _macro_daily(cfg, now, transport, manifest, notifier, dry, sources) -> int:
    from investos.acquire import gov_macro
    res = gov_macro.run_macro_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                                    sources=sources, dry_run=dry)
    for s, r in res.items():
        if dry:
            print(f"daily {s}: {', '.join(r)}")
        else:
            print(f"{s}: {r.status} ({r.http_calls} requests)")
    return 0


def _macro_history(cfg, now, transport, manifest, notifier, max_files, dry, sources, default_slice) -> int:
    from investos.acquire import gov_macro
    res = gov_macro.run_macro_history(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                                      sources=sources, dry_run=dry, max_files=max_files or default_slice)
    print(f"macro history: {res.todo_keys} items left, ran {res.groups_run}, {res.http_calls} requests"
          + (f", stopped: {res.stopped}" if res.stopped else ""))
    return 0

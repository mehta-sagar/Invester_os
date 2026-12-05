"""Macro and public-data collectors (task S1-T22), honest GET only, built like gov_mf.py.

MOSPI CPI (JSON API), OEA WPI and core-industry workbooks, CGA monthly accounts (HTML), PPAC product-wise consumption,
coal ministry monthly statistics PDFs, AMFI half-yearly market-cap lists, FADA press-release PDFs, IBBI public
announcements (table pages) and the EIA WTI daily workbook. Where a site only lists its files on a page, the listing
page is stored each IST day (``macro_index``, like ``mf_index``) and the links on it are the only file URLs ever
requested. Files are stored byte-exact and never parsed here; ``check_body`` refuses bodies that are not the data.
Regular expressions only (plus ``json`` for the CPI reply). Not built: Grid-India daily PSP (its list is a script-
rendered page fed by a POST API, which the GET-only transport cannot call), see reports/S1-T22/BUILD.md.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Sequence
from urllib.parse import quote, unquote

from investos.acquire.base import BodyVerdict, Outcome, Response, RunRange
from investos.acquire.gov import (_BLOCK_REASON, _MON3, GovLedgerError, HistoryResult, WindowLedger,  # noqa: F401
                                  _GovCollector, _gap_reasons, _today_of, _unreadable)
from investos.acquire.gov_mf import _file_verdict
from investos.acquire.registry import register_adapter

__all__ = ["MacroFile", "extract_files", "fada_max_page", "ibbi_max_page", "cga_history_keys", "MacroIndexCollector",
           "MospiCpiCollector", "OeaWpiCollector", "CgaAccountsCollector", "PpacConsumptionCollector",
           "CoalMsgCollector", "AmfiMcapCollector", "FadaPressCollector", "IbbiAnnouncementCollector",
           "EiaWtiCollector", "run_macro_daily", "run_macro_history", "run_macro_smoke", "MACRO_SOURCES",
           "INDEX_CODES", "FILE_SOURCE", "DAILY_FILE_CAP", "MACRO_HISTORY_SLICE", "ADAPTERS"]

MACRO_SOURCES = ("macro_index", "mospi_cpi", "oea_wpi", "cga_accounts", "ppac_consumption", "coal_msg", "amfi_mcap",
                 "fada_press", "ibbi_pa", "eia_wti")
INDEX_CODES = ("oea", "ppac", "coal", "amfi_mcap", "fada")
FILE_SOURCE = {"oea": "oea_wpi", "ppac": "ppac_consumption", "coal": "coal_msg", "amfi_mcap": "amfi_mcap",
               "fada": "fada_press"}
CODE_OF = {v: k for k, v in FILE_SOURCE.items()}
HIST_SOURCES = ("mospi_cpi", "oea_wpi", "cga_accounts", "ppac_consumption", "coal_msg", "amfi_mcap", "fada_press",
                "ibbi_pa")
OEA_SERIES = ("2223", "1112", "0405", "9394", "8182")           # series pages download_data_<yyyy>.asp
INDEX_PAGES = {"oea": OEA_SERIES, "ppac": ("0",), "coal": ("0",), "amfi_mcap": ("0",), "fada": ("0",)}
INDEX_URL = {"ppac": "https://ppac.gov.in/consumption/products-wise",
             "coal": "https://coal.gov.in/public-information/monthly-statistics-at-glance",
             "amfi_mcap": "https://www.amfiindia.com/otherdata/categorisation-of-stocks",
             "fada": "https://fada.in/press-release-list.php"}
OEA_HOST = "https://eaindustry.nic.in/"
CPI_URL = "https://api.mospi.gov.in/api/cpi/getCPIIndex?base_year=2012&year={y}"
CGA_URL = "https://cga.nic.in/writereaddata/MonthAccount/{mon}{y}/DATA{fy}.htm"
IBBI_URL = "https://ibbi.gov.in/public-announcement"
EIA_URL = "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls"
DAILY_FILE_CAP = 30                 # new files per source per daily run; the rest wait for the hourly history job
MACRO_HISTORY_SLICE = 40            # files per hourly history call (same idea as MF_HISTORY_SLICE)
CPI_FIRST_YEAR = 2011
CGA_FIRST = (2019, 4)
IBBI_DAILY_PAGES = 3
_MIN_PDF = 1024
_MIN_EIA = 100_000

_RX_OEA = re.compile(r"""href=["']/?((?:indx_download_[A-Za-z0-9_]+|eight_core_infra)/[^"'<>]+?\.xlsx?)["']""", re.I)
_RX_PPAC = re.compile(r"download\.php\?file=reports/([A-Za-z0-9]+)_PT(?:%20| )Consumption\.xlsx", re.I)
_RX_COAL = re.compile(r"""href=["'](?:https?://coal\.gov\.in)?(/sites/default/files/(\d{4}-\d{2})/(msg[^"'<>/]*?)\.pdf)["']""", re.I)
_RX_AMFI = re.compile(r"""(https?://[A-Za-z.]*amfiindia\.com)?(/[^"'\s<>\\]*?\.xlsx?)(?![A-Za-z0-9])""", re.I)
_RX_FADA = re.compile(r"""href=(?:"(images/press-release/[^"]+?\.pdf)"|'(images/press-release/[^']+?\.pdf)')""", re.I)
_RX_FADA_PG = re.compile(r"press-release-list\.php\?page=(\d+)")
_RX_IBBI_PG = re.compile(r"public-announcement\?page=(\d+)")
_RX_IBBI_DATE = re.compile(rb"\b(\d{2})-(\d{2})-(\d{4})\b")


@dataclass(frozen=True)
class MacroFile:
    code: str
    token: str
    url: str
    kind: str                   # xls | xlsx | pdf

    @property
    def key(self) -> str:
        return f"{self.code}/{self.token}"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _kind(path: str) -> str:
    return path.rsplit(".", 1)[1].lower()


def _enc(path: str) -> str:
    return quote(unquote(path), safe="/'()")


def extract_files(code: str, body: bytes) -> list[MacroFile]:
    """Files named on a listing page, first occurrence wins. Regular expressions only."""
    text = body.decode("utf-8", "replace").replace("\\/", "/").replace("&amp;", "&")
    seen: dict[str, MacroFile] = {}

    def add(f: MacroFile) -> None:
        seen.setdefault(f.key, f)

    if code == "oea":
        for m in _RX_OEA.finditer(text):
            tok = unquote(m.group(1))
            add(MacroFile(code, tok, OEA_HOST + _enc(tok), _kind(tok)))
    elif code == "ppac":
        for m in _RX_PPAC.finditer(text):
            add(MacroFile(code, m.group(1), f"https://ppac.gov.in/download.php?file=reports/{m.group(1)}_PT%20Consumption.xlsx",
                          "xlsx"))
    elif code == "coal":
        for m in _RX_COAL.finditer(text):
            add(MacroFile(code, f"{m.group(2)}/{m.group(3)}", "https://coal.gov.in" + _enc(m.group(1)), "pdf"))
    elif code == "amfi_mcap":
        for m in _RX_AMFI.finditer(text):
            path = unquote(m.group(2))
            name = path.rsplit("/", 1)[1].lower()
            if "market" not in name or "cap" not in name:
                continue
            host = m.group(1) or ("https://portal.amfiindia.com" if path.startswith("/spages/") else "https://www.amfiindia.com")
            add(MacroFile(code, _slug(name.rsplit(".", 1)[0]), host + _enc(path), _kind(path)))
    elif code == "fada":
        for m in _RX_FADA.finditer(text):
            path = unquote(m.group(1) or m.group(2))
            add(MacroFile(code, _slug(path.rsplit("/", 1)[1].rsplit(".", 1)[0]), "https://fada.in/" + _enc(path), "pdf"))
    return list(seen.values())


def fada_max_page(body: bytes) -> int:
    return max((int(n) for n in _RX_FADA_PG.findall(body.decode("utf-8", "replace"))), default=0)


def ibbi_max_page(body: bytes) -> int:
    return max((int(n) for n in _RX_IBBI_PG.findall(body.decode("utf-8", "replace"))), default=1)


def _macro_verdict(kind: str, body: bytes) -> BodyVerdict | None:
    if kind != "pdf":
        return _file_verdict(kind, body)
    if len(body) < _MIN_PDF:
        return _unreadable(f"only {len(body)} bytes")
    if not body.startswith(b"%PDF"):
        return _unreadable("not a PDF")
    return None


# --------------------------------------------------------------------------- listing pages
@register_adapter
class MacroIndexCollector(_GovCollector):
    source = "macro_index"
    source_version = "macro-index-v1"

    def __init__(self, *a, codes: Sequence[str] | None = None, pages: dict[str, Sequence[str]] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._codes = tuple(codes) if codes is not None else INDEX_CODES
        self._pages = {c: tuple(str(p) for p in ps) for c, ps in (pages or {}).items()}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"{c}/{p}/{d.isoformat()}" for d in self._days(run_range) for c in self._codes
                for p in self._pages.get(c, INDEX_PAGES[c])]

    def url(self, key: str) -> str:
        code, page, _ = key.split("/", 2)
        if code == "oea":
            return f"{OEA_HOST}download_data_{page}.asp"
        return INDEX_URL[code] + (f"?page={page}" if code == "fada" and page != "0" else "")

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        n = len(extract_files(key.split("/", 1)[0], resp.body))
        if n == 0:
            return _unreadable("no file links on the listing page")
        return BodyVerdict(Outcome.FETCHED, "", n)


class _MacroFileCollector(_GovCollector):
    def __init__(self, files: Sequence[MacroFile], **kw) -> None:
        super().__init__(**kw)
        self._files = {f.key: f for f in files}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return list(self._files)

    def url(self, key: str) -> str:
        return self._files[key].url

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        f = self._files.get(key)
        if f is None:
            return _unreadable("unknown file key")
        return _macro_verdict(f.kind, resp.body) or BodyVerdict(Outcome.FETCHED)


@register_adapter
class OeaWpiCollector(_MacroFileCollector):
    source = "oea_wpi"
    source_version = "oea-wpi-v1"


@register_adapter
class PpacConsumptionCollector(_MacroFileCollector):
    source = "ppac_consumption"
    source_version = "ppac-consumption-v1"


@register_adapter
class CoalMsgCollector(_MacroFileCollector):
    source = "coal_msg"
    source_version = "coal-msg-v1"


@register_adapter
class AmfiMcapCollector(_MacroFileCollector):
    source = "amfi_mcap"
    source_version = "amfi-mcap-v1"


@register_adapter
class FadaPressCollector(_MacroFileCollector):
    source = "fada_press"
    source_version = "fada-press-v1"


# --------------------------------------------------------------------------- direct sources
@register_adapter
class MospiCpiCollector(_GovCollector):
    """CPI (base 2012) index JSON for one year. Daily keys carry the IST date (the current year changes monthly)."""
    source = "mospi_cpi"
    source_version = "mospi-cpi-v1"

    def __init__(self, *a, years: Sequence[int] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._years = None if years is None else tuple(years)

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        if self._years is not None:
            return [f"cpi/{y}" for y in self._years]
        out: list[str] = []
        for d in self._days(run_range):
            out.append(f"cpi/{d.year}/{d.isoformat()}")
            if d.month == 1:
                out.append(f"cpi/{d.year - 1}/{d.isoformat()}")
        return out

    def url(self, key: str) -> str:
        return CPI_URL.format(y=int(key.split("/")[1]))

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        try:
            obj = json.loads(resp.body)
            rows = obj["data"]
        except (ValueError, KeyError, TypeError):
            return _unreadable("not the CPI JSON reply")
        if not isinstance(rows, list):
            return _unreadable("CPI data is not a list")
        if not rows:
            return BodyVerdict(Outcome.FETCHED_EMPTY, "no data for the year", 0)
        if not isinstance(rows[0], dict) or "index" not in rows[0] or "month" not in rows[0]:
            return _unreadable("CPI rows without index and month")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


def _cga_key(y: int, m: int) -> str:
    return f"cga/{_MON3[m - 1]}{y}"


def _back(y: int, m: int, n: int) -> tuple[int, int]:
    i = y * 12 + (m - 1) - n
    return i // 12, i % 12 + 1


def cga_history_keys(today: date) -> list[str]:
    """Months from two months ago back to April 2019, newest first (the latest months may be unpublished)."""
    y, m = _back(today.year, today.month, 2)
    out = []
    while (y, m) >= CGA_FIRST:
        out.append(_cga_key(y, m))
        y, m = _back(y, m, 1)
    return out


@register_adapter
class CgaAccountsCollector(_GovCollector):
    """CGA monthly accounts HTML (bare host; the www host has a bad certificate). 404 means not published yet."""
    source = "cga_accounts"
    source_version = "cga-accounts-v1"

    def __init__(self, *a, months: Sequence[str] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._months = None if months is None else tuple(months)

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        if self._months is not None:
            return list(self._months)
        out: list[str] = []
        for d in self._days(run_range):
            out += [_cga_key(*_back(d.year, d.month, 1)), _cga_key(d.year, d.month)]
        return out

    def url(self, key: str) -> str:
        mon, y = key[4:7], int(key[7:])
        m = _MON3.index(mon) + 1
        s = y if m >= 4 else y - 1
        return CGA_URL.format(mon=mon, y=y, fy=f"{s % 100:02d}{(s + 1) % 100:02d}")

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        if resp.status == 404:
            return BodyVerdict(Outcome.MISSING_HOLIDAY, "month not published")
        bad = self._http(resp)
        if bad:
            return bad
        low = resp.body[:60000].lower()
        if len(resp.body) < 2000 or b"<table" not in low or b"file or directory not found" in low:
            return _unreadable("no accounts table in the page")
        return BodyVerdict(Outcome.FETCHED)


@register_adapter
class IbbiAnnouncementCollector(_GovCollector):
    """IBBI public-announcement table pages (page 1 has the newest rows; deep pages are the history)."""
    source = "ibbi_pa"
    source_version = "ibbi-pa-v1"

    def __init__(self, *a, pages: Sequence[int] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._pages = None if pages is None else tuple(pages)

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        if self._pages is not None:
            return [f"page/{n}" for n in self._pages]
        return [f"p{n}/{d.isoformat()}" for d in self._days(run_range) for n in range(1, IBBI_DAILY_PAGES + 1)]

    def url(self, key: str) -> str:
        head, rest = key.split("/", 1)
        n = int(rest) if head == "page" else int(head[1:])
        return IBBI_URL + (f"?page={n}" if n > 1 else "")

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        dates = []
        for m in _RX_IBBI_DATE.finditer(resp.body):
            try:
                dates.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass
        if b"Public Announcement" not in resp.body or len(dates) < 3:
            return _unreadable("no public-announcement rows")
        if key.startswith("p1/"):
            today = self._today()
            if not today - timedelta(days=120) <= max(dates) <= today + timedelta(days=1):
                return _unreadable(f"newest date {max(dates)} outside 120 days before {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(dates))


@register_adapter
class EiaWtiCollector(_GovCollector):
    """EIA WTI spot daily workbook (1986 on), one dated snapshot per IST day."""
    source = "eia_wti"
    source_version = "eia-wti-v1"

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"wti/{d.isoformat()}" for d in self._days(run_range)]

    def url(self, key: str) -> str:
        return EIA_URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if len(resp.body) < _MIN_EIA:
            return _unreadable(f"only {len(resp.body)} bytes")
        return _file_verdict("xls", resp.body) or BodyVerdict(Outcome.FETCHED)


ADAPTERS = (MacroIndexCollector, MospiCpiCollector, OeaWpiCollector, CgaAccountsCollector, PpacConsumptionCollector,
            CoalMsgCollector, AmfiMcapCollector, FadaPressCollector, IbbiAnnouncementCollector, EiaWtiCollector)
_CLASS = {c.source: c for c in ADAPTERS}


# --------------------------------------------------------------------------- runs
def _chosen(sources: Sequence[str] | None) -> tuple[str, ...]:
    chosen = tuple(sources) if sources else MACRO_SOURCES
    for s in chosen:
        if s not in MACRO_SOURCES:
            raise ValueError(f"{s!r} is not a macro source (macro sources: {', '.join(MACRO_SOURCES)})")
    return chosen


def _codes_for(chosen: Sequence[str]) -> list[str]:
    codes = [c for c in INDEX_CODES if FILE_SOURCE[c] in chosen]
    return codes or (list(INDEX_CODES) if "macro_index" in chosen else [])


def _stored_files(manifest, day: date, pages: dict[str, Sequence[str]]) -> dict[str, list[MacroFile]]:
    out: dict[str, list[MacroFile]] = {}
    for code, ps in pages.items():
        seen: dict[str, MacroFile] = {}
        for p in ps:
            e = manifest.get_by_key("macro_index", f"{code}/{p}/{day.isoformat()}")
            if e is not None:
                for f in extract_files(code, manifest.read_bytes("macro_index", e.sha256)):
                    seen.setdefault(f.key, f)
        out[code] = list(seen.values())
    return out


def run_macro_daily(cfg, *, now: datetime, transport, manifest, sources: Sequence[str] | None = None,
                    dry_run: bool = False, **ckw):
    """Listing pages, then the files not stored yet (at most DAILY_FILE_CAP per source), then the direct sources."""
    chosen = _chosen(sources)
    day = _today_of(now)
    rr = RunRange(day, day)
    codes = _codes_for(chosen)
    out: dict = {}
    if codes:
        c = MacroIndexCollector(transport=transport, manifest=manifest, cfg=cfg, codes=codes, **ckw)
        out["macro_index"] = list(c.keys(rr)) if dry_run else c.run(rr)
    files = {} if dry_run else _stored_files(manifest, day, {c: INDEX_PAGES[c] for c in codes})
    for s in MACRO_SOURCES[1:]:
        if s not in chosen:
            continue
        if s in CODE_OF:
            if dry_run:
                continue
            todo = [f for f in files.get(CODE_OF[s], []) if manifest.get_by_key(s, f.key) is None][:DAILY_FILE_CAP]
            if todo:
                out[s] = _CLASS[s](files=todo, transport=transport, manifest=manifest, cfg=cfg, **ckw).run(rr)
            continue
        c = _CLASS[s](transport=transport, manifest=manifest, cfg=cfg, **ckw)
        if dry_run:
            out[s] = list(c.keys(rr))
        else:
            keys = [k for k in c.keys(rr) if manifest.get_by_key(s, k) is None]
            if keys:
                out[s] = _CLASS[s](only_keys=keys, transport=transport, manifest=manifest, cfg=cfg, **ckw).run(rr)
    return out


def _history_todo(manifest, ledgers: dict, done: dict, day: date, chosen: Sequence[str],
                  files: dict[str, list[MacroFile]], ibbi_max: int) -> list[tuple[str, object]]:
    """Ordered (source, item) pairs still to fetch: source priority order, newest first inside a source."""
    def left(s: str, key: str) -> bool:
        return key not in done[s] and manifest.get_by_key(s, key) is None

    todo: list[tuple[str, object]] = []
    for s in HIST_SOURCES:
        if s not in chosen:
            continue
        if s == "mospi_cpi":
            todo += [(s, y) for y in range(day.year - 1, CPI_FIRST_YEAR - 1, -1) if left(s, f"cpi/{y}")]
        elif s == "cga_accounts":
            todo += [(s, k) for k in cga_history_keys(day) if left(s, k)]
        elif s == "ibbi_pa":
            todo += [(s, n) for n in range(2, ibbi_max + 1) if left(s, f"page/{n}")]
        else:
            todo += [(s, f) for f in files.get(CODE_OF[s], []) if left(s, f.key)]
    return todo


def run_macro_history(cfg, *, now: datetime, transport, manifest, max_files: int | None = None, dry_run: bool = False,
                      sources: Sequence[str] | None = None, **ckw) -> HistoryResult:
    """Everything listed and not stored yet, resumable through the manifest and per-source ledgers."""
    chosen = _chosen(sources)
    ledgers = {s: WindowLedger(cfg, s) for s in HIST_SOURCES if s in chosen}
    done = {s: ledgers[s].read() if s in ledgers else {} for s in HIST_SOURCES}     # GovLedgerError before any request
    day = _today_of(now)
    rr = RunRange(day, day)
    codes = [c for c in _codes_for(chosen) if FILE_SOURCE[c] in chosen]
    pages = {c: list(INDEX_PAGES[c]) for c in codes}
    calls, stopped = 0, None
    if not dry_run:
        if codes:
            res = MacroIndexCollector(transport=transport, manifest=manifest, cfg=cfg, codes=codes, **ckw).run(rr)
            calls += res.http_calls
            if res.status == "aborted":
                stopped = "listing run aborted"
        if "fada" in codes and stopped is None:
            e = manifest.get_by_key("macro_index", f"fada/0/{day.isoformat()}")
            n = fada_max_page(manifest.read_bytes("macro_index", e.sha256)) if e is not None else 0
            if n >= 1:
                extra = [str(i) for i in range(1, n + 1)]
                res = MacroIndexCollector(transport=transport, manifest=manifest, cfg=cfg, codes=["fada"],
                                          pages={"fada": extra}, **ckw).run(rr)
                calls += res.http_calls
                pages["fada"] += extra
        if "ibbi_pa" in chosen and stopped is None:
            res = IbbiAnnouncementCollector(only_keys=[f"p1/{day.isoformat()}"], transport=transport, manifest=manifest,
                                            cfg=cfg, **ckw).run(rr)
            calls += res.http_calls
    ibbi_max = 1
    e = manifest.get_by_key("ibbi_pa", f"p1/{day.isoformat()}")
    if e is not None:
        ibbi_max = ibbi_max_page(manifest.read_bytes("ibbi_pa", e.sha256))
    files = _stored_files(manifest, day, pages)
    todo = _history_todo(manifest, ledgers, done, day, chosen, files, ibbi_max)
    total = len(todo)
    if dry_run:
        return HistoryResult(total, total, 0, 0, None)
    if stopped:
        return HistoryResult(total, total, 0, calls, stopped)
    if max_files is not None:
        todo = todo[:max_files]
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "gov-macro-history"
    ran = 0
    for s in HIST_SOURCES:
        items = [i for src, i in todo if src == s]
        if not items or stopped:
            continue
        common = dict(transport=transport, manifest=manifest, cfg=cfg, **ckw)
        if s == "mospi_cpi":
            c = MospiCpiCollector(years=items, **common)
        elif s == "cga_accounts":
            c = CgaAccountsCollector(months=items, **common)
        elif s == "ibbi_pa":
            c = IbbiAnnouncementCollector(pages=items, **common)
        else:
            c = _CLASS[s](files=items, **common)
        res = c.run(rr)
        ran += len(items)
        calls += res.http_calls
        for key, o in res.outcomes.items():
            if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY):
                ledgers[s].append(key, "fetched", run_id, clock())
            elif o is Outcome.MISSING_HOLIDAY:
                ledgers[s].append(key, "empty", run_id, clock())
        if res.status == "aborted":
            stopped = f"{s} run aborted"
    return HistoryResult(total, total, ran, calls, stopped)


def run_macro_smoke(cfg, *, now: datetime, transport, manifest, **ckw) -> dict[str, str]:
    """One honest request per source (file sources: their listing page). A block means a real browser is needed."""
    day = _today_of(now)
    rr = RunRange(day, day)
    out: dict[str, str] = {}
    for s in MACRO_SOURCES[1:]:
        if s in CODE_OF:
            code = CODE_OF[s]
            key = f"{code}/{INDEX_PAGES[code][0]}/{day.isoformat()}"
            c = MacroIndexCollector(transport=transport, manifest=manifest, cfg=cfg, codes=[code], only_keys=[key], **ckw)
        else:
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

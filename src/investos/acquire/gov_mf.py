"""Mutual-fund portfolio files and the AMFI monthly note (spec: specs/collect_gov.md, S1-T12 addendum). Honest GET only.

No official consolidated holdings file exists, so each AMC has a listing page that is read every day; the links on it
(they carry version tokens) are the only file URLs ever requested. Files are stored byte-exact, never parsed here.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Iterable, Sequence
from urllib.parse import urljoin

from investos.acquire.base import BodyVerdict, Outcome, Response, RunRange
from investos.acquire.gov import (IST, GovLedgerError, HistoryResult, WindowLedger, _GovCollector, _today_of,  # noqa: F401
                                  _unreadable)
from investos.acquire.registry import register_adapter

__all__ = ["MfFile", "extract_files", "MfIndexCollector", "AmfiMonthlyNoteCollector", "MfPortfolioCollector",
           "run_mf_daily", "run_mf_history", "MF_SOURCES", "MF_CODES", "LISTING_URL", "ADAPTERS", "MF_HISTORY_SLICE"]

MF_SOURCES = ("mf_index", "amfi_monthly_note", "mf_portfolio")
MF_CODES = ("amfi_note", "sbi", "nippon", "hdfc", "mirae")
MF_HISTORY_SLICE = 40
LISTING_URL = {
    "amfi_note": "https://www.amfiindia.com/research-information/amfi-data",
    "sbi": "https://www.sbimf.com/portfolios",
    "nippon": "https://mf.nipponindiaim.com/investor-service/downloads/factsheet-portfolio-and-other-disclosures",
    "hdfc": "https://www.hdfcfund.com/statutory-disclosure/portfolio/monthly-portfolio",
    "mirae": "https://www.miraeassetmf.co.in/downloads/portfolio",
}
_MONTH = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                          "september", "october", "november", "december"])}
_MON3 = {m[:3]: n for m, n in _MONTH.items()}
_MIN_FILE = 4096
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")

_RX = {
    "amfi_note": re.compile(r"https://portal\.amfiindia\.com/spages/am([a-z]{3})(\d{4})repo(?:revised)?\.xls\b"),
    "sbi": re.compile(r"""(?:https://www\.sbimf\.com)?(/docs/default-source/scheme-portfolios/all-schemes?-monthly-"""
                      r"""portfolio---as-on-\d{1,2}(?:st|nd|rd|th)-([a-z]+)-(\d{4})\.xlsx\?sfvrsn=[A-Za-z0-9_]+)""", re.I),
    "nippon": re.compile(r"""(/InvestorServices/FactsheetsDocuments/NIMF-MONTHLY-PORTFOLIO-\d{1,2}-([A-Za-z]+)-(\d{2})\.xls)\b"""),
    "hdfc": re.compile(r"""(https://files\.hdfcfund\.com/s3fs-public/[^"'\s<>\\]*?/Monthly%20([^"'\s<>\\/]*?)%20-%20\d{1,2}%20"""
                       r"""([A-Za-z]+)%20(\d{4})\.xlsx(?:\?VersionId=[A-Za-z0-9._\-]+)?)"""),
    "mirae": re.compile(r"""(/docs/default-source/portfolios/([A-Za-z0-9_\-]+?)_([a-z]{3})(\d{4})\.xlsx)\b"""),
}
_KIND = {"amfi_note": "xls", "sbi": "xlsx", "nippon": "xls", "hdfc": "xlsx", "mirae": "xlsx"}


@dataclass(frozen=True)
class MfFile:
    code: str
    month: str                  # YYYY-MM
    slug: str | None
    url: str
    kind: str                   # xls | xlsx

    @property
    def key(self) -> str:
        return f"{self.code}/{self.month}" + (f"/{self.slug}" if self.slug else "")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _ym(year: int, month: int | None) -> str | None:
    return f"{year:04d}-{month:02d}" if month and 1 <= month <= 12 and 1990 <= year <= 2100 else None


def extract_files(code: str, body: bytes) -> list[MfFile]:
    """Files named on an AMC listing page, first occurrence wins (spec M2). Regular expressions only."""
    text = body.decode("utf-8", "replace").replace("\\/", "/").replace("&amp;", "&")
    page = LISTING_URL[code]
    seen: dict[str, MfFile] = {}
    for m in _RX[code].finditer(text):
        if code == "amfi_note":
            url, ym, slug = m.group(0), _ym(int(m.group(2)), _MON3.get(m.group(1))), None
        elif code == "sbi":
            url, ym, slug = urljoin(page, m.group(1)), _ym(int(m.group(3)), _MONTH.get(m.group(2).lower())), None
        elif code == "nippon":
            mon = m.group(2).lower()
            url, ym, slug = urljoin(page, m.group(1)), _ym(2000 + int(m.group(3)), _MON3.get(mon[:3])), None
        elif code == "hdfc":
            url, ym, slug = m.group(1), _ym(int(m.group(4)), _MONTH.get(m.group(3).lower())), _slug(m.group(2).replace("%20", " "))
        else:
            url, ym, slug = urljoin(page, m.group(1)), _ym(int(m.group(4)), _MON3.get(m.group(3).lower())), _slug(m.group(2))
        if ym is None or (code == "hdfc" and not slug):
            continue
        f = MfFile(code, ym, slug, url, _KIND[code])
        seen.setdefault(f.key, f)
    return list(seen.values())


def _file_verdict(kind: str, body: bytes) -> BodyVerdict | None:
    if len(body) < _MIN_FILE:
        return _unreadable(f"only {len(body)} bytes")
    if body[:1] == b"<":
        return _unreadable("HTML page, not a workbook")
    if kind == "xls":
        if not body.startswith(_OLE):
            return _unreadable("not an OLE .xls workbook")
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        return _unreadable("not a zip (.xlsx) file")
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        return _unreadable("zip without xl/workbook.xml")
    return None


@register_adapter
class MfIndexCollector(_GovCollector):
    source = "mf_index"
    source_version = "mf-index-v1"

    def __init__(self, *a, codes: Sequence[str] | None = None, **kw) -> None:
        super().__init__(*a, **kw)
        self._codes = tuple(codes) if codes is not None else MF_CODES

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"{c}/{d.isoformat()}" for d in self._days(run_range) for c in self._codes]

    def url(self, key: str) -> str:
        return LISTING_URL[key.split("/", 1)[0]]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        n = len(extract_files(key.split("/", 1)[0], resp.body))
        if n == 0:
            return _unreadable("no portfolio links on the listing page")
        return BodyVerdict(Outcome.FETCHED, "", n)


class _FileCollector(_GovCollector):
    def __init__(self, files: Sequence[MfFile], **kw) -> None:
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
        return _file_verdict(f.kind, resp.body) or BodyVerdict(Outcome.FETCHED)


@register_adapter
class AmfiMonthlyNoteCollector(_FileCollector):
    source = "amfi_monthly_note"
    source_version = "amfi-monthly-note-v1"


@register_adapter
class MfPortfolioCollector(_FileCollector):
    source = "mf_portfolio"
    source_version = "mf-portfolio-v1"


ADAPTERS = (MfIndexCollector, AmfiMonthlyNoteCollector, MfPortfolioCollector)


def _file_source(f: MfFile) -> str:
    return "amfi_monthly_note" if f.code == "amfi_note" else "mf_portfolio"


def _prev_month(today: date) -> str:
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return f"{y:04d}-{m:02d}"


def _listed(cfg, manifest, day: date, ckw: dict, transport, codes: Sequence[str], dry: bool):
    """Index step: returns (RunResult | key list, files listed on the pages stored for ``day``)."""
    c = MfIndexCollector(transport=transport, manifest=manifest, cfg=cfg, codes=codes, **ckw)
    rr = RunRange(day, day)
    if dry:
        return list(c.keys(rr)), []
    res = c.run(rr)
    files: list[MfFile] = []
    for code in codes:
        e = manifest.get_by_key("mf_index", f"{code}/{day.isoformat()}")
        if e is not None:
            files += extract_files(code, manifest.read_bytes("mf_index", e.sha256))
    return res, files


def _split(files: Sequence[MfFile]) -> dict[str, list[MfFile]]:
    out: dict[str, list[MfFile]] = {"amfi_monthly_note": [], "mf_portfolio": []}
    for f in files:
        out[_file_source(f)].append(f)
    return out


_CLS = {"amfi_monthly_note": AmfiMonthlyNoteCollector, "mf_portfolio": MfPortfolioCollector}


def _codes_for(sources: Sequence[str] | None) -> tuple[Sequence[str], Sequence[str]]:
    chosen = tuple(sources) if sources else MF_SOURCES
    for s in chosen:
        if s not in MF_SOURCES:
            raise ValueError(f"{s!r} is not an MF source (MF sources: {', '.join(MF_SOURCES)})")
    codes = [c for c in MF_CODES if (c == "amfi_note" and "amfi_monthly_note" in chosen)
             or (c != "amfi_note" and "mf_portfolio" in chosen)]
    if "mf_index" in chosen and not codes:
        codes = list(MF_CODES)
    return chosen, codes


def run_mf_daily(cfg, *, now: datetime, transport, manifest, sources: Sequence[str] | None = None,
                 dry_run: bool = False, **ckw):
    """Listing pages for today, then the current and previous month's files not yet stored (spec M4)."""
    chosen, codes = _codes_for(sources)
    day = _today_of(now)
    idx, files = _listed(cfg, manifest, day, ckw, transport, codes, dry_run)
    if dry_run:
        return {"mf_index": idx}
    out: dict = {"mf_index": idx}
    keep = {_prev_month(day), f"{day.year:04d}-{day.month:02d}"}
    for src, fs in _split([f for f in files if f.month in keep]).items():
        todo = [f for f in fs if manifest.get_by_key(src, f.key) is None]
        if todo and src in chosen:
            out[src] = _CLS[src](files=todo, transport=transport, manifest=manifest, cfg=cfg, **ckw).run(RunRange(day, day))
    return out


def run_mf_history(cfg, *, now: datetime, transport, manifest, max_files: int | None = None, dry_run: bool = False,
                   sources: Sequence[str] | None = None, **ckw) -> HistoryResult:
    """Every listed file not stored yet, newest month first, at most ``max_files`` per call (spec M4)."""
    chosen, codes = _codes_for(sources)
    ledgers = {s: WindowLedger(cfg, s) for s in _CLS}
    done = {s: ledgers[s].read() for s in _CLS}                      # GovLedgerError before any request
    day = _today_of(now)
    idx, files = _listed(cfg, manifest, day, ckw, transport, codes, dry_run)
    if dry_run:
        return HistoryResult(0, len(idx), 0, 0, None)
    calls = idx.http_calls
    todo = [f for f in files if _file_source(f) in chosen and f.key not in done[_file_source(f)]
            and manifest.get_by_key(_file_source(f), f.key) is None]
    todo.sort(key=lambda f: (f.month, f.key), reverse=True)
    total = len(todo)
    if idx.status == "aborted":
        return HistoryResult(total, total, 0, calls, "listing run aborted")
    if max_files is not None:
        todo = todo[:max_files]
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "gov-mf-history"
    ran, stopped = 0, None
    for src, fs in _split(todo).items():
        if not fs or stopped:
            continue
        res = _CLS[src](files=fs, transport=transport, manifest=manifest, cfg=cfg, **ckw).run(RunRange(day, day))
        ran += len(fs)
        calls += res.http_calls
        for key, o in res.outcomes.items():
            if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY):
                ledgers[src].append(key, "fetched", run_id, clock())
        if res.status == "aborted":
            stopped = f"{src} run aborted"
    return HistoryResult(total, total, ran, calls, stopped)

"""Daily snapshot recorders for sources that only show "today" (task S1-T20, sibling of recorders.py).

History exists only from the day the recorder starts, so each run stores the raw response byte-exact (the base does the
HTTP, the storing and the access rules). Bodies that are not the data are refused (``check_body``), never stored.
  NSE (real Chrome, own profile, same limiter and market-hours rule as the option chain): FII/DII cash, ASM, GSM daily;
  trading holidays and F&O lot sizes once per ISO week.
  CCIL tenor-wise indicative yields, FBIL reference rates and overnight MIBOR 12M, IMD district rainfall: honest GET.
FBIL's terms mention a subscription: its bodies are kept raw for private research only (see reports/S1-T20/BUILD.md).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Iterable, Sequence

from investos.acquire.base import AccessMode, BodyVerdict, Outcome, Response, RunRange
from investos.acquire.recorders import (IST, NSE_API, _json, _MarketGuard, _now, _Recorder, _unreadable, ANCHOR_URL, _day, _ist)
from investos.acquire.registry import register_adapter
from investos.backfill.runner import market_hours

__all__ = ["NseSnapshotCollector", "CcilYieldsCollector", "FbilCollector", "ImdRainfallCollector", "SnapshotResult",
           "run_nse_snapshots", "run_public", "ADAPTERS", "ARCHIVE_ANCHOR", "NSE_ARCHIVE_HOST", "NSE_PATHS", "ARCHIVE_URL"]

NSE_ARCHIVE_HOST = "nsearchives.nseindia.com"
ARCHIVE_ANCHOR = f"https://{NSE_ARCHIVE_HOST}/content/RSS/Circulars.xml"      # same page the archive backfill anchors on
ARCHIVE_URL = f"https://{NSE_ARCHIVE_HOST}/content/fo/fo_mktlots.csv"
NSE_PATHS = {"fiidii": "/fiidiiTradeReact", "asm": "/reportASM", "gsm": "/reportGSM",
             "holiday-master": "/holiday-master?type=trading"}
DAILY = ("fiidii", "asm", "gsm")
WEEKLY = ("holiday-master", "fo-mktlots")
CCIL_URL = "https://www.ccilindia.com/tenorwise-indicative-yields"
FBIL_BASE = "https://www.fbil.org.in/wasdm"
FBIL_PATHS = {"refrates": "/refrates/fetch?authenticated=false", "ovnmibor-12m": "/ovnmibor/fetchgraphdata/12M"}
IMD_URL = "https://mausam.imd.gov.in/imd_latest/contents/rainfallinformation.php"
_CCIL_ROW = re.compile(rb"\d{2}-\d{2}-\d{4}\s*</td>")
_IMD_DAILY = re.compile(rb"Daily \(\d{2}-\d{2}-\d{4}\)")


def _week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _filled(obj) -> bool:
    """A non-empty list, or a dict holding at least one non-empty list or dict (the shapes of the NSE report APIs)."""
    if isinstance(obj, list):
        return bool(obj)
    if isinstance(obj, dict):
        return any(isinstance(v, (list, dict)) and v for v in obj.values())
    return False


@register_adapter
class NseSnapshotCollector(_MarketGuard, _Recorder):
    source = "nse_snapshot"
    source_version = "nse-snapshot-v1"
    access_mode = AccessMode.REAL_BROWSER

    def _keys(self, rr: RunRange) -> Iterable[str]:
        out = []
        for d in self._days(rr):
            out += [f"{n}/{d.isoformat()}" for n in DAILY] + [f"{n}/{_week(d)}" for n in WEEKLY]
        return list(dict.fromkeys(out))

    def url(self, key: str) -> str:
        name = key.split("/", 1)[0]
        return ARCHIVE_URL if name == "fo-mktlots" else NSE_API + NSE_PATHS[name]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        name = key.split("/", 1)[0]
        if name == "fo-mktlots":
            lines = resp.body.decode("utf-8", "replace").splitlines()
            if not lines or lines[0].lstrip().startswith("<") or "SYMBOL" not in lines[0].upper() or len(lines) < 50:
                return _unreadable("fo_mktlots is not a CSV with a SYMBOL column and 50 or more lines")
            return BodyVerdict(Outcome.FETCHED, "", len(lines) - 1)
        obj = _json(resp.body)
        if not _filled(obj):
            return _unreadable(f"{name} is empty or not JSON")
        if name == "fiidii" and not (isinstance(obj, list) and all(isinstance(r, dict) for r in obj)):
            return _unreadable("fiidii is not a list of rows")
        return BodyVerdict(Outcome.FETCHED, "", len(obj))


class _HonestRecorder(_Recorder):
    access_mode = AccessMode.HONEST


@register_adapter
class CcilYieldsCollector(_HonestRecorder):
    source = "ccil_tenor_yields"
    source_version = "ccil-tenor-yields-v1"

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"tenorwise/{d.isoformat()}" for d in self._days(rr)]

    def url(self, key: str) -> str:
        return CCIL_URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if b'id="dtTable"' not in resp.body:
            return _unreadable("no dtTable yield table")
        n = len(_CCIL_ROW.findall(resp.body))
        if n < 5:
            return _unreadable(f"only {n} dated rows")
        return BodyVerdict(Outcome.FETCHED, "", n)


@register_adapter
class FbilCollector(_HonestRecorder):
    source = "fbil_daily"
    source_version = "fbil-daily-v1"

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"{n}/{d.isoformat()}" for d in self._days(rr) for n in FBIL_PATHS]

    def url(self, key: str) -> str:
        return FBIL_BASE + FBIL_PATHS[key.split("/", 1)[0]]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        obj = _json(resp.body)
        if key.startswith("refrates/"):
            if not isinstance(obj, list) or not obj or not all(isinstance(r, dict) and "subProdName" in r and "rate" in r for r in obj):
                return _unreadable("no subProdName/rate rows")
            return BodyVerdict(Outcome.FETCHED, "", len(obj))
        rows = obj.get("benchMarkTrend") if isinstance(obj, dict) else None
        if not isinstance(rows, list) or len(rows) < 20 or not all(isinstance(r, dict) and "publishDate" in r and "rate" in r for r in rows):
            return _unreadable("benchMarkTrend has fewer than 20 publishDate/rate rows")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


@register_adapter
class ImdRainfallCollector(_HonestRecorder):
    """The page itself: the district rainfall (departure, actual, normal) sits inline in its HTML, no separate data URL."""
    source = "imd_rainfall"
    source_version = "imd-rainfall-v1"

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"rainfall/{d.isoformat()}" for d in self._days(rr)]

    def url(self, key: str) -> str:
        return IMD_URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if not _IMD_DAILY.search(resp.body):
            return _unreadable("no Daily (DD-MM-YYYY) heading")
        n = resp.body.count(b"Departure :")
        if n < 500:
            return _unreadable(f"only {n} district rows")
        return BodyVerdict(Outcome.FETCHED, "", n)


ADAPTERS = (NseSnapshotCollector, CcilYieldsCollector, FbilCollector, ImdRainfallCollector)


# --------------------------------------------------------------------------- runs
@dataclass(frozen=True)
class SnapshotResult:
    status: str                    # complete | partial | aborted | market_hours | weekend | dry_run
    stages: dict
    requests: int


def run_nse_snapshots(cfg, *, now: datetime, browser, manifest, set_anchor: Callable[[str], None] | None,
                      dry_run: bool = False, **ckw) -> SnapshotResult:
    ist = _ist(now)
    if ist.weekday() >= 5:
        return SnapshotResult("weekend", {}, 0)
    if market_hours(ist):
        return SnapshotResult("market_hours", {}, 0)
    day = ist.date()
    rr = RunRange(day, day)
    api = [f"{n}/{day.isoformat()}" for n in DAILY] + [f"holiday-master/{_week(day)}"]
    arch = [f"fo-mktlots/{_week(day)}"]
    if dry_run:
        return SnapshotResult("dry_run", {"api": api, "archive": arch}, 0)
    ckw.setdefault("clock", lambda: _now())
    live = ckw["clock"]
    from pathlib import Path
    stages: dict = {}
    total = 0
    for name, keys, anchor in (("api", api, ANCHOR_URL), ("archive", arch, ARCHIVE_ANCHOR)):
        if set_anchor is not None:
            set_anchor(anchor)
        c = NseSnapshotCollector(browser=browser, manifest=manifest, cfg=cfg, only_keys=keys,
                                 sidecar_dir=Path(cfg.zones["manifests"]) / "nse_snapshot.runs" / name, **ckw)
        res = c.run(rr)
        stages[name] = res
        total += res.http_calls
        if res.status == "aborted":
            return SnapshotResult("market_hours" if market_hours(live().astimezone(IST)) else "aborted", stages, total)
    bad = any(o in (Outcome.UNREADABLE, Outcome.MISSING_HOLIDAY) for r in stages.values() for o in r.outcomes.values())
    return SnapshotResult("partial" if bad else "complete", stages, total)


def run_public(cfg, *, now: datetime, transport, manifest, dry_run: bool = False, **ckw) -> dict:
    """CCIL, FBIL (weekdays) and IMD (every day), one honest GET each."""
    ckw.setdefault("clock", lambda: _now())
    rr = RunRange(_day(now), _day(now))
    classes = (CcilYieldsCollector, FbilCollector, ImdRainfallCollector)
    if _ist(now).weekday() >= 5:
        classes = (ImdRainfallCollector,)
    out = {}
    for cls in classes:
        c = cls(transport=transport, manifest=manifest, cfg=cfg, **ckw)
        out[c.source] = list(c.keys(rr)) if dry_run else c.run(rr)
    return out

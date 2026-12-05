"""Official delisted-company lists (spec collect_backfill, addendum S1-T16; probe: reports/S1-T16/PROBE_DELISTED.md).

BSE: the page "Delisted Companies" loads its whole list with ONE call, ``GetDelisted_ng`` (about 11 MB, 25,000 rows since
Oct 2013, equity, debt and fund units mixed), so the full history is one request and a refresh is the same request.
NSE: the "Orders of Delisting Committee" page is static HTML with the order PDF links; the page is stored as is (the PDFs are a
next step). Both go through the real Chrome route of the backfill (decision 0002a): the BSE group transport (shared BSE
limiter, block rules, own profile, night counter) and the NSE group transport. The bytes are stored untouched through the base.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping
from zoneinfo import ZoneInfo

from investos.acquire.base import AccessMode, BodyVerdict, Collector, Outcome, Response, RunRange
from investos.acquire.registry import register_adapter
from investos.backfill.runner import market_hours, window_open

__all__ = ["BseDelistedCollector", "NseDelistingOrdersCollector", "DelistedResult", "run_delisted", "main", "ADAPTERS",
           "BSE_URL", "NSE_URL", "BSE_ANCHOR", "BSE_MIN_ROWS", "NSE_MIN_LINKS", "FRESH_DAYS"]

IST = ZoneInfo("Asia/Kolkata")
BSE_ANCHOR = "https://www.bseindia.com/corporates/delist_comp"
BSE_URL = ("https://api.bseindia.com/BseIndiaAPI/api/GetDelisted_ng/w?Scripname=&scrip_cd=&year=&reason_no=&STRING="
           "&segment=&Securitype=&Fromdt=&to=")
NSE_URL = "https://www.nseindia.in/static/list/orders-of-delisting"
NSE_ORIGIN = "https://www.nseindia.in"
BSE_MIN_ROWS = 10000        # the list had 25,282 rows on 5 Dec 2026 and only grows; far fewer means a stub or a changed shape
NSE_MIN_LINKS = 50          # 137 order PDFs on 5 Dec 2026
FRESH_DAYS = 6              # --refresh skips a source whose newest snapshot is at most this old (weekly job)
SOURCES = {"bse": "bse_delisted", "nse": "nse_delisting_orders"}
_PDF = re.compile(rb'href="[^"]*\.pdf"', re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _unreadable(why: str) -> BodyVerdict:
    return BodyVerdict(Outcome.UNREADABLE, why)


class _Snapshot(Collector):
    date_keyed = False
    date_check_waiver = None
    archive = False
    page_limit = None
    access_mode = AccessMode.REAL_BROWSER
    _URL = ""

    def keys(self, run_range: RunRange) -> Iterable[str]:
        d = self._clock().astimezone(IST).date()
        return [f"snapshot/{d.isoformat()}"]

    def url(self, key: str) -> str:
        return self._URL

    @staticmethod
    def _http(resp: Response) -> BodyVerdict | None:
        return None if 200 <= resp.status <= 299 else _unreadable(f"http {resp.status}")


@register_adapter
class BseDelistedCollector(_Snapshot):
    source = "bse_delisted"
    source_version = "bse-delisted-v1"
    _URL = BSE_URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        try:
            obj = json.loads(resp.body)
        except (ValueError, UnicodeDecodeError):
            return _unreadable("not JSON")
        rows = obj.get("Table") if isinstance(obj, dict) else None
        if not isinstance(rows, list):
            return _unreadable("no Table list")
        if len(rows) < BSE_MIN_ROWS:
            return _unreadable(f"only {len(rows)} rows (floor {BSE_MIN_ROWS})")
        if not all(isinstance(r, dict) and r.get("Scrip_cd") and r.get("DT") for r in rows):
            return _unreadable("rows without Scrip_cd or DT")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


@register_adapter
class NseDelistingOrdersCollector(_Snapshot):
    source = "nse_delisting_orders"
    source_version = "nse-delisting-orders-v1"
    _URL = NSE_URL

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if b"Orders of Delisting Committee" not in resp.body[:20000]:
            return _unreadable("not the delisting orders page")
        n = len(_PDF.findall(resp.body))
        if n < NSE_MIN_LINKS:
            return _unreadable(f"only {n} pdf links (floor {NSE_MIN_LINKS})")
        return BodyVerdict(Outcome.FETCHED, "", n)


ADAPTERS = (BseDelistedCollector, NseDelistingOrdersCollector)
_CLASS = {"bse": BseDelistedCollector, "nse": NseDelistingOrdersCollector}


@dataclass
class DelistedResult:
    status: str                                   # ok, dry_run, window_closed, market_hours
    per_source: dict = field(default_factory=dict)   # source -> RunResult | "fresh" | list of keys (dry run)


def _fresh(manifest, source: str, today: date) -> bool:
    newest = None
    for ent in manifest.entries(source):
        m = re.fullmatch(r"snapshot/(\d{4}-\d{2}-\d{2})", ent.logical_key)
        if m:
            d = date.fromisoformat(m.group(1))
            newest = d if newest is None or d > newest else newest
    return newest is not None and (today - newest) <= timedelta(days=FRESH_DAYS)


def run_delisted(cfg, *, now: datetime, bse_browser, nse_browser, manifest, mode: str = "refresh", only: str | None = None,
                 dry_run: bool = False, outside_window: bool = False, **ckw) -> DelistedResult:
    """One snapshot per source. ``mode`` full always fetches (once per IST day, the base is idempotent); refresh skips a
    source whose newest snapshot is at most FRESH_DAYS old. Market hours (Mon-Fri 08:30-16:30 IST) never run; outside
    the backfill window only with ``outside_window``."""
    from investos.core.config import with_group
    now_ist = now.astimezone(IST)
    names = [only] if only else ["bse", "nse"]
    if not dry_run:
        if market_hours(now_ist):
            return DelistedResult("market_hours")
        if not outside_window and not window_open(with_group(cfg, "bse"), now_ist):
            return DelistedResult("window_closed")
    out: dict = {}
    rr = RunRange(now_ist.date(), now_ist.date())
    ckw.setdefault("clock", lambda: now)
    for name in names:
        cls = _CLASS[name]
        if dry_run:
            out[cls.source] = [f"{cls.source}: {cls._URL}"]
            continue
        if mode == "refresh" and _fresh(manifest, cls.source, now_ist.date()):
            out[cls.source] = "fresh"
            continue
        c = cls(browser=bse_browser if name == "bse" else nse_browser, manifest=manifest, cfg=cfg, **ckw)
        out[cls.source] = c.run(rr)
    return DelistedResult("dry_run" if dry_run else "ok", out)


# --------------------------------------------------------------------------- CLI
USAGE = ("usage: investos collect delisted [--full|--refresh] [--only bse|nse] [--dry-run] [--outside-window] [--headless]")


def _execute(cfg, mode, only, dry, outside, headless, notifier=None) -> int:
    from contextlib import ExitStack
    from investos.acquire.manifest import ManifestStore
    from investos.backfill.runner import make_transport, night_budget, night_of
    from investos.core.config import with_group
    from investos.core.notify import NullNotifier
    now = _now()
    notifier = notifier if notifier is not None else NullNotifier()
    manifest = ManifestStore.from_config(cfg)
    if dry:
        res = run_delisted(cfg, now=now, bse_browser=None, nse_browser=None, manifest=manifest, mode=mode, only=only,
                           dry_run=True, notifier=notifier)
        for s, keys in res.per_source.items():
            print("; ".join(keys))
        return 0
    bse_cfg = with_group(cfg, "bse")
    with ExitStack() as stack:
        bse = nse = None
        if only in (None, "bse"):
            bse = stack.enter_context(make_transport(bse_cfg, headless=headless, notifier=notifier))
            night = night_of(bse_cfg, now.astimezone(IST))
            bse.gate.begin(night, night_budget(bse_cfg, night))        # counts toward the BSE group's night budget
            bse.set_anchor(BSE_ANCHOR)
        if only in (None, "nse"):
            nse = stack.enter_context(make_transport(cfg, api_origin=NSE_ORIGIN, headless=headless, notifier=notifier))
            nse.set_anchor(NSE_URL)
        res = run_delisted(cfg, now=now, bse_browser=bse, nse_browser=nse, manifest=manifest, mode=mode, only=only,
                           outside_window=outside, notifier=notifier)
    if res.status in ("window_closed", "market_hours"):
        print(f"delisted: {res.status}; nothing requested")
        return 0
    for s, r in res.per_source.items():
        print(f"{s}: {r}" if isinstance(r, str) else f"{s}: {r.status} ({r.http_calls} requests)")
    return 0


def main(args: list[str], *, notifier=None) -> int:
    """Exit 0 ran or nothing due, 1 start refused (contact, config, access state, missing access block), 2 usage."""
    flags, only, i = set(), None, 0
    while i < len(args):
        a = args[i]
        if a == "--only" and i + 1 < len(args) and args[i + 1] in SOURCES and only is None:
            only, i = args[i + 1], i + 2
        elif a in ("--full", "--refresh", "--dry-run", "--outside-window", "--headless") and a not in flags:
            flags.add(a)
            i += 1
        else:
            print(USAGE)
            return 2
    if {"--full", "--refresh"} <= flags:
        print(USAGE)
        return 2
    from types import SimpleNamespace
    from investos.core.config import ConfigError, load_config
    try:
        if "INVESTOS_ROOT" in os.environ or "INVESTOS_CONFIG" in os.environ:
            cfg = load_config()
        else:
            cwd = Path.cwd()
            cfg = load_config(repo_root=next((d for d in [cwd, *cwd.parents] if (d / "pyproject.toml").is_file()), None))
    except ConfigError as e:
        print(f"investos collect delisted: {e}", file=sys.stderr)
        return 1
    from investos.acquire.access import AccessState, AccessStateError
    from investos.acquire.base import _check_contact
    try:
        _check_contact(cfg.collect.contact, SimpleNamespace(real_network=True))
    except ValueError as e:
        print(f"investos collect delisted: {e}", file=sys.stderr)
        return 1
    now = _now()
    chosen = [SOURCES[only]] if only else list(SOURCES.values())
    try:
        for s in chosen:
            AccessState(cfg, s, clock=lambda: now).events()
    except AccessStateError as e:
        print(f"investos collect delisted: access state unreadable: {e}", file=sys.stderr)
        return 1
    if "--dry-run" not in flags:
        need = [s for s in chosen if getattr(cfg.collect.access.get(s), "daily_cap", None) is None]
        if need:
            print("investos collect delisted: config needs [collect.access.%s] with mode = \"real_browser\" and daily_cap "
                  "(see config/investos.example.toml)" % "] and [collect.access.".join(need), file=sys.stderr)
            return 1
    mode = "full" if "--full" in flags else "refresh"
    return _execute(cfg, mode, only, "--dry-run" in flags, "--outside-window" in flags, "--headless" in flags, notifier)

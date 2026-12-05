"""Day-one recorders (spec: specs/collect_recorders.md, task S1-T14).

Data with no public history: the NSE option chain end-of-day snapshot (real Chrome, decision 0002a), the GIFT Nifty
quotes of NSE IX and a FRED set of global closes (both honest GET). The base does the HTTP, the byte-exact storing and the
access rules; each class here names its keys and URLs and refuses bodies that are not the data (``check_body``).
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
from urllib.parse import quote
from zoneinfo import ZoneInfo

from investos.acquire.base import AccessMode, BodyVerdict, Collector, Outcome, Response, RunRange, RunResult, _Rec, _Stop
from investos.acquire.registry import register_adapter
from investos.backfill.runner import market_hours

__all__ = ["OptionChainMetaCollector", "OptionChainCollector", "GiftNiftyCollector", "GlobalClosesCollector",
           "OptionChainResult", "run_option_chain", "run_gift", "run_global", "main", "ADAPTERS", "FRED_SERIES",
           "INDEX_SYMBOLS", "INDEX_EXPIRIES", "STOCK_EXPIRIES", "ANCHOR_URL", "PROFILE_NAME"]

IST = ZoneInfo("Asia/Kolkata")
NSE_HOST = "www.nseindia.in"
NSE_API = f"https://{NSE_HOST}/api"
ANCHOR_URL = f"https://{NSE_HOST}/option-chain"
PROFILE_NAME = "chrome-profile-recorders"           # own Chrome profile: the backfill job holds the other one in the evening
IX_API = "https://www.nseix.com/api"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
INDEX_SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
INDEX_EXPIRIES = 3
STOCK_EXPIRIES = 1
FRED_SERIES = ("SP500", "NASDAQCOM", "NIKKEI225", "VIXCLS", "DGS10", "DTWEXBGS", "DCOILBRENTEU", "DEXINUS", "DEXUSEU")
GIFT_PATHS = {"market-rate-derivatives": "/market-rate?type=derivatives", "nifty-market-rate": "/nifty-market-rate",
              "daily-settlement-prices": "/daily-settlement-prices", "index-combined-oi": "/index-combined-oi"}
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_DMY = re.compile(r"^(\d{2})-([A-Z][a-z]{2})-(\d{4})$")
_TS = re.compile(r"^(\d{2})-([A-Z][a-z]{2})-(\d{4}) \d{2}:\d{2}:\d{2}$")


def _now() -> datetime:
    """The live clock of this module (tests replace it)."""
    return datetime.now(timezone.utc)


def _dmy(d: date) -> str:
    return f"{d.day:02d}-{_MON[d.month - 1]}-{d.year}"


def _parse_dmy(text: str, rx: re.Pattern = _DMY) -> date | None:
    m = rx.match(text) if isinstance(text, str) else None
    if not m or m.group(2) not in _MON:
        return None
    try:
        return date(int(m.group(3)), _MON.index(m.group(2)) + 1, int(m.group(1)))
    except ValueError:
        return None


def _json(body: bytes):
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None


def _unreadable(why: str) -> BodyVerdict:
    return BodyVerdict(Outcome.UNREADABLE, "check: " + why)


class _Recorder(Collector):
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

    @staticmethod
    def _days(rr: RunRange) -> Iterable[date]:
        d = rr.start
        while d <= rr.end:
            yield d
            d += timedelta(days=1)

    @staticmethod
    def _http(resp: Response) -> BodyVerdict | None:
        return None if 200 <= resp.status <= 299 else BodyVerdict(Outcome.UNREADABLE, f"http {resp.status}")


class _MarketGuard:
    """NSE collectors: the market-hours rule is checked on the live clock before EACH request (and once more after the
    host limiter has waited), so a run that reaches 08:30 stops with nothing more requested."""

    def _gate(self, key, host, interval, attempts, cause):
        self._check_hours(attempts, cause)
        super()._gate(key, host, interval, attempts, cause)
        self._check_hours(attempts, cause)

    def _check_hours(self, attempts, cause) -> None:
        if market_hours(self._clock().astimezone(IST)):
            reason = "market hours: no NSE requests Monday to Friday 08:30 to 16:30 IST"
            raise _Stop(_Rec(None, reason, None, True) if attempts == 1 else _Rec(Outcome.UNREADABLE, f"{cause}; {reason}"),
                        reason)


@register_adapter
class OptionChainMetaCollector(_MarketGuard, _Recorder):
    """The F&O stock list and the expiry list of each underlying (needed to ask for the chains)."""
    source = "nse_oc_meta"
    source_version = "nse-oc-meta-v1"
    access_mode = AccessMode.REAL_BROWSER

    def __init__(self, *a, items: Sequence[str] = (), **kw) -> None:
        super().__init__(*a, **kw)
        self._items = tuple(items)

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"{i}/{d.isoformat()}" for d in self._days(rr) for i in self._items]

    def url(self, key: str) -> str:
        item = key.rsplit("/", 1)[0]
        if item == "master-quote":
            return f"{NSE_API}/master-quote"
        return f"{NSE_API}/option-chain-contract-info?symbol={quote(item.rsplit('/', 1)[0], safe='')}"

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        obj = _json(resp.body)
        if key.startswith("master-quote/"):
            if not isinstance(obj, list) or len(obj) <= 100 or not all(isinstance(s, str) for s in obj):
                return _unreadable("master-quote is not a list of more than 100 symbols")
            return BodyVerdict(Outcome.FETCHED, "", len(obj))
        exp = obj.get("expiryDates") if isinstance(obj, dict) else None
        if not isinstance(exp, list) or not exp or not all(_parse_dmy(x) for x in exp):
            return _unreadable("contract-info has no expiryDates")
        return BodyVerdict(Outcome.FETCHED, "", len(exp))


@register_adapter
class OptionChainCollector(_MarketGuard, _Recorder):
    """One option chain (one underlying, one expiry); stored whole."""
    source = "nse_optionchain"
    source_version = "nse-optionchain-v1"
    access_mode = AccessMode.REAL_BROWSER

    def __init__(self, *a, targets: Sequence[tuple[str, str, str]] = (), **kw) -> None:
        super().__init__(*a, **kw)
        self._targets = {f"{s}/{x}": (s, t, x) for s, t, x in targets}

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"{p}/{d.isoformat()}" for d in self._days(rr) for p in self._targets]

    def _target(self, key: str) -> tuple[str, str, str]:
        return self._targets[key.rsplit("/", 1)[0]]

    def url(self, key: str) -> str:
        sym, typ, exp = self._target(key)
        return (f"{NSE_API}/option-chain-v3?type={typ}&symbol={quote(sym, safe='')}"
                f"&expiry={_dmy(date.fromisoformat(exp))}")

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        sym, _typ, exp = self._target(key)
        obj = _json(resp.body)
        rec = obj.get("records") if isinstance(obj, dict) else None
        if not isinstance(rec, dict):
            return _unreadable("no records object")
        data = rec.get("data")
        if not isinstance(data, list) or not data:
            return _unreadable("records.data is empty")
        uv = rec.get("underlyingValue")
        if isinstance(uv, bool) or not isinstance(uv, (int, float)):
            return _unreadable("underlyingValue is not a number")
        ts = _parse_dmy(rec.get("timestamp"), _TS)
        if ts is None:
            return _unreadable("records.timestamp missing or malformed")
        want = _dmy(date.fromisoformat(exp))
        for row in data:
            if not isinstance(row, dict) or row.get("expiryDates") != want:
                return _unreadable(f"row expiry is not {want}")
            for leg in ("CE", "PE"):
                u = row.get(leg, {}).get("underlying") if isinstance(row.get(leg), dict) else None
                if u is not None and u != sym:
                    return _unreadable(f"underlying {u} is not {sym}")
        today = self._today()
        if ts > today:
            return _unreadable(f"timestamp {ts} is after the run day {today}")
        if ts < today:
            return BodyVerdict(Outcome.MISSING_HOLIDAY, f"stale session {ts}, none on {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(data))


@register_adapter
class GiftNiftyCollector(_Recorder):
    source = "nseix_gift"
    source_version = "nseix-gift-v1"
    access_mode = AccessMode.HONEST

    def _keys(self, rr: RunRange) -> Iterable[str]:
        slot = self._clock().astimezone(IST).strftime("%H%M")
        return [f"{n}/{d.isoformat()}/{slot}" for d in self._days(rr) for n in GIFT_PATHS]

    def url(self, key: str) -> str:
        return IX_API + GIFT_PATHS[key.split("/", 1)[0]]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        obj = _json(resp.body)
        if not obj:
            return _unreadable("empty or not JSON")
        if key.startswith("market-rate-derivatives/"):
            rows = obj.get("data") if isinstance(obj, dict) else None
            if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and "SYMBOL" in r and "LASTPRICE" in r
                                                                 for r in rows):
                return _unreadable("no SYMBOL/LASTPRICE rows")
            return BodyVerdict(Outcome.FETCHED, "", len(rows))
        return BodyVerdict(Outcome.FETCHED)


@register_adapter
class GlobalClosesCollector(_Recorder):
    source = "fred_global"
    source_version = "fred-global-v1"
    access_mode = AccessMode.HONEST

    def _keys(self, rr: RunRange) -> Iterable[str]:
        return [f"{s}/{d.isoformat()}" for d in self._days(rr) for s in FRED_SERIES]

    def url(self, key: str) -> str:
        return FRED_URL + key.split("/", 1)[0]

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        sid = key.split("/", 1)[0]
        lines = resp.body.decode("utf-8", "replace").strip().splitlines()
        if not lines or lines[0].strip() != f"observation_date,{sid}":
            return _unreadable(f"header is not observation_date,{sid}")
        if len(lines) - 1 < 100:
            return _unreadable(f"only {len(lines) - 1} rows")
        try:
            last = date.fromisoformat(lines[-1].split(",", 1)[0])
        except ValueError:
            return _unreadable("last row has no ISO date")
        today = self._today()
        if not today - timedelta(days=21) <= last <= today:
            return _unreadable(f"newest observation {last} outside 21 days before {today}")
        return BodyVerdict(Outcome.FETCHED, "", len(lines) - 1)


@register_adapter
class NseIpoPastIssuesCollector(_MarketGuard, _Recorder):
    """S1-T23: NSE IPO past issues, one JSON snapshot per ISO week (the key names the week, so the daily job asks once a week)."""
    source = "nse_ipo_past"
    source_version = "nse-ipo-past-v1"
    access_mode = AccessMode.REAL_BROWSER

    def _keys(self, rr: RunRange) -> Iterable[str]:
        out = []
        for d in self._days(rr):
            y, w, _ = d.isocalendar()
            out.append(f"past-issues/{y}-W{w:02d}")
        return list(dict.fromkeys(out))

    def url(self, key: str) -> str:
        return f"{NSE_API}/public-past-issues"

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        obj = _json(resp.body)
        rows = obj if isinstance(obj, list) else next((v for v in obj.values() if isinstance(v, list)), None) \
            if isinstance(obj, dict) else None
        if not rows or not all(isinstance(r, dict) for r in rows):
            return _unreadable("past issues is not a non-empty list of objects")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


ADAPTERS = (OptionChainMetaCollector, OptionChainCollector, GiftNiftyCollector, GlobalClosesCollector,
            NseIpoPastIssuesCollector)


# --------------------------------------------------------------------------- runs
def _ist(now: datetime) -> datetime:
    return now.astimezone(IST)


def _day(now: datetime) -> date:
    return _ist(now).date()


@dataclass(frozen=True)
class OptionChainResult:
    status: str                    # complete | partial | aborted | no_session | market_hours | weekend | dry_run
    stages: dict
    requests: int


def _read_meta(manifest, key: str) -> bytes | None:
    entry = manifest.get_by_key("nse_oc_meta", key)
    return None if entry is None else manifest.read_bytes("nse_oc_meta", entry.sha256)


def _expiries(manifest, sym: str, day: date, n: int) -> list[str]:
    body = _read_meta(manifest, f"{sym}/contract-info/{day.isoformat()}")
    obj = _json(body) if body else None
    if not isinstance(obj, dict):
        return []
    ds = sorted({d for d in (_parse_dmy(x) for x in obj.get("expiryDates", [])) if d and d >= day})
    return [d.isoformat() for d in ds[:n]]


def run_option_chain(cfg, *, now: datetime, browser, manifest, dry_run: bool = False, **ckw) -> OptionChainResult:
    ist = _ist(now)
    if ist.weekday() >= 5:
        return OptionChainResult("weekend", {}, 0)
    if market_hours(ist):
        return OptionChainResult("market_hours", {}, 0)
    day = ist.date()
    rr = RunRange(day, day)
    first = ["master-quote"] + [f"{s}/contract-info" for s in INDEX_SYMBOLS]
    if dry_run:                                                  # the plan needs no browser and no collector
        return OptionChainResult("dry_run", {"meta": [f"{i}/{day.isoformat()}" for i in first]}, 0)
    ckw.setdefault("clock", lambda: _now())                      # live clock: block times, cap date, staleness
    live = ckw["clock"]

    def sidecar(source: str, stage: str) -> Path:
        return Path(cfg.zones["manifests"]) / f"{source}.runs" / stage

    def meta(items, stage):
        return OptionChainMetaCollector(browser=browser, manifest=manifest, cfg=cfg, items=items,
                                        sidecar_dir=sidecar("nse_oc_meta", stage), **ckw)

    def chains(targets, stage):
        return OptionChainCollector(browser=browser, manifest=manifest, cfg=cfg, targets=targets,
                                    sidecar_dir=sidecar("nse_optionchain", stage), **ckw)

    stages: dict = {}
    total = 0

    def go(name, collector) -> RunResult:
        nonlocal total
        res = collector.run(rr)
        stages[name] = res
        total += res.http_calls
        return res

    def ended(res) -> OptionChainResult | None:
        if res.status != "aborted":
            return None
        return OptionChainResult("market_hours" if market_hours(live().astimezone(IST)) else "aborted", stages, total)

    if (r := ended(go("index_meta", meta(first, "index")))):
        return r
    targets = [(s, "Indices", x) for s in INDEX_SYMBOLS for x in _expiries(manifest, s, day, INDEX_EXPIRIES)]
    if targets:
        res = go("index_chains", chains(targets, "index"))
        if (r := ended(res)):
            return r
        outs = [o for k, o in res.outcomes.items() if o is not Outcome.SKIPPED]
        if outs and all(o is Outcome.MISSING_HOLIDAY for o in outs):
            return OptionChainResult("no_session", stages, total)
    master = _read_meta(manifest, f"master-quote/{day.isoformat()}")
    syms = _json(master) if master else None
    if not isinstance(syms, list):
        return OptionChainResult("partial", stages, total)
    stocks = [s for s in dict.fromkeys(syms) if isinstance(s, str) and s not in INDEX_SYMBOLS]
    if (r := ended(go("stock_meta", meta([f"{s}/contract-info" for s in stocks], "stocks")))):
        return r
    targets = [(s, "Equity", x) for s in stocks for x in _expiries(manifest, s, day, STOCK_EXPIRIES)]
    if targets and (r := ended(go("stock_chains", chains(targets, "stocks")))):
        return r
    return OptionChainResult("complete" if targets else "partial", stages, total)


@dataclass(frozen=True)
class IpoPastResult:
    status: str                    # complete | aborted | market_hours | dry_run
    requests: int


def run_ipo_past(cfg, *, now: datetime, browser, manifest, dry_run: bool = False, **ckw) -> IpoPastResult:
    """S1-T23: the weekly IPO past-issues snapshot (a second run in the same ISO week asks nothing)."""
    ist = _ist(now)
    if market_hours(ist):
        return IpoPastResult("market_hours", 0)
    rr = RunRange(ist.date(), ist.date())
    if dry_run:
        return IpoPastResult("dry_run", 0)
    ckw.setdefault("clock", lambda: _now())
    res = NseIpoPastIssuesCollector(browser=browser, manifest=manifest, cfg=cfg, **ckw).run(rr)
    return IpoPastResult("aborted" if res.status == "aborted" else "complete", res.http_calls)


def run_gift(cfg, *, now: datetime, transport, manifest, dry_run: bool = False, **ckw) -> dict:
    if _ist(now).weekday() >= 5:
        return {}
    ckw.setdefault("clock", lambda: _now())
    c = GiftNiftyCollector(transport=transport, manifest=manifest, cfg=cfg, **ckw)
    rr = RunRange(_day(now), _day(now))
    return {c.source: list(c.keys(rr)) if dry_run else c.run(rr)}


def run_global(cfg, *, now: datetime, transport, manifest, dry_run: bool = False, **ckw) -> dict:
    ckw.setdefault("clock", lambda: _now())
    c = GlobalClosesCollector(transport=transport, manifest=manifest, cfg=cfg, **ckw)
    rr = RunRange(_day(now), _day(now))
    return {c.source: list(c.keys(rr)) if dry_run else c.run(rr)}


# --------------------------------------------------------------------------- CLI
ONLY = ("option_chain", "gift_nifty", "global", "ipo_past")      # ipo_past joins the default run only with its access block (S1-T23)
ONLY_EXTRA = ("nse_snapshots", "india_public")                  # S1-T20 (snapshots.py): own launchd jobs, chosen with --only
USAGE = "usage: investos collect recorders [--only option_chain|gift_nifty|global|ipo_past|nse_snapshots|india_public] [--dry-run] [--headless]"
_SOURCES_OF = {"option_chain": ("nse_oc_meta", "nse_optionchain"), "gift_nifty": ("nseix_gift",),
               "global": ("fred_global",), "ipo_past": ("nse_ipo_past",), "nse_snapshots": ("nse_snapshot",),
               "india_public": ("ccil_tenor_yields", "fbil_daily", "imd_rainfall")}


def _execute(cfg, only: str | None, dry: bool, headless: bool, notifier=None) -> int:
    from investos.acquire.manifest import ManifestStore
    from investos.acquire.transport import UrllibTransport
    from investos.core.notify import NullNotifier
    now = _now()
    notifier = notifier if notifier is not None else NullNotifier()
    manifest = ManifestStore.from_config(cfg)
    chosen = [only] if only else ["global", "gift_nifty", "option_chain"]
    if not only and getattr(cfg.collect.access.get("nse_ipo_past"), "daily_cap", None) is not None:
        chosen.append("ipo_past")              # S1-T23: joins the default run only once its access block is in the config
    http = UrllibTransport(max_body_bytes=cfg.collect.max_body_bytes)
    for name in chosen:
        if name == "global":
            out = run_global(cfg, now=now, transport=http, manifest=manifest, dry_run=dry, notifier=notifier)
        elif name == "india_public":
            from investos.acquire.snapshots import run_public
            out = run_public(cfg, now=now, transport=http, manifest=manifest, dry_run=dry, notifier=notifier)
        elif name == "nse_snapshots":
            from investos.acquire import snapshots
            from investos.acquire.browser import RealBrowserTransport
            if dry:
                res = snapshots.run_nse_snapshots(cfg, now=now, browser=None, manifest=manifest, set_anchor=None, dry_run=True,
                                                  notifier=notifier)
                print(f"nse_snapshots: {res.status} {res.stages}")
                continue
            with RealBrowserTransport(cfg, allowed_hosts=frozenset({NSE_HOST, snapshots.NSE_ARCHIVE_HOST}), headless=headless,
                                      profile_name=PROFILE_NAME) as browser:
                res = snapshots.run_nse_snapshots(cfg, now=now, browser=browser, manifest=manifest,
                                                  set_anchor=browser.set_anchor, notifier=notifier)
            print(f"nse_snapshots: {res.status} ({res.requests} requests)")
            continue
        elif name == "gift_nifty":
            out = run_gift(cfg, now=now, transport=http, manifest=manifest, dry_run=dry, notifier=notifier)
        elif name == "ipo_past":
            from investos.acquire.browser import RealBrowserTransport
            if dry:
                print(f"ipo_past: {run_ipo_past(cfg, now=now, browser=None, manifest=manifest, dry_run=True).status}")
                continue
            with RealBrowserTransport(cfg, allowed_hosts=frozenset({NSE_HOST}), headless=headless,
                                      profile_name=PROFILE_NAME) as browser:
                browser.set_anchor(ANCHOR_URL)
                res = run_ipo_past(cfg, now=now, browser=browser, manifest=manifest, notifier=notifier)
            print(f"ipo_past: {res.status} ({res.requests} requests)")
            continue
        else:
            from investos.acquire.browser import RealBrowserTransport
            if dry:
                res = run_option_chain(cfg, now=now, browser=None, manifest=manifest, dry_run=True, notifier=notifier)
                print(f"option_chain: {res.status} {res.stages}")
                continue
            with RealBrowserTransport(cfg, allowed_hosts=frozenset({NSE_HOST}), headless=headless,
                                      profile_name=PROFILE_NAME) as browser:
                browser.set_anchor(ANCHOR_URL)
                res = run_option_chain(cfg, now=now, browser=browser, manifest=manifest, notifier=notifier)
            print(f"option_chain: {res.status} ({res.requests} requests)")
            continue
        for s, r in out.items():
            print(f"{s}: {', '.join(r)}" if dry else f"{s}: {r.status} ({r.http_calls} requests)")
    return 0


def main(args: list[str], *, notifier=None) -> int:
    """Exit 0 ran, 1 start refused (contact, config, access state), 2 usage."""
    only, flags, i = None, set(), 0
    while i < len(args):
        a = args[i]
        if a == "--only" and i + 1 < len(args) and args[i + 1] in ONLY + ONLY_EXTRA and only is None:
            only, i = args[i + 1], i + 2
        elif a in ("--dry-run", "--headless") and a not in flags:
            flags.add(a)
            i += 1
        else:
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
        print(f"investos collect recorders: {e}", file=sys.stderr)
        return 1
    from investos.acquire.access import AccessState, AccessStateError
    from investos.acquire.base import _check_contact
    try:
        _check_contact(cfg.collect.contact, SimpleNamespace(real_network=True))
    except ValueError as e:
        print(f"investos collect recorders: {e}", file=sys.stderr)
        return 1
    now = _now()
    try:
        for name in ([only] if only else ONLY):
            for s in _SOURCES_OF[name]:
                AccessState(cfg, s, clock=lambda: now).events()
    except AccessStateError as e:
        print(f"investos collect recorders: access state unreadable: {e}", file=sys.stderr)
        return 1
    if "--dry-run" not in flags:
        chosen_now = [only] if only else ONLY[:3]
        need = [x for k in ("option_chain", "nse_snapshots", "ipo_past") if k in chosen_now for x in _SOURCES_OF[k]
                if getattr(cfg.collect.access.get(x), "daily_cap", None) is None]
        if need:
            print("investos collect recorders: config needs [collect.access.%s] with mode = \"real_browser\" and daily_cap "
                  "(see config/investos.example.toml)" % "] and [collect.access.".join(need), file=sys.stderr)
            return 1
    return _execute(cfg, only, "--dry-run" in flags, "--headless" in flags, notifier)

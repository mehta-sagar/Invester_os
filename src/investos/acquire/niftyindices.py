"""niftyindices.com adapters (spec: specs/collect_niftyindices.md, task S1-T15). Honest access, no cookies.

Index price (OHLC), total-return and PE/PB/dividend-yield history (POST APIs, reached through a logical GET URL that
``NiftyTransport`` turns into the POST, spec N1) and current constituent files. The collector base does the HTTP,
the byte-exact storing and the access rules; here each class names its keys and URLs and refuses bodies that are not
the data (``check_body``: json and regular expressions only).
"""
from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Mapping, Sequence
from urllib.parse import parse_qs, quote, urlsplit

from investos.acquire.base import (AccessMode, BodyVerdict, Collector, Outcome, Response, RunRange, TransportError)
from investos.acquire.gov import (IST, GovLedgerError, HistoryResult, WindowLedger, _BLOCK_REASON, _gap_reasons)
from investos.acquire.registry import register_adapter
from investos.acquire.transport import UrllibTransport

__all__ = ["NiftyHistoryCollector", "NiftyConstituentsCollector", "NiftyTransport", "IndexDef", "INDICES", "HistReq",
           "index_by_slug", "estimate_history_requests", "run_daily", "run_history", "run_smoke", "main",
           "MarketHoursError", "GovLedgerError", "ADAPTERS", "HIST_START", "DAILY_LOOKBACK_DAYS", "HIST_SLICE"]

BASE = "https://www.niftyindices.com"
HIST_START = date(1990, 1, 1)
DAILY_LOOKBACK_DAYS = 44
HIST_SLICE = 10
KINDS = ("price", "tri", "pepb")
ENDPOINT = {"price": "getHistoricaldatatabletoString", "tri": "getTotalReturnIndexString",
            "pepb": "getpepbHistoricaldataDBtoString"}
_DATE_FIELD = {"price": "HistoricalDate", "tri": "Date", "pepb": "DATE"}
_VALUE_FIELD = {"price": "CLOSE", "tri": "TotalReturnsIndex", "pepb": "pe"}
_MON3 = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_ROW_DATE = re.compile(r"^(\d{2}) ([A-Z][a-z]{2}) (\d{4})$")
CSV_HEADER = "Company Name,Industry,Symbol,Series,ISIN Code"
_SMOKE_LOOKBACK = 10


class MarketHoursError(Exception):
    """NSE group site: no request Monday to Friday 08:30 to 16:30 IST."""


# --------------------------------------------------------------------------- the index table (spec N3)
@dataclass(frozen=True)
class IndexDef:
    slug: str
    name: str                       # trading name from IndexMapping.json
    group: str                      # broad | sectoral | factor
    csv: str | None                 # constituent file stem; None = no known file
    csv_verified: bool = False      # only ind_nifty50list was seen live (probe 5 Dec 2026)


def _t(group: str, rows: str) -> list[IndexDef]:
    out = []
    for line in rows.strip().splitlines():
        slug, name, csv = [p.strip() for p in line.split("|")]
        out.append(IndexDef(slug, name, group, csv or None, slug == "nifty-50"))
    return out


INDICES: tuple[IndexDef, ...] = tuple(
    _t("broad", """
nifty-50 | Nifty 50 | ind_nifty50list
nifty-next-50 | Nifty Next 50 | ind_niftynext50list
nifty-100 | Nifty 100 | ind_nifty100list
nifty-200 | Nifty 200 | ind_nifty200list
nifty-500 | Nifty 500 | ind_nifty500list
nifty-midcap-50 | Nifty Midcap 50 | ind_niftymidcap50list
nifty-midcap-100 | NIFTY MIDCAP 100 | ind_niftymidcap100list
nifty-midcap-150 | NIFTY MIDCAP 150 | ind_niftymidcap150list
nifty-smallcap-50 | NIFTY SMLCAP 50 | ind_niftysmallcap50list
nifty-smallcap-100 | NIFTY SMLCAP 100 | ind_niftysmallcap100list
nifty-smallcap-250 | NIFTY SMLCAP 250 | ind_niftysmallcap250list
nifty-largemidcap-250 | NIFTY LARGEMID250 | ind_niftylargemidcap250list
nifty-midsmallcap-400 | NIFTY MIDSML 400 | ind_niftymidsmallcap400list
nifty-total-market | NIFTY TOTAL MKT |
nifty-microcap-250 | NIFTY MICROCAP250 |
""") + _t("sectoral", """
nifty-auto | Nifty Auto | ind_niftyautolist
nifty-bank | Nifty Bank | ind_niftybanklist
nifty-financial-services | Nifty Fin Service | ind_niftyfinancelist
nifty-fmcg | Nifty FMCG | ind_niftyfmcglist
nifty-it | Nifty IT | ind_niftyitlist
nifty-media | Nifty Media | ind_niftymedialist
nifty-metal | Nifty Metal | ind_niftymetallist
nifty-pharma | Nifty Pharma | ind_niftypharmalist
nifty-private-bank | Nifty Pvt Bank | ind_nifty_privatebanklist
nifty-psu-bank | Nifty PSU Bank | ind_niftypsubanklist
nifty-realty | Nifty Realty | ind_niftyrealtylist
nifty-healthcare | NIFTY HEALTHCARE | ind_niftyhealthcarelist
nifty-consumer-durables | NIFTY CONSR DURBL | ind_niftyconsumerdurableslist
nifty-oil-and-gas | NIFTY OIL AND GAS | ind_niftyoilgaslist
nifty-energy | Nifty Energy | ind_niftyenergylist
nifty-infrastructure | Nifty Infra | ind_niftyinfralist
nifty-commodities | Nifty Commodities | ind_niftycommoditieslist
nifty-consumption | Nifty Consumption | ind_niftyconsumptionlist
nifty-pse | Nifty PSE | ind_niftypselist
nifty-cpse | Nifty CPSE | ind_niftycpselist
nifty-mnc | Nifty MNC | ind_niftymnclist
nifty-services-sector | Nifty Serv Sector | ind_niftyservicesectorlist
""") + _t("factor", """
nifty-alpha-50 | NIFTY ALPHA 50 | ind_niftyalpha50list
nifty-low-volatility-50 | Nifty Low Vol 50 | ind_niftylowvol50list
nifty200-momentum-30 | Nifty200Momentm30 | ind_nifty200momentum30list
nifty500-momentum-50 | Nifty500Momentm50 | ind_nifty500momentum50list
nifty-midcap150-momentum-50 | NIFTYM150MOMNTM50 |
nifty500-value-50 | Nifty500 Value 50 | ind_nifty500value50list
nifty200-value-30 | Nifty200 Value 30 | ind_nifty200value30list
nifty200-quality-30 | NIFTY200 QUALITY 30 | ind_nifty200quality30list
nifty100-quality-30 | NIFTY100 QUALTY30 | ind_nifty100quality30list
nifty500-quality-50 | Nifty500 Qlty50 |
nifty100-low-volatility-30 | NIFTY100 LOWVOL30 | ind_nifty100lowvol30list
nifty500-low-volatility-50 | Nifty500 LowVol50 |
nifty100-alpha-30 | Nifty100 Alpha 30 |
nifty200-alpha-30 | Nifty200 Alpha 30 |
nifty-alpha-low-volatility-30 | NIFTY ALPHALOWVOL |
nifty-aqlv-30 | Nifty AQLV 30 |
"""))
_BY_SLUG = {i.slug: i for i in INDICES}


def index_by_slug(slug: str) -> IndexDef:
    return _BY_SLUG[slug]


def estimate_history_requests() -> int:
    return len(KINDS) * len(INDICES)


# --------------------------------------------------------------------------- transport (spec N1)
class NiftyTransport(UrllibTransport):
    """GET for everything except the logical ``/BackPage/`` URLs, which are sent as the site's own JSON POST."""

    def get(self, url: str, *, headers: Mapping[str, str], timeout: float) -> Response:
        parts = urlsplit(url)
        if not parts.path.startswith("/BackPage/"):
            return super().get(url, headers=headers, timeout=timeout)
        cinfo = parse_qs(parts.query, keep_blank_values=True).get("cinfo")
        if not cinfo or len(cinfo) != 1:
            raise TransportError("BackPage URL without exactly one cinfo")
        body = json.dumps({"cinfo": cinfo[0]}, separators=(",", ":")).encode("utf-8")
        sent = {k: v for k, v in headers.items() if k.lower() not in ("content-type", "content-length", "cookie", "referer")}
        sent["Content-Type"] = "application/json; charset=UTF-8"
        return self._post(parts, url, body, sent, timeout)

    def _post(self, parts, logical_url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> Response:
        """One POST (http.client, like the base GET): no redirect, no cookie jar, only the given headers plus
        Host, Content-Length and Connection: close. The whole call is bounded by 4 x timeout."""
        scheme = parts.scheme.lower()
        if scheme not in self._schemes or not parts.hostname:
            raise ValueError(f"URL scheme or host not allowed: {logical_url!r}")
        deadline = time.monotonic() + 4 * timeout
        if scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                parts.hostname, parts.port, timeout=timeout, context=ssl.create_default_context())
        else:
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
        expired = threading.Event()
        timer: threading.Timer | None = None
        try:
            try:
                conn.connect()

                def _expire(sock=conn.sock) -> None:
                    expired.set()
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                timer = threading.Timer(max(4 * timeout, 0.001), _expire)
                timer.daemon = True
                timer.start()
                conn.putrequest("POST", parts.path, skip_host=False, skip_accept_encoding=True)
                for name, value in headers.items():
                    conn.putheader(name, value)
                conn.putheader("Content-Length", str(len(body)))
                conn.putheader("Connection", "close")
                conn.endheaders(body)
                r = conn.getresponse()
                raw = self._read_body(r, deadline)
                status, hdrs = r.status, self._headers(r.getheaders())
            except (OSError, http.client.HTTPException, UnicodeError, socket.timeout) as e:
                if expired.is_set():
                    raise TransportError("timeout: whole request exceeded 4 x timeout") from None
                raise TransportError(f"{type(e).__name__}: {e}") from None
        finally:
            if timer is not None:
                timer.cancel()
            conn.close()
        if expired.is_set():
            raise TransportError("timeout: whole request exceeded 4 x timeout")
        body_out, hdrs = self._decode(raw, hdrs)
        return Response(status=status, headers=hdrs, body=body_out, url=logical_url)


# --------------------------------------------------------------------------- collectors
def _dmy(d: date) -> str:
    return f"{d.day:02d}-{_MON3[d.month - 1]}-{d.year}"


def _unreadable(why: str) -> BodyVerdict:
    return BodyVerdict(Outcome.UNREADABLE, "check: " + why)


@dataclass(frozen=True)
class HistReq:
    kind: str
    index: IndexDef
    start: date
    end: date

    @property
    def key(self) -> str:
        return f"{self.kind}/{self.index.slug}/{self.start.isoformat()}_{self.end.isoformat()}"

    @property
    def url(self) -> str:
        n = self.index.name.upper()
        cinfo = f"{{'name':'{n}','startDate':'{_dmy(self.start)}','endDate':'{_dmy(self.end)}','indexName':'{n}'}}"
        return f"{BASE}/BackPage/{ENDPOINT[self.kind]}?cinfo={quote(cinfo, safe='')}"


class _Base(Collector):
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


@register_adapter
class NiftyHistoryCollector(_Base):
    source = "nifty_index_history"
    source_version = "nifty-index-history-v1"

    def __init__(self, requests: Sequence[HistReq], **kw) -> None:
        super().__init__(**kw)
        self._reqs = {r.key: r for r in requests}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return list(self._reqs)

    def url(self, key: str) -> str:
        return self._reqs[key].url

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        if not 200 <= resp.status <= 299:
            return BodyVerdict(Outcome.UNREADABLE, f"http {resp.status}")
        req = self._reqs.get(key)
        if req is None:
            return _unreadable("unknown key")
        try:
            rows = json.loads(resp.body.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            return _unreadable("not a JSON array")
        if rows == [] or (isinstance(rows, int) and not isinstance(rows, bool) and rows == 0):
            if req.kind == "price":
                return _unreadable("no rows")
            return BodyVerdict(Outcome.MISSING_HOLIDAY, "no data for index")
        if not isinstance(rows, list):
            return _unreadable("not a JSON array")
        dfield, vfield = _DATE_FIELD[req.kind], _VALUE_FIELD[req.kind]
        newest = None
        for r in rows:
            m = _ROW_DATE.match(str(r.get(dfield, ""))) if isinstance(r, dict) else None
            if m is None or _MON3.count(m.group(2)) != 1 or not str(r.get(vfield, "")).strip():
                return _unreadable(f"row without {dfield} or {vfield}")
            d = date(int(m.group(3)), _MON3.index(m.group(2)) + 1, int(m.group(1)))
            if not req.start <= d <= req.end:
                return _unreadable(f"row date {d} outside {req.start}..{req.end}")
            newest = d if newest is None or d > newest else newest
        if newest < req.end - timedelta(days=10):
            return _unreadable(f"newest row {newest} more than 10 days before {req.end}")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


@register_adapter
class NiftyConstituentsCollector(_Base):
    source = "nifty_constituents"
    source_version = "nifty-constituents-v1"

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        d, out = run_range.start, []
        while d <= run_range.end:
            out += [f"{i.slug}/{d.isoformat()}" for i in INDICES if i.csv]
            d += timedelta(days=1)
        return out

    def url(self, key: str) -> str:
        return f"{BASE}/IndexConstituent/{_BY_SLUG[key.split('/')[0]].csv}.csv"

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        idx = _BY_SLUG[key.split("/")[0]]
        if resp.status == 404 and not idx.csv_verified:
            return BodyVerdict(Outcome.MISSING_HOLIDAY, "no file at pattern slug")
        if not 200 <= resp.status <= 299:
            return BodyVerdict(Outcome.UNREADABLE, f"http {resp.status}")
        body = resp.body.lstrip(b"\xef\xbb\xbf")
        if body[:1] == b"<":
            return _unreadable("HTML page instead of the file")
        lines = body.decode("utf-8", "replace").splitlines()
        if not lines or lines[0].strip() != CSV_HEADER:
            return _unreadable("header line differs")
        rows = [ln for ln in lines[1:] if ln.strip()]
        if len(rows) < 5:
            return _unreadable(f"only {len(rows)} rows")
        for ln in rows:
            f = ln.rsplit(",", 4)
            if len(f) != 5 or len(f[4].strip()) != 12 or not f[4].strip().startswith("IN"):
                return _unreadable("row without a 12 character ISIN")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


ADAPTERS = (NiftyHistoryCollector, NiftyConstituentsCollector)


# --------------------------------------------------------------------------- runs (spec N5)
def _ist(now: datetime) -> datetime:
    return now.astimezone(IST)


def _guard(now: datetime) -> None:
    from investos.backfill.runner import market_hours
    if market_hours(_ist(now)):
        raise MarketHoursError("market hours: no niftyindices requests Monday to Friday 08:30 to 16:30 IST")


def _chosen(slugs: Sequence[str] | None) -> list[IndexDef]:
    return list(INDICES) if slugs is None else [_BY_SLUG[s] for s in slugs]


def run_daily(cfg, *, now: datetime, transport, manifest, slugs: Sequence[str] | None = None, dry_run: bool = False,
              **ckw):
    _guard(now)
    today = _ist(now).date()
    start = today - timedelta(days=DAILY_LOOKBACK_DAYS)
    idxs = _chosen(slugs)
    reqs = [HistReq(k, i, start, today) for i in idxs for k in KINDS]
    ck = [f"{i.slug}/{today.isoformat()}" for i in idxs if i.csv]
    hist = NiftyHistoryCollector(requests=reqs, transport=transport, manifest=manifest, cfg=cfg, **ckw)
    cons = NiftyConstituentsCollector(only_keys=ck, transport=transport, manifest=manifest, cfg=cfg, **ckw)
    rr = RunRange(today, today)
    if dry_run:
        return {hist.source: list(hist.keys(rr)), cons.source: list(cons.keys(rr))}
    out = {hist.source: hist.run(rr)}
    if out[hist.source].status != "aborted":
        out[cons.source] = cons.run(rr)
    return out


def run_history(cfg, *, now: datetime, transport, manifest, slugs: Sequence[str] | None = None,
                max_indices: int | None = None, dry_run: bool = False, **ckw) -> HistoryResult:
    _guard(now)
    ledger = WindowLedger(cfg, "nifty_index_history")
    done = ledger.read()                                         # GovLedgerError before any request
    end = _ist(now).date() - timedelta(days=1)
    groups = []
    for i in _chosen(slugs):
        todo = [k for k in KINDS if not any(d.startswith(f"{k}/{i.slug}/{HIST_START.isoformat()}_") for d in done)]
        if todo:
            groups.append((i, todo))
    total = sum(len(t) for _, t in groups)
    if dry_run:
        return HistoryResult(len(groups), total, 0, 0, None)
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "nifty-history"
    calls, ran, stopped = 0, 0, None
    for i, kinds in groups:
        if max_indices is not None and ran >= max_indices:
            break
        if ran:                                                  # the clock may have entered market hours since the start
            try:
                _guard(clock())
            except MarketHoursError:
                stopped = "market hours"
                break
        reqs = [HistReq(k, i, HIST_START, end) for k in kinds]
        res = NiftyHistoryCollector(requests=reqs, transport=transport, manifest=manifest, cfg=cfg, **ckw).run(
            RunRange(HIST_START, end))
        ran += 1
        calls += res.http_calls
        for key, o in res.outcomes.items():
            if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY):
                ledger.append(key, "fetched", run_id, clock())
            elif o is Outcome.MISSING_HOLIDAY:
                ledger.append(key, "empty", run_id, clock())
        if res.status == "aborted":
            stopped = f"{i.slug} aborted"
            break
    return HistoryResult(len(groups), total, ran, calls, stopped)


def run_smoke(cfg, *, now: datetime, transport, manifest, **ckw) -> dict[str, str]:
    """One request per source (spec N5). A block means the site needs a real browser."""
    _guard(now)
    today = _ist(now).date()
    n50 = _BY_SLUG["nifty-50"]
    req = HistReq("price", n50, today - timedelta(days=_SMOKE_LOOKBACK), today)
    ckey = f"{n50.slug}/{today.isoformat()}"
    runs = (("nifty_index_history", NiftyHistoryCollector(requests=[req], transport=transport, manifest=manifest, cfg=cfg, **ckw), req.key),
            ("nifty_constituents", NiftyConstituentsCollector(only_keys=[ckey], transport=transport, manifest=manifest, cfg=cfg, **ckw), ckey))
    out: dict[str, str] = {}
    for src, c, key in runs:
        res = c.run(RunRange(today, today))
        o = res.outcomes.get(key)
        if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY, Outcome.MISSING_HOLIDAY, Outcome.SKIPPED):
            out[src] = "ok"
        elif any(_BLOCK_REASON.match(r) for r in _gap_reasons(res)):
            out[src] = "needs real browser"
        else:
            out[src] = "failed " + "; ".join(_gap_reasons(res))[:120]
    return out


# --------------------------------------------------------------------------- CLI (spec N6)
USAGE = ("usage: investos collect niftyindices [--daily|--history] [--dry-run] [--max-indices N]\n"
         "       investos collect niftyindices --smoke")


def main(args: list[str], *, notifier=None) -> int:
    import os
    from pathlib import Path
    from types import SimpleNamespace
    flags: set[str] = set()
    max_idx = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--max-indices" and i + 1 < len(args) and args[i + 1].isdigit() and int(args[i + 1]) >= 1:
            max_idx = int(args[i + 1])
            i += 2
            continue
        if a in ("--daily", "--history", "--dry-run", "--smoke"):
            flags.add(a)
            i += 1
            continue
        print(USAGE)
        return 2
    history = "--history" in flags
    if ("--daily" in flags and history) or ("--smoke" in flags and flags - {"--smoke"}) \
            or (max_idx is not None and not history) or ("--smoke" in flags and max_idx is not None):
        print(USAGE)
        return 2
    from investos.core.config import ConfigError, load_config
    try:
        if "INVESTOS_ROOT" in os.environ or "INVESTOS_CONFIG" in os.environ:
            cfg = load_config()
        else:
            cwd = Path.cwd()
            top = next((d for d in [cwd, *cwd.parents] if (d / "pyproject.toml").is_file()), None)
            cfg = load_config(repo_root=top)
    except ConfigError as e:
        print(f"investos collect niftyindices: {e}", file=sys.stderr)
        return 1
    from investos.acquire.access import AccessState, AccessStateError
    from investos.acquire.base import _check_contact
    try:
        _check_contact(cfg.collect.contact, SimpleNamespace(real_network=True))
    except ValueError as e:
        print(f"investos collect niftyindices: {e}", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    try:
        for s in ("nifty_index_history", "nifty_constituents"):
            AccessState(cfg, s, clock=lambda: now).events()
    except AccessStateError as e:
        print(f"investos collect niftyindices: access state unreadable: {e}", file=sys.stderr)
        return 1
    from investos.acquire.manifest import ManifestStore
    from investos.core.notify import NullNotifier
    transport = NiftyTransport(max_body_bytes=cfg.collect.max_body_bytes)
    notifier = notifier if notifier is not None else NullNotifier()
    manifest = ManifestStore.from_config(cfg)
    dry = "--dry-run" in flags
    me = sys.modules[__name__]                                     # looked up at call time (tests replace the runs)
    try:
        if "--smoke" in flags:
            for s, v in me.run_smoke(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier).items():
                print(f"{s}: {v}")
            return 0
        if history:
            res = me.run_history(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier,
                                 max_indices=max_idx or HIST_SLICE, dry_run=dry)
            if res is not None:
                print(f"history: {res.todo_windows} indices / {res.todo_keys} keys left, ran {res.groups_run}, "
                      f"{res.http_calls} requests" + (f", stopped: {res.stopped}" if res.stopped else ""))
            return 0
        res = me.run_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier, dry_run=dry)
    except MarketHoursError as e:
        print(f"investos collect niftyindices: {e}")
        return 0
    except GovLedgerError as e:
        print(f"investos collect niftyindices: {e}", file=sys.stderr)
        return 1
    for s, r in (res or {}).items():
        print(f"daily {s}: {', '.join(r)}" if dry else f"{s}: {r.status} ({r.http_calls} requests)")
    return 0

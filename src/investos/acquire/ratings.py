"""Credit-rating rationales (S1-T23): ICRA (PDF by sequential id) and CRISIL (newest-100 JSON listing plus the PDFs it links).
Honest GET only, gov.py style: the collector base does the HTTP, the byte-exact storing and the access rules; here each class
only names its keys and URLs and refuses bodies that are not the data. No live probe was possible when this was written, so
three facts are assumptions with a named fallback (BUILD.md, "live checks due"): what a missing ICRA id returns (any 404/410/204/3xx
or a 200 body that is not a PDF counts as a miss), the CRISIL JSON row shape (rows are found by key name, not by position), and the
CRISIL rationale file URL (CRISIL_DOC_URL, off unless --pdfs)."""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence
from urllib.parse import quote

from investos.acquire.base import BodyVerdict, Outcome, Response, RunRange
from investos.acquire.gov import GovLedgerError, WindowLedger, _GovCollector, _today_of, _unreadable
from investos.acquire.registry import register_adapter

__all__ = ["IcraRationaleCollector", "CrisilListingCollector", "CrisilRationaleCollector", "CrisilDoc", "RatingsResult",
           "icra_url", "crisil_listing_url", "extract_listing_docs", "run_icra_daily", "run_icra_history",
           "run_crisil_daily", "main", "ADAPTERS", "ICRA_SEED_ID", "ICRA_MISS_STREAK", "ICRA_HIST_SLICE", "CRISIL_DOC_URL"]

ICRA_URL = "https://www.icra.in/Rating/GetRationalReportFilePdf?id={id}"
ICRA_SEED_ID = 147420           # a recent id (evidence VERIFY_SWEEP_B); the first daily run starts here
ICRA_MISS_STREAK = 25           # consecutive misses that end a daily walk
ICRA_MAX_IDS_DAILY = 3000
ICRA_HIST_SLICE = 1500          # ids per hourly history run: 1500 x 2.0 s spacing = 50 minutes
CRISIL_LISTING = ("https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/rating-rationale/"
                  "_jcr_content/wrapper_100_par/ratingresultlisting.results.json?cmd=RR&start={start}&limit=100&filters={{}}")
CRISIL_DOC_URL = "https://www.crisilratings.com/mnt/winshare/Ratings/RatingList/RatingDocs/{name}"     # UNVERIFIED pattern
CRISIL_MAX_PDFS = 150
_MISS_STATUS = frozenset({204, 404, 410})
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._() ,&%+-]{0,200}\Z")
_MIN_PDF = 1024


def icra_url(i: int) -> str:
    return ICRA_URL.format(id=i)


def crisil_listing_url(start: int) -> str:
    return CRISIL_LISTING.format(start=start)


# --------------------------------------------------------------------------- ICRA
@register_adapter
class IcraRationaleCollector(_GovCollector):
    source = "icra_rationale"
    source_version = "icra-rationale-v1"

    def __init__(self, *a, ids: Sequence[int] = (), **kw) -> None:
        super().__init__(*a, **kw)
        self._ids = tuple(ids)

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"id/{i}" for i in self._ids]

    def url(self, key: str) -> str:
        return icra_url(int(key.split("/", 1)[1]))

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        if resp.status in _MISS_STATUS or 300 <= resp.status <= 399:
            return BodyVerdict(Outcome.MISSING_HOLIDAY, f"http {resp.status}: no report under this id")
        bad = self._http(resp)
        if bad:
            return bad
        if resp.body.startswith(b"%PDF-") and len(resp.body) >= _MIN_PDF:
            return BodyVerdict(Outcome.FETCHED, "", 1)
        return BodyVerdict(Outcome.MISSING_HOLIDAY, "200 body is not a PDF: no report under this id")


@dataclass(frozen=True)
class RatingsResult:
    fetched: int
    missed: int
    calls: int
    stopped: str | None
    todo: int = 0               # history: ids still not done (dry run: what a run would see)
    first: int | None = None
    last: int | None = None


def _ids_key(i: int) -> str:
    return f"id/{i}"


def _fetched_ids(done: dict[str, str]) -> list[int]:
    return [int(k.split("/", 1)[1]) for k, s in done.items() if s == "fetched" and k.startswith("id/")]


def _run_ids(cfg, ids: Sequence[int], now, transport, manifest, ledger, run_id, clock, ckw):
    """One collector run over ``ids``; returns (RunResult, {id: 'hit'|'miss'|'bad'}). Ledger written for hits and misses."""
    day = _today_of(now)
    c = IcraRationaleCollector(ids=ids, transport=transport, manifest=manifest, cfg=cfg, **ckw)
    res = c.run(RunRange(day, day))
    kinds: dict[int, str] = {}
    for i in ids:
        o = res.outcomes.get(_ids_key(i))
        if o in (Outcome.FETCHED, Outcome.FETCHED_EMPTY, Outcome.SKIPPED):
            kinds[i] = "hit"
            ledger.append(_ids_key(i), "fetched", run_id, clock())
        elif o is Outcome.MISSING_HOLIDAY:
            kinds[i] = "miss"
            ledger.append(_ids_key(i), "empty", run_id, clock())
        elif o is not None:
            kinds[i] = "bad"
    return res, kinds


def run_icra_daily(cfg, *, now: datetime, transport, manifest, max_misses: int = ICRA_MISS_STREAK,
                   max_ids: int = ICRA_MAX_IDS_DAILY, dry_run: bool = False, **ckw) -> RatingsResult:
    """Walk new ids upward from the highest id seen until ``max_misses`` consecutive misses."""
    ledger = WindowLedger(cfg, "icra_rationale")
    done = ledger.read()                                         # GovLedgerError before any request
    seen = _fetched_ids(done)
    nxt = (max(seen) + 1) if seen else ICRA_SEED_ID
    if dry_run:
        return RatingsResult(0, 0, 0, None, max_misses, nxt, nxt + max_misses - 1)
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "icra-daily"
    fetched = missed = calls = tried = streak = 0
    stopped = None
    while streak < max_misses and tried < max_ids:
        batch = list(range(nxt, nxt + min(max_misses - streak, max_ids - tried)))
        res, kinds = _run_ids(cfg, batch, now, transport, manifest, ledger, run_id, clock, ckw)
        calls += res.http_calls
        for i in batch:
            k = kinds.get(i)
            if k is None:
                break
            tried += 1
            nxt = i + 1
            if k == "hit":
                fetched, streak = fetched + 1, 0
            else:
                missed, streak = missed + (k == "miss"), streak + 1
        if res.status == "aborted" or any(i not in kinds for i in batch):
            stopped = f"ids {batch[0]}..{batch[-1]} aborted"
            break
    return RatingsResult(fetched, missed, calls, stopped, 0, seen and max(seen) or None, nxt - 1)


def run_icra_history(cfg, *, now: datetime, transport, manifest, top: int | None = None, max_ids: int = ICRA_HIST_SLICE,
                     dry_run: bool = False, **ckw) -> RatingsResult:
    """Ids downward from ``top`` (default the highest fetched id, else the seed) to 1, one bounded slice per run."""
    ledger = WindowLedger(cfg, "icra_rationale")
    done = ledger.read()
    if top is None:
        seen = _fetched_ids(done)
        top = max(seen) if seen else ICRA_SEED_ID
    todo = [i for i in range(top, 0, -1) if _ids_key(i) not in done]
    if dry_run:
        return RatingsResult(0, 0, 0, None, len(todo), todo[0] if todo else None, todo[min(max_ids, len(todo)) - 1] if todo else None)
    batch = todo[:max_ids]
    if not batch:
        return RatingsResult(0, 0, 0, None, 0)
    clock = ckw.get("clock") or (lambda: datetime.now(timezone.utc))
    run_id = ckw.get("run_id") or "icra-history"
    res, kinds = _run_ids(cfg, batch, now, transport, manifest, ledger, run_id, clock, ckw)
    stopped = f"ids {batch[0]}..{batch[-1]} aborted" if res.status == "aborted" else None
    return RatingsResult(sum(v == "hit" for v in kinds.values()), sum(v == "miss" for v in kinds.values()), res.http_calls,
                         stopped, len(todo) - len(kinds), batch[0], batch[-1])


# --------------------------------------------------------------------------- CRISIL
def _json(body: bytes):
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None


def _dict_lists(obj):
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            yield obj
        for x in obj:
            yield from _dict_lists(x)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _dict_lists(v)


def _rows(body: bytes) -> list[dict]:
    """The largest list of objects anywhere in the JSON (the row shape was not seen live)."""
    best: list[dict] = []
    for lst in _dict_lists(_json(body)):
        if len(lst) > len(best):
            best = lst
    return best


@dataclass(frozen=True)
class CrisilDoc:
    name: str

    @property
    def key(self) -> str:
        return f"doc/{self.name}"

    @property
    def url(self) -> str:
        return CRISIL_DOC_URL.format(name=quote(self.name, safe="()%,&+"))


def extract_listing_docs(body: bytes) -> list[CrisilDoc]:
    out: dict[str, CrisilDoc] = {}
    for row in _rows(body):
        n = row.get("ratingFileName")
        if isinstance(n, str) and n.strip() and ".." not in n and _SAFE_NAME.match(n.strip()):
            out.setdefault(n.strip(), CrisilDoc(n.strip()))
    return list(out.values())


@register_adapter
class CrisilListingCollector(_GovCollector):
    source = "crisil_listing"
    source_version = "crisil-listing-v1"

    def __init__(self, *a, starts: Sequence[int] = (0,), **kw) -> None:
        super().__init__(*a, **kw)
        self._starts = tuple(starts)

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return [f"listing/{d.isoformat()}/start{s}" for d in self._days(run_range) for s in self._starts]

    def url(self, key: str) -> str:
        return crisil_listing_url(int(key.rsplit("start", 1)[1]))

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if _json(resp.body) is None:
            return _unreadable("listing is not JSON")
        rows = _rows(resp.body)
        if not rows:
            return _unreadable("listing JSON holds no rows")
        return BodyVerdict(Outcome.FETCHED, "", len(rows))


@register_adapter
class CrisilRationaleCollector(_GovCollector):
    source = "crisil_rationale"
    source_version = "crisil-rationale-v1"

    def __init__(self, *a, docs: Sequence[CrisilDoc] = (), **kw) -> None:
        super().__init__(*a, **kw)
        self._docs = {d.key: d for d in docs}

    def _keys(self, run_range: RunRange) -> Iterable[str]:
        return list(self._docs)

    def url(self, key: str) -> str:
        return self._docs[key].url

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        bad = self._http(resp)
        if bad:
            return bad
        if not resp.body.startswith(b"%PDF-") or len(resp.body) < _MIN_PDF:
            return _unreadable("body is not a PDF")
        return BodyVerdict(Outcome.FETCHED, "", 1)


def run_crisil_daily(cfg, *, now: datetime, transport, manifest, starts: Sequence[int] = (0,), pdfs: bool = False,
                     max_pdfs: int = CRISIL_MAX_PDFS, dry_run: bool = False, **ckw) -> dict:
    """The newest-100 listing for today; with ``pdfs`` also the rationale files it names that are not stored yet."""
    day = _today_of(now)
    rr = RunRange(day, day)
    lc = CrisilListingCollector(starts=starts, transport=transport, manifest=manifest, cfg=cfg, **ckw)
    out: dict = {}
    if dry_run:
        out["crisil_listing"] = list(lc.keys(rr))
        return out
    out["crisil_listing"] = lc.run(rr)
    if not pdfs:
        return out
    docs: list[CrisilDoc] = []
    for s in starts:
        e = manifest.get_by_key("crisil_listing", f"listing/{day.isoformat()}/start{s}")
        if e is not None:
            docs += extract_listing_docs(manifest.read_bytes("crisil_listing", e.sha256))
    docs = [d for d in dict.fromkeys(docs) if manifest.get_by_key("crisil_rationale", d.key) is None][:max_pdfs]
    if docs:
        out["crisil_rationale"] = CrisilRationaleCollector(docs=docs, transport=transport, manifest=manifest, cfg=cfg,
                                                           **ckw).run(rr)
    return out


ADAPTERS = (IcraRationaleCollector, CrisilListingCollector, CrisilRationaleCollector)
SOURCES = ("icra_rationale", "crisil_listing", "crisil_rationale")


# --------------------------------------------------------------------------- CLI
USAGE = ("usage: investos collect ratings [--source icra|crisil] [--daily|--history] [--pdfs] [--max-ids N] [--dry-run]\n"
         "  --history is ICRA only (ids downward, one hourly slice); --pdfs stores the CRISIL rationale files (off by default)")


def main(args: list[str], *, notifier=None) -> int:
    """Exit 0 ran, 1 start refused (contact, config, access state, bad ledger), 2 usage."""
    source, flags, max_ids, i = None, set(), None, 0
    while i < len(args):
        a = args[i]
        if a == "--source" and i + 1 < len(args) and args[i + 1] in ("icra", "crisil") and source is None:
            source, i = args[i + 1], i + 2
        elif a == "--max-ids" and i + 1 < len(args) and args[i + 1].isdigit() and int(args[i + 1]) >= 1:
            max_ids, i = int(args[i + 1]), i + 2
        elif a in ("--daily", "--history", "--pdfs", "--dry-run") and a not in flags:
            flags.add(a)
            i += 1
        else:
            print(USAGE)
            return 2
    history = "--history" in flags
    if (history and ("--daily" in flags or source == "crisil" or "--pdfs" in flags)) or (max_ids and not history):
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
        print(f"investos collect ratings: {e}", file=sys.stderr)
        return 1
    from investos.acquire.access import AccessState, AccessStateError
    from investos.acquire.base import _check_contact
    try:
        _check_contact(cfg.collect.contact, SimpleNamespace(real_network=True))
    except ValueError as e:
        print(f"investos collect ratings: {e}", file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    do_icra, do_crisil = source in (None, "icra"), source in (None, "crisil") and not history
    involved = (["icra_rationale"] if do_icra else []) + (list(SOURCES[1:]) if do_crisil else [])
    try:
        for s in involved:
            AccessState(cfg, s, clock=lambda: now).events()
    except AccessStateError as e:
        print(f"investos collect ratings: access state unreadable: {e}", file=sys.stderr)
        return 1
    from investos.acquire.manifest import ManifestStore
    from investos.acquire.transport import UrllibTransport
    from investos.core.notify import NullNotifier
    transport = UrllibTransport(max_body_bytes=cfg.collect.max_body_bytes)
    notifier = notifier if notifier is not None else NullNotifier()
    manifest = ManifestStore.from_config(cfg)
    dry = "--dry-run" in flags
    try:
        if do_icra:
            if history:
                r = run_icra_history(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier, dry_run=dry,
                                     max_ids=max_ids or ICRA_HIST_SLICE)
            else:
                r = run_icra_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier, dry_run=dry)
            print(f"icra: fetched {r.fetched}, missed {r.missed}, {r.calls} requests, {r.todo} ids left"
                  + (f", stopped: {r.stopped}" if r.stopped else ""))
        if do_crisil:
            res = run_crisil_daily(cfg, now=now, transport=transport, manifest=manifest, notifier=notifier, dry_run=dry,
                                   pdfs="--pdfs" in flags)
            for s, v in res.items():
                print(f"{s}: {', '.join(v)}" if dry else f"{s}: {v.status} ({v.http_calls} requests)")
    except GovLedgerError as e:
        print(f"investos collect ratings: {e}", file=sys.stderr)
        return 1
    return 0

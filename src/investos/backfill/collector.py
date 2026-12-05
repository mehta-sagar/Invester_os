"""The per-endpoint collector class (spec collect_backfill R1, R8a, R11, R17).

A thin `Collector` subclass of the unchanged base: it stores the bytes of a window exactly as the transport returned
them. ``check_body`` looks inside a body only to confirm it is JSON of the probed shape, to count the rows at
``rows_path`` and to read each row's date field for the in-file date check; it never changes, drops or de-duplicates a row."""
from __future__ import annotations

import hashlib
import json
from math import ceil
from typing import ClassVar, Iterable, Mapping, Sequence
from urllib.parse import urldefrag, urlparse

from investos.acquire.access import limiter_interval
from investos.acquire.base import (AccessMode, BodyVerdict, Collector, Outcome, Response, RunRange, TransportError,
                                   _FLOOR_INTERVAL_S, _Rec, _Stop)
from investos.backfill.archives import file_rows, parse_file
from investos.backfill.bse import is_missing_page
from investos.backfill.endpoints import Endpoint, build_url, parse_day
from investos.backfill.ledger import WindowKey
from investos.backfill.planner import symbol_parts

__all__ = ["BackfillCollector", "make_collector_class", "rows_of", "NOT_JSON", "total_of", "window_rows", "MAX_PAGES"]

NOT_JSON = "not json rows"
ROUND_COUNTS = frozenset({100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000})     # F4: suspicious without a probed cap
MAX_PAGES = 200                                       # G9: a window that claims more pages than this is a failure, not a crawl


def rows_of(body: bytes, rows_path: str) -> list:
    """The row list of a body at ``rows_path`` ("" is a top-level list). ValueError when the body has none."""
    try:
        obj = json.loads(body)
    except (ValueError, UnicodeError):
        raise ValueError(f"{NOT_JSON}: the body is not JSON") from None
    cur = obj
    for part in [p for p in rows_path.split(".") if p]:
        cur = cur.get(part) if isinstance(cur, dict) else None
    if not isinstance(cur, list):
        raise ValueError(f"{NOT_JSON}: no row list " + (f"at {rows_path!r}" if rows_path else "at the top level"))
    return cur


def total_of(body: bytes, total_path: str) -> int:
    """G9: the row total a paginated response states at the dotted key path ``total_path``. ValueError when it has none."""
    try:
        cur = json.loads(body)
    except (ValueError, UnicodeError):
        raise ValueError(f"{NOT_JSON}: the body is not JSON") from None
    for part in total_path.split("."):
        if isinstance(cur, list):                           # S1-T10: a numeric segment indexes a list (BSE Table1.0.ROWCNT)
            cur = cur[int(part)] if part.isdigit() and int(part) < len(cur) else None
        else:
            cur = cur.get(part) if isinstance(cur, dict) else None
    if isinstance(cur, bool) or not isinstance(cur, int) or cur < 0:
        raise ValueError(f"no row total at {total_path!r}")
    return cur


def window_rows(ep: Endpoint, rows_path: str, body: bytes) -> int:
    """The row count of a stored window: the response's total for a paginated endpoint (G9), else the rows in the body."""
    if ep.is_file:                                          # S1-T9: archive file: data rows, 0 for a stored 404 page
        return file_rows(ep.rows_path, ep.date_field, body)
    rows = rows_of(body, rows_path)
    if ep.total_path is None:
        return len(rows)
    if ep.group == "bse" and not rows:                      # S1-T10: an empty BSE day has no total
        return 0
    return total_of(body, ep.total_path)


class BackfillCollector(Collector):
    _ep: ClassVar[Endpoint]
    _probe: ClassVar

    def __init__(self, *, windows: Sequence[WindowKey], origin: str | None = None,
                 symbols: Sequence[str] | None = None, **kw) -> None:
        super().__init__(**kw)
        self._wins: dict[str, WindowKey] = {w.logical_key(): w for w in windows}
        self._origin = origin or self._probe.api_origin
        self._by_part = symbol_parts(symbols) if symbols else {}
        if self._probe.mode == "per_company" and any(w.part not in self._by_part for w in windows):
            raise ValueError("per_company windows need the symbol list they were planned from")

    def keys(self, run_range: RunRange) -> Iterable[str]:
        return list(self._wins)

    def url(self, key: str) -> str:
        w, p = self._wins[key], self._probe
        sym = self._by_part[w.part] if p.mode == "per_company" else None
        return build_url(self._ep, self._origin, w.start, w.end, to_inclusive=p.to_inclusive,
                         date_format=p.date_format, symbol=sym)

    def check_body(self, key: str, resp: Response) -> BodyVerdict:
        w, p = self._wins[key], self._probe
        if self._ep.is_file:
            return self._check_file(w, resp)
        try:
            rows = rows_of(resp.body, p.rows_path)
        except ValueError as e:
            return BodyVerdict(Outcome.UNREADABLE, str(e))
        if self._ep.total_path is not None:
            self.page_limit = None                         # G9: a page size is never a row cap
            return self._check_paged(key, w, rows, resp)
        # F4: with no probed or table cap, a round count of 100 or more is read as a silent truncation: the base then
        # treats the window as at its page limit (split, or unsplittable at one day). The limit is set per window.
        n = len(rows)
        no_cap = p.row_cap is None and self._ep.row_cap is None
        self.page_limit = n if no_cap and n >= 100 and n in ROUND_COUNTS else type(self).page_limit
        if not rows:
            return BodyVerdict(Outcome.FETCHED_EMPTY, record_count=0)
        bad = self._dates_outside(w, rows)
        if bad:
            return BodyVerdict(Outcome.UNREADABLE, bad)
        return BodyVerdict(Outcome.FETCHED, record_count=len(rows))

    def _check_file(self, w: WindowKey, resp: Response) -> BodyVerdict:
        """S1-T9 (H4): a 2xx body must be the file of the window's day (a 404 never gets here: see ``_judge``)."""
        if not 200 <= resp.status <= 299:
            return BodyVerdict(Outcome.UNREADABLE, f"http {resp.status}")
        ep = self._ep
        try:
            n, days = parse_file(ep.rows_path, ep.date_field, resp.body)
        except ValueError as e:
            return BodyVerdict(Outcome.UNREADABLE, str(e))
        if not ep.is_snapshot and days and days != {w.start}:       # S1-T13: a snapshot carries no day; S1-T19: nor do @text_file/@xls_file (empty set)
            return BodyVerdict(Outcome.UNREADABLE, "date outside window: file carries "
                               + ", ".join(sorted(d.isoformat() for d in days)) + f", window is {w.start}")
        return BodyVerdict(Outcome.FETCHED, record_count=n)

    def _dates_outside(self, w: WindowKey, rows: list) -> str:
        """The in-file date check (R8a): "" when every row's date field lies in the window, else the reason."""
        p = self._probe
        if not p.date_field or p.mode == "per_company":
            return ""
        for row in rows:
            day = parse_day(row.get(p.date_field)) if isinstance(row, Mapping) else None
            if day is None:
                return f"row without a usable {p.date_field} value"
            if not w.start <= day <= w.end:
                return f"date outside window: {day} not in {w.start}..{w.end}"
        return ""

    _page_stop: _Stop | None = None

    def _judge(self, key, url, resp, received_at, final_url, sent):
        """D3: a daily-cap or access-state refusal on page n >= 2 aborts the run like the same refusal on page 1 (no
        `failed` line for the window): the base's `_judge` turns exceptions of `check_body` into UNREADABLE, so the stop
        is kept aside and raised here, where `_do_key` handles it."""
        self._page_stop = None
        if self._ep.is_file and (resp.status == 404 or (self._ep.group == "bse" and resp.status == 200
                                                          and is_missing_page(resp.body))):
            # S1-T9 (H4): no file that day: the page is kept as evidence. S1-T10: BSE answers a missing file with
            # HTTP 200 and its own site shell page (probe 5 Dec 2026), recognised by content, never by status alone.
            e = self._store(key, resp.body, url, received_at, final_url, sent)
            return _Rec(Outcome.FETCHED_EMPTY, ("http 404: " if resp.status == 404 else "") + "no file for this day", [(e.logical_key, e.sha256)])
        rec = super()._judge(key, url, resp, received_at, final_url, sent)
        if self._page_stop is not None:
            stop, self._page_stop = self._page_stop, None
            raise stop
        return rec

    # ---- G9: paginated windows
    def _check_paged(self, key: str, w: WindowKey, rows: list, resp: Response) -> BodyVerdict:
        """Fetch pages 2..N of the window through the same transport (same gate, spacing and night budget), accept only
        when the rows of all pages equal the stated total and no two pages are identical, then store pages 2..N under
        ``<key>/p<n>``. Page 1 is stored by the base afterwards, so its key is what a re-run skips on."""
        ep = self._ep
        try:
            total = total_of(resp.body, ep.total_path)
        except ValueError as e:
            if ep.group == "bse" and not rows:             # S1-T10: BSE serves an empty day as empty Table and no Table1 row
                return BodyVerdict(Outcome.FETCHED_EMPTY, record_count=0)
            return BodyVerdict(Outcome.UNREADABLE, str(e))
        pages = ceil(total / ep.page_size)
        if pages > MAX_PAGES:
            return BodyVerdict(Outcome.UNREADABLE, f"totalCount {total} needs {pages} pages (more than {MAX_PAGES})")
        bodies, rows_n, extra = [resp.body], len(rows), []
        bad = self._dates_outside(w, rows)
        for pg in range(2, pages + 1):
            if bad:
                break                                      # no more requests for a window that is already failed
            got = self._fetch_page(key, w, pg)
            if isinstance(got, str):
                return BodyVerdict(Outcome.UNREADABLE, got)
            body, rec = got
            try:
                prows = rows_of(body, self._probe.rows_path)
            except ValueError as e:
                return BodyVerdict(Outcome.UNREADABLE, f"page {pg}: {e}")
            bad = self._dates_outside(w, prows)
            bodies.append(body)
            rows_n += len(prows)
            extra.append((pg, body, rec))
        if bad:
            return BodyVerdict(Outcome.UNREADABLE, bad)
        if len({hashlib.sha256(b).hexdigest() for b in bodies}) < len(bodies):
            return BodyVerdict(Outcome.UNREADABLE, f"identical pages: {len(bodies)} pages for totalCount {total}, "
                                                   "two of them have the same bytes (page parameter ignored?)")
        if rows_n != total:
            return BodyVerdict(Outcome.UNREADABLE, f"page count mismatch: totalCount {total}, rows received {rows_n} "
                                                   f"in {len(bodies)} page(s)")
        for pg, body, (url, received_at, final_url, sent) in extra:
            self._store(f"{key}/p{pg}", body, url, received_at, final_url, sent)
        return BodyVerdict(Outcome.FETCHED if total else Outcome.FETCHED_EMPTY, record_count=total)

    def _fetch_page(self, key: str, w: WindowKey, pg: int):
        """One more page of a window: (body, (url, received_at, final_url, sent)), or a reason string when it failed."""
        p = self._probe
        url = build_url(self._ep, self._origin, w.start, w.end, to_inclusive=p.to_inclusive, date_format=p.date_format,
                        page=pg)
        host = (urlparse(url).hostname or "").lower()
        interval = max(self._cfg.rate_limits.interval_for(host), _FLOOR_INTERVAL_S)
        interval = limiter_interval(host, interval, self._cfg.rate_limits.interval_for)
        try:
            self._gate(key, host, interval, 1, "")
        except _Stop as s:                                    # D3: the base's _judge swallows exceptions; _judge below re-raises it
            self._page_stop = s
            return s.reason
        self._calls += 1
        try:
            br = self._browser.fetch(url)
        except TransportError as e:
            return f"transport error on page {pg}: {e}"
        received_at = self._clock()
        blocked = self._block_reason(Response(br.status, br.headers, br.body, url))
        if blocked is not None:
            reason, fields = blocked
            self._record_block(key, host, reason, fields)
            return reason
        if not 200 <= br.status <= 299:
            return f"page {pg}: http {br.status}"
        if urldefrag(br.final_url)[0] != urldefrag(url)[0]:
            return f"page {pg}: redirected to {br.final_url}"
        sent = dict(br.request_headers) if br.request_headers is not None else None
        return bytes(br.body), (url, received_at, br.final_url, sent)


def make_collector_class(ep: Endpoint, probe) -> type[Collector]:
    """One class per endpoint: source `backfill_<id>`, real_browser, page_limit = the probed row cap, else the table cap (G7; None when none)."""
    return type(f"Backfill_{ep.endpoint_id}", (BackfillCollector,), {
        "source": ep.source, "source_version": "backfill-v1", "access_mode": AccessMode.REAL_BROWSER,
        "page_limit": probe.row_cap if probe.row_cap is not None else ep.row_cap,
        "archive": False, "date_keyed": False, "_ep": ep, "_probe": probe})

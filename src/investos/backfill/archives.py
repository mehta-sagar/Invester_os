"""NSE end-of-day archive FILES in the backfill (spec collect_backfill, addendum "S1-T9 archives", H1-H8).

A file endpoint is a table row whose ``rows_path`` starts with ``@``: ``@zip_csv`` (a zip holding one CSV, ``date_field``
names its date column) or ``@mto_dat`` (the MTO delivery text file). One window is one weekday. This module holds the
pure parts (reading a file, the weekday plan) and the probe of a file endpoint."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, timedelta

from investos.acquire.base import UnsafeArchiveError, safe_unzip
from investos.backfill.endpoints import Endpoint, anchor_full, build_url, parse_day

__all__ = ["parse_file", "file_rows", "weekdays", "probe_file", "FILE_KINDS"]

FILE_KINDS = ("@zip_csv", "@mto_dat", "@csv", "@zip_csv_named", "@oi_csv", "@ban_txt", "@csv_snapshot", "@ind_close", "@text_file", "@xls_file", "@list_csv")      # S1-T10: @csv (plain), @zip_csv_named (day in the member name)
_TRADE_DATE_RE = re.compile(r"Trade Date <([^>]*)>")
_ONE_DAY = timedelta(days=1)


def parse_file(kind: str, date_field: str, body: bytes) -> tuple[int, set[date]]:
    """(data rows, the distinct trade dates the file carries). ValueError with the reason when the body is no such file."""
    if body.lstrip()[:1] == b"<":
        raise ValueError("not json rows: an HTML page instead of a file")
    if kind == "@zip_csv":
        return _zip_csv(date_field, body)
    if kind == "@mto_dat":
        return _mto(body)
    if kind == "@csv":
        return _csv_text(date_field, body)
    if kind == "@zip_csv_named":
        return _zip_csv_named(body)
    if kind == "@oi_csv":
        return _oi_csv(body)
    if kind == "@ban_txt":
        return _ban_txt(body)
    if kind == "@csv_snapshot":
        return _snapshot(date_field, body)
    if kind == "@ind_close":
        return _ind_close(date_field, body)
    if kind == "@text_file":
        return _text_file(body)
    if kind == "@xls_file":
        return _xls_file(body)
    if kind == "@list_csv":
        return _list_csv(body)
    raise ValueError(f"unknown file kind {kind!r}")


def _csv_text(date_field: str, body: bytes) -> tuple[int, set[date]]:
    """S1-T10: a plain CSV file (BSE new bhavcopy); ``date_field`` names its date column."""
    try:
        text = body.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("invalid csv: not text") from None
    return _read_csv(date_field, text)


_OI_TITLE_RE = re.compile(r"Open Interest[^\n]*?as on\s+([A-Za-z]{3})[a-z]*\s+([0-9]{1,2})\s*,\s*([0-9]{4})")
_BAN_RE = re.compile(r"Securities in Ban For Trade Date\s+([0-9]{1,2})-([A-Za-z]{3})[A-Za-z]*-([0-9]{4})")
_MON3 = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _text(body: bytes, what: str) -> str:
    if body.lstrip()[:1] == b"<":
        raise ValueError("not a file: an HTML page")
    try:
        return body.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError(f"invalid {what}: not text") from None


def _day3(d: str, mon: str, y: str) -> date:
    try:
        return date(int(y), _MON3[mon.lower()], int(d))
    except (ValueError, KeyError):
        raise ValueError(f"unreadable date {d}-{mon}-{y}") from None


def _oi_csv(body: bytes) -> tuple[int, set[date]]:
    """S1-T13: participant-wise open interest; the day is in the title line (`as on Dec 04, 2026`, also `Jun 03,2024`);
    rows = the lines after the `Client Type` header."""
    lines = [l for l in _text(body, "participant OI file").splitlines() if l.strip()]
    m = _OI_TITLE_RE.search(lines[0]) if lines else None
    if m is None:
        raise ValueError("invalid participant OI file: no 'as on <Mon DD, YYYY>' title line")
    if len(lines) < 2 or not lines[1].lstrip().lower().startswith("client type"):
        raise ValueError("invalid participant OI file: no 'Client Type' header")
    if len(lines) < 3:
        raise ValueError("invalid participant OI file: no data rows")
    return len(lines) - 2, {_day3(m.group(2), m.group(1), m.group(3))}


def _ban_txt(body: bytes) -> tuple[int, set[date]]:
    """S1-T13: the F&O ban list; first line `Securities in Ban For Trade Date 04-DEC-2026:` (2013: `02-January-2013,`), then
    `<n>,<SYMBOL>`. Zero symbols is a valid file (a day with no ban, not observed live)."""
    lines = _text(body, "ban list").splitlines()
    m = _BAN_RE.search(lines[0]) if lines else None
    if m is None:
        raise ValueError("invalid ban list: no 'Securities in Ban For Trade Date' line")
    return sum(1 for l in lines[1:] if re.match(r"\s*[0-9]+\s*,", l)), {_day3(m.group(1), m.group(2), m.group(3))}


def _snapshot(date_field: str, body: bytes) -> tuple[int, set[date]]:
    """S1-T13: a snapshot csv (today's file, no day): ``date_field`` names a required header column; data rows counted;
    the day set is empty."""
    rd = csv.reader(io.StringIO(_text(body, "csv")))
    head = [h.strip() for h in (next(rd, None) or [])]
    if not head or date_field.strip() not in head:
        raise ValueError(f"invalid csv: no {date_field} column")
    n = sum(1 for r in rd if any(c.strip() for c in r))
    if n == 0:
        raise ValueError("invalid csv: no data rows")
    return n, set()


def _list_csv(body: bytes) -> tuple[int, set[date]]:
    """S1-T21: a dated list file whose rows carry no date (BSE GSM / ASM lists, `..._DDMMYYYY.CSV`): the day is in the URL, so
    the day set is empty and the day check is skipped (``Endpoint.day_in_file``). Text, a non-empty first line (the header),
    rows = the non-empty lines after it; a header-only list is valid. HTML is refused (the BSE site page is told apart
    earlier, by content, as a missing day)."""
    lines = [l for l in _text(body, "list csv").splitlines() if l.strip()]
    if not lines:
        raise ValueError("invalid csv: empty file")
    return len(lines) - 1, set()


IND_CLOSE_MIN_ROWS = 20          # the 2012 files hold about 30 index rows, 2026 about 169; fewer is a truncated or wrong file


def _ind_close(date_field: str, body: bytes) -> tuple[int, set[date]]:
    """S1-T17: the daily all-index close csv (`Index Name,Index Date,...`, dates DD-MM-YYYY); every row must carry a usable
    ``date_field`` day (returned as the day set, the collector compares it to the window day); at least 20 rows."""
    text = _text(body, "csv")
    head = next(csv.reader(io.StringIO(text)), None) or []
    if "Index Name" not in [h.strip() for h in head]:
        raise ValueError("invalid csv: no Index Name column")
    n, days = _read_csv(date_field, text)
    if n < IND_CLOSE_MIN_ROWS:
        raise ValueError(f"invalid csv: {n} index rows, fewer than {IND_CLOSE_MIN_ROWS}")
    return n, days


def _text_file(body: bytes) -> tuple[int, set[date]]:
    """S1-T19: a plain csv/dat text file whose columns are not yet proven (short selling, volatility, price bands, surveillance
    indicator, PE, ...): UTF-8 text, not an HTML page, at least one non-empty line; rows = non-empty lines. It carries no
    checked day (the set is empty): the day is in the URL, and the 404 page is HTML, so a missing day never passes."""
    lines = [l for l in _text(body, "text file").splitlines() if l.strip()]
    if not lines:
        raise ValueError("invalid text file: no lines")
    return len(lines), set()


_XLS_MAGIC = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"PK\x03\x04")       # OLE2 (.xls) and zip (.xlsx saved under an .xls name)
XLS_MIN_BYTES = 512


def _xls_file(body: bytes) -> tuple[int, set[date]]:
    """S1-T19: an Excel file (category turnover, FII derivative stats), checked by its magic bytes and a size floor; the sheet
    is not parsed here. Rows = 1 (one workbook); no day inside (the set is empty)."""
    if not body.startswith(_XLS_MAGIC) or len(body) < XLS_MIN_BYTES:
        raise ValueError("invalid xls: not an Excel file (magic bytes or size)")
    return 1, set()


_NAME_DAY_RE = re.compile(r"(?<![0-9])([0-9]{2})([0-9]{2})([0-9]{2})(?![0-9])")


def _zip_csv_named(body: bytes) -> tuple[int, set[date]]:
    """S1-T10: a zip with one CSV that has no date column (BSE legacy EQ_ISINCODE): the trade day is the DDMMYY of the
    member name; the data rows are counted."""
    try:
        members = safe_unzip(body)
    except UnsafeArchiveError as e:
        raise ValueError(f"invalid zip: {e}") from None
    if len(members) != 1 or not members[0][0].lower().endswith(".csv"):
        raise ValueError(f"invalid zip: expected one .csv member, got {[m[0] for m in members][:3]}")
    m = _NAME_DAY_RE.search(members[0][0])
    try:
        d = date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError:
        d = None
    if d is None:
        raise ValueError(f"invalid zip: no DDMMYY day in the member name {members[0][0]!r}")
    try:
        text = members[0][1].decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("invalid zip: the csv is not text") from None
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 2:
        raise ValueError("invalid csv: no data rows")
    return len(lines) - 1, {d}


def _zip_csv(date_field: str, body: bytes) -> tuple[int, set[date]]:
    try:
        members = safe_unzip(body)
    except UnsafeArchiveError as e:
        raise ValueError(f"invalid zip: {e}") from None
    if len(members) != 1 or not members[0][0].lower().endswith(".csv"):
        raise ValueError(f"invalid zip: expected one .csv member, got {[m[0] for m in members][:3]}")
    try:
        text = members[0][1].decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("invalid zip: the csv is not text") from None
    return _read_csv(date_field, text)


def _read_csv(date_field: str, text: str) -> tuple[int, set[date]]:
    rd = csv.reader(io.StringIO(text))
    head = next(rd, None)
    if not head or date_field not in head:
        raise ValueError(f"invalid csv: no {date_field} column")
    i, days, n = head.index(date_field), set(), 0
    for row in rd:
        if not row:
            continue
        day = parse_day(row[i]) if i < len(row) else None
        if day is None:
            raise ValueError(f"row without a usable {date_field} value")
        days.add(day)
        n += 1
    if n == 0:
        raise ValueError("invalid csv: no data rows")
    return n, days


def _mto(body: bytes) -> tuple[int, set[date]]:
    try:
        lines = body.decode("utf-8").splitlines()
    except UnicodeError:
        raise ValueError("invalid MTO file: not text") from None
    m = next((_TRADE_DATE_RE.search(l) for l in lines[:6] if _TRADE_DATE_RE.search(l)), None)
    day = parse_day(m.group(1)) if m else None
    if day is None:
        raise ValueError("invalid MTO file: no 'Trade Date <DD-MON-YYYY>' line")
    n = sum(1 for l in lines if l.startswith("20,"))
    if n == 0:
        raise ValueError("invalid MTO file: no data rows")
    return n, {day}


def file_rows(kind: str, date_field: str, body: bytes) -> int:
    """Rows read back from stored bytes: 0 for a stored body that is not a file (the 404 page of an empty day)."""
    try:
        return parse_file(kind, date_field, body)[0]
    except ValueError:
        return 0


def weekdays(a: date, b: date) -> list[date]:
    out, d = [], a
    while d <= b:
        if d.weekday() < 5:
            out.append(d)
        d += _ONE_DAY
    return out


# --------------------------------------------------------------------------- the probe of a file endpoint (H6)
def probe_file(ep: Endpoint, browser, *, clock, now_ist: date, store, report: list, hostname, on_block, run_id: str,
               max_requests: int):
    from investos.acquire.base import TransportError
    from investos.backfill.probe import BLOCK_STATUSES, ProbeBlocked, _Probe, _Stop, _TransportStop, _DEFAULT_SOURCE
    from investos.backfill.endpoints import ARCHIVE_ORIGIN, BSE_ORIGIN
    from investos.backfill.bse import is_missing_page

    class FileProbe(_Probe):
        def run(self):
            self.origin = self.api_origin = BSE_ORIGIN if ep.group == "bse" else ARCHIVE_ORIGIN
            last = self.today - _ONE_DAY if ep.end_date is None else min(self.today - _ONE_DAY, ep.end_date)
            days = weekdays(ep.start_date, last)
            if ep.is_snapshot:                          # S1-T13: one request, the file has no day
                days = days[-1:]
            if not days:
                self.reasons.append("no weekday between start_date and the last completed day")
                return self._file_result()
            if ep.is_snapshot:
                try:
                    self._anchor()
                    self._one(days[0])
                    if not self.reasons and not self.max_n:
                        self.reasons.append("the snapshot file was not returned")
                except _Stop as e:
                    self.reasons.append(str(e))
                    self.inconclusive = isinstance(e, _TransportStop) and len(self.reasons) == 1
                return self._file_result()
            picks = [days[0], days[min(len(days) - 1, 10)], days[len(days) // 2], days[-1]]
            spare = [days[min(1, len(days) - 1)], days[-2] if len(days) > 1 else days[-1]]
            tried: list[date] = []
            ok = 0
            try:
                self._anchor()
                for d in picks + spare:
                    if d in tried or (d in spare and ok >= 2):
                        continue
                    tried.append(d)
                    ok += self._one(d)
                if ok < 2 and not self.reasons:
                    self.reasons.append(f"only {ok} of {len(tried)} sampled days returned a file")
            except _Stop as e:
                self.reasons.append(str(e))
                self.inconclusive = isinstance(e, _TransportStop) and len(self.reasons) == 1
            return self._file_result()

        def _one(self, d: date) -> int:
            if self.n >= self.limit:
                raise _Stop(f"request limit {self.limit} reached")
            url = build_url(ep, self.origin, d, d)
            self.n += 1
            pace = getattr(browser, "pace", None)
            if pace is not None:
                pace(url)
            try:
                resp = browser.fetch(url)
            except TransportError as te:
                resp = self._refresh_and_retry(url, te)
            if resp.status in BLOCK_STATUSES:
                if on_block is not None:
                    on_block(url, resp.status)
                raise ProbeBlocked(url, resp.status)
            key = f"{ep.endpoint_id}/{self.probe_id}/{self.n}"
            if resp.status == 404:
                self.req_lines.append(f"- `{key}` {d} http 404 (no file, not stored)")
                return 0
            if not 200 <= resp.status <= 299:
                self.req_lines.append(f"- `{key}` {d} http {resp.status} (not stored)")
                raise _Stop(f"http {resp.status} for {d}")
            body = bytes(resp.body)
            if ep.group == "bse" and resp.status == 200 and is_missing_page(body):      # S1-T10: BSE's page for a missing file
                self.req_lines.append(f"- `{key}` {d} no file (site page, not stored)")
                return 0
            try:
                n, days_in = parse_file(ep.rows_path, ep.date_field, body)
            except ValueError as e:
                self.req_lines.append(f"- `{key}` {d} {e}")
                raise _Stop(f"{d}: {e}") from None
            if ep.day_in_file and days_in != {d}:
                self.req_lines.append(f"- `{key}` {d} dates in file {sorted(days_in)}")
                raise _Stop(f"{d}: the file carries {sorted(x.isoformat() for x in days_in)}")
            self.store.store(_DEFAULT_SOURCE, body, url=url, source_version="backfill-v1", logical_key=key,
                             run_id=self.run_id, fetched_at=self.clock(), access_mode="real_browser",
                             request_headers=resp.request_headers, final_url=resp.final_url or url,
                             fetch_host=self.hostname())
            self.req_lines.append(f"- `{key}` {d} rows {n}")
            self.max_n = max(self.max_n, n)
            return 1

        def _file_result(self):
            return self._result("", None, "", earliest=ep.start_date, tod="", window=1, rpd=None, cap=None, under=False)

    p = FileProbe(ep, browser, clock=clock, now_ist=now_ist, store=store, report=report, symbols=None,
                  hostname=hostname, on_block=on_block, run_id=run_id, max_requests=max_requests)
    p.rows_path, p.date_field, p.incl = ep.rows_path, ep.date_field, None
    try:
        res = p.run()
    finally:
        report.extend([f"## {ep.endpoint_id}", "", f"- page: {anchor_full(ep)}", f"- requests: {p.n}"])
    from investos.backfill.probe import _result_lines
    report.extend(_result_lines(res, p))
    return res

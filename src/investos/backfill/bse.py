"""The BSE group of the backfill (spec collect_backfill, addendum "S1-T10 groups and BSE").

Pure helpers and the probe of the day-keyed announcements endpoint. Evidence for every shape: reports/S1-T10/PROBE_BSE.md.
BSE answers a missing bhavcopy file with HTTP 200 and its own site page (the page shell, 16612 bytes on 5 Dec 2026), so a
missing day is told by content."""
from __future__ import annotations

from datetime import date, timedelta

from investos.backfill.endpoints import BSE_ORIGIN, Endpoint, build_url, anchor_full

__all__ = ["is_missing_page", "calendar_days", "probe_daily_json", "SHELL_MARKER"]

SHELL_MARKER = b"LIVE Stock/Share Market"
_ONE_DAY = timedelta(days=1)


def is_missing_page(body: bytes) -> bool:
    """True for the BSE site page that stands in for a file that does not exist (an HTML page with the site title)."""
    head = bytes(body[:4096])
    return head.lstrip()[:1] == b"<" and SHELL_MARKER in head


def calendar_days(a: date, b: date) -> list[date]:
    out, d = [], a
    while d <= b:
        out.append(d)
        d += _ONE_DAY
    return out


def probe_daily_json(ep: Endpoint, browser, *, clock, now_ist: date, store, report: list, hostname, on_block, run_id: str,
                     max_requests: int):
    """Probe of the paged one-day announcements endpoint (BSE). Samples up to 6 calendar days (first, the 11th, the middle,
    the last completed day, two spares): ``confirmed`` when at least 2 returned a JSON row list, a row total and rows that
    all carry the sampled day in the date field; any other shape is ``needs_review``. Only page 1 is requested."""
    from investos.acquire.base import TransportError
    from investos.backfill.collector import rows_of, total_of
    from investos.backfill.endpoints import parse_day
    from investos.backfill.probe import BLOCK_STATUSES, ProbeBlocked, _Probe, _Stop, _TransportStop, _DEFAULT_SOURCE

    class DailyProbe(_Probe):
        def run(self):
            self.origin = self.api_origin = BSE_ORIGIN
            last = self.today - _ONE_DAY if ep.end_date is None else min(self.today - _ONE_DAY, ep.end_date)
            days = calendar_days(ep.start_date, last)
            if not days:
                self.reasons.append("no day between start_date and the last completed day")
                return self._daily_result()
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
                    self.reasons.append(f"only {ok} of {len(tried)} sampled days returned announcements with a row total")
            except _Stop as e:
                self.reasons.append(str(e))
                self.inconclusive = isinstance(e, _TransportStop) and len(self.reasons) == 1
            return self._daily_result()

        def _one(self, d: date) -> int:
            if self.n >= self.limit:
                raise _Stop(f"request limit {self.limit} reached")
            url = build_url(ep, self.origin, d, d, page=1)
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
            if not 200 <= resp.status <= 299:
                self.req_lines.append(f"- `{key}` {d} http {resp.status} (not stored)")
                raise _Stop(f"http {resp.status} for {d}")
            body = bytes(resp.body)
            try:
                rows = rows_of(body, ep.rows_path)
                total = total_of(body, ep.total_path) if rows else 0
            except ValueError as e:
                self.req_lines.append(f"- `{key}` {d} {e}")
                raise _Stop(f"{d}: {e}") from None
            for row in rows:
                got = parse_day(row.get(ep.date_field)) if isinstance(row, dict) else None
                if got != d:
                    self.req_lines.append(f"- `{key}` {d} row dated {got}")
                    raise _Stop(f"{d}: a row carries {got} in {ep.date_field}")
            if total < len(rows):
                raise _Stop(f"{d}: row total {total} is below the {len(rows)} rows of page 1")
            self.store.store(_DEFAULT_SOURCE, body, url=url, source_version="backfill-v1", logical_key=key,
                             run_id=self.run_id, fetched_at=self.clock(), access_mode="real_browser",
                             request_headers=resp.request_headers, final_url=resp.final_url or url,
                             fetch_host=self.hostname())
            self.req_lines.append(f"- `{key}` {d} total {total} rows on page 1 {len(rows)}")
            self.max_n = max(self.max_n, total)
            return 1 if total else 0

        def _daily_result(self):
            return self._result("", None, "", earliest=ep.start_date, tod="all", window=1, rpd=None, cap=None, under=False)

    p = DailyProbe(ep, browser, clock=clock, now_ist=now_ist, store=store, report=report, symbols=None,
                   hostname=hostname, on_block=on_block, run_id=run_id, max_requests=max_requests)
    p.rows_path, p.date_field, p.incl = ep.rows_path, ep.date_field, True
    try:
        res = p.run()
    finally:
        report.extend([f"## {ep.endpoint_id}", "", f"- page: {anchor_full(ep)}", f"- requests: {p.n}"])
    from investos.backfill.probe import _result_lines
    report.extend(_result_lines(res, p))
    return res

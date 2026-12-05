"""Fix 5 Dec 2026 (Orchestrator): niftyindices answered nothing to an in-page fetch made right after the anchor
navigation was *committed* (live Mac run: every request timed out), while a page that had finished loading answered
at once (built-in browser). The niftyindices transport waits for the page's "load" event and a short settle, as a
person's page view does, before its first request. Every other transport keeps "commit" and no settle."""
from __future__ import annotations

import json

from test_collect_niftyindices_browser import CINFO, HURL, Rig  # noqa: F401  (same fake Playwright rig)


def _goto_kw(rig):
    return [kw for (_url, kw) in rig.w.gotos]


def test_nifty_anchor_waits_for_load_then_settles(tmp_path):
    rig = Rig(tmp_path)
    rig.w.handler = lambda url, arg: __import__("_browser_helpers").page_result(b"[]", url=url,
                                                                              headers={"Content-Type": "text/html"})
    with rig.nifty() as t:
        t.post_json(HURL, json.dumps({"cinfo": CINFO}, separators=(",", ":")))
    kws = _goto_kw(rig)
    assert kws and kws[0].get("wait_until") == "load"
    from investos.acquire import niftyindices
    assert niftyindices.ANCHOR_SETTLE_S >= 2.0
    assert any(abs(s - niftyindices.ANCHOR_SETTLE_S) < 1e-9 for s in rig.e.sleeper.sleeps), rig.e.sleeper.sleeps


def test_other_transports_keep_commit_and_no_settle(tmp_path):
    rig = Rig(tmp_path)
    rig.w.handler = lambda url, arg: __import__("_browser_helpers").page_result(b"[]", url=url,
                                                                              headers={"Content-Type": "text/html"})
    with rig.plain() as t:
        t.post_json(HURL, json.dumps({"cinfo": CINFO}, separators=(",", ":")))
    kws = _goto_kw(rig)
    assert kws and kws[0].get("wait_until") == "commit"
    from investos.acquire import niftyindices
    assert not any(abs(s - niftyindices.ANCHOR_SETTLE_S) < 1e-9 for s in rig.e.sleeper.sleeps)

"""Shared fixtures for S0-T3 (manifest writer) tests. No investos imports at module level,
so every test fails individually (not at collection) while investos.acquire.manifest is absent."""
from __future__ import annotations

import pytest


@pytest.fixture
def roots(tmp_path):
    """(raw_root, manifests_root), both existing and empty."""
    raw = tmp_path / "raw"
    man = tmp_path / "manifests"
    raw.mkdir()
    man.mkdir()
    return raw, man


@pytest.fixture
def mk(roots):
    """Factory: mk() -> ManifestStore on the default roots; mk(base=Path) -> fresh store on base/raw, base/manifests."""
    def _mk(base=None, clock=None):
        from investos.acquire.manifest import ManifestStore
        if base is None:
            raw, man = roots
        else:
            raw, man = base / "raw", base / "manifests"
            raw.mkdir(parents=True, exist_ok=True)
            man.mkdir(parents=True, exist_ok=True)
        return ManifestStore(raw, man, clock=clock) if clock else ManifestStore(raw, man)
    return _mk


# ------------------------------------------------------------------ S1-T8F F7: a hang fails instead of freezing the suite
class BackfillTestTimeout(BaseException):
    """Raised by SIGALRM; a BaseException so no `except Exception` or `except OSError` in the code under test eats it."""


@pytest.fixture(autouse=True)
def _backfill_hang_guard(request):
    import signal
    mod = getattr(request.node, "module", None)
    if mod is None or not mod.__name__.startswith("test_backfill") or not hasattr(signal, "SIGALRM"):
        yield
        return

    def on_alarm(signum, frame):
        raise BackfillTestTimeout("backfill test ran longer than 60 s (a hang?)")

    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(60)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)

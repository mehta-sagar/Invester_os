"""Evening window 18:00-08:00 (Sagar, 29 Nov 2026): a window may cross midnight; the hours after midnight belong to
the previous evening's night (one budget per night); the market-hours check still refuses any overlap with
08:30-16:30. Ramp 4000 -> 8000 -> 16000."""
from datetime import datetime, timedelta, timezone

import pytest

from _backfill_helpers import BfEnv  # noqa: F401  (fixture style)
from test_backfill_fix_round import load_with

IST = timezone(timedelta(hours=5, minutes=30))


def cfg_win(tmp_path, ws="18:00", we="08:00", ramp="[4000, 8000, 16000]"):
    return load_with(tmp_path, f'[backfill]\nwindow_start = "{ws}"\nwindow_end = "{we}"\nramp = {ramp}\n')


@pytest.mark.parametrize("hh,mm,open_", [(18, 0, True), (23, 59, True), (0, 0, True), (3, 0, True), (7, 59, True),
                                         (8, 0, False), (12, 0, False), (17, 59, False)])
def test_EW1_a_window_crossing_midnight_is_open_on_both_sides_of_midnight(tmp_path, hh, mm, open_):
    from investos.backfill.runner import window_open
    c = cfg_win(tmp_path)
    assert window_open(c, datetime(2026, 11, 30, hh, mm, tzinfo=IST)) is open_


def test_EW1_a_same_day_window_is_unchanged(tmp_path):
    from investos.backfill.runner import window_open
    c = cfg_win(tmp_path, "00:30", "06:30")
    assert window_open(c, datetime(2026, 11, 30, 1, 0, tzinfo=IST))
    assert not window_open(c, datetime(2026, 11, 30, 7, 0, tzinfo=IST))
    assert not window_open(c, datetime(2026, 11, 30, 23, 0, tzinfo=IST))


@pytest.mark.parametrize("hh,night", [(18, "2026-11-30"), (23, "2026-11-30"), (2, "2026-11-29"), (7, "2026-11-29"),
                                      (12, "2026-11-30")])
def test_EW2_hours_after_midnight_belong_to_the_previous_evening_night(tmp_path, hh, night):
    from investos.backfill.runner import night_of
    c = cfg_win(tmp_path)
    assert night_of(c, datetime(2026, 11, 30, hh, 0, tzinfo=IST)) == night


def test_EW2_same_day_window_night_is_the_calendar_date(tmp_path):
    from investos.backfill.runner import night_of
    c = cfg_win(tmp_path, "00:30", "06:30")
    assert night_of(c, datetime(2026, 11, 30, 2, 0, tzinfo=IST)) == "2026-11-30"


@pytest.mark.planted
@pytest.mark.parametrize("ws,we", [("15:00", "09:00"), ("18:00", "09:00"), ("16:00", "02:00"), ("20:00", "08:31")])
def test_EW3_a_crossing_window_that_touches_08_30_to_16_30_is_refused(tmp_path, ws, we):
    from investos.core.config import ConfigError
    with pytest.raises(ConfigError, match="(?i)market"):
        cfg_win(tmp_path, ws, we)


@pytest.mark.parametrize("ws,we", [("18:00", "08:00"), ("16:30", "08:30"), ("22:00", "06:00")])
def test_EW3_crossing_windows_outside_market_hours_load(tmp_path, ws, we):
    b = cfg_win(tmp_path, ws, we).backfill
    assert (b.window_start, b.window_end) == (ws, we)


def test_EW4_three_step_ramp_loads(tmp_path):
    assert tuple(cfg_win(tmp_path).backfill.ramp) == (4000, 8000, 16000)


def test_EW5_the_runner_and_status_use_night_of(tmp_path):
    import inspect
    from investos.backfill import runner, status
    assert "night_of(" in inspect.getsource(runner._Run.__init__)
    assert "night_of(" in inspect.getsource(status.build_status)

"""12-hour clock formatting."""

from __future__ import annotations

from datetime import datetime

from gitesh.clock import CLOCK_WIDTH, clock_text


def test_clock_text() -> None:
    assert clock_text(datetime(2026, 1, 1, 0, 5)) == "12:05 am"
    assert clock_text(datetime(2026, 1, 1, 9, 30)) == "9:30 am"
    assert clock_text(datetime(2026, 1, 1, 12, 0)) == "12:00 pm"
    assert clock_text(datetime(2026, 1, 1, 15, 55, 7), seconds=True) == "3:55:07 pm"
    assert len(clock_text(datetime(2026, 1, 1, 12, 0))) == CLOCK_WIDTH

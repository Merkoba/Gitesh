"""12-hour clock formatting (3:05 pm) shared by every time shown in the app.

Done by hand instead of strftime's %I / %p: %p is empty in many locales and
%I pads the hour with a zero.
"""

from __future__ import annotations

from datetime import datetime

# Width of the longest clock_text() without seconds ("12:00 pm"), for aligned columns.
CLOCK_WIDTH = 8


def clock_text(moment: datetime, seconds: bool = False) -> str:
    """The time of day on a 12-hour clock, like "3:05 pm" or "3:05:09 pm"."""
    hour = moment.hour % 12 or 12
    suffix = "am" if moment.hour < 12 else "pm"
    rest = f":{moment.second:02d}" if seconds else ""
    return f"{hour}:{moment.minute:02d}{rest} {suffix}"

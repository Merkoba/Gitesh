"""Small reusable widgets' Tk-free helpers (gitesh/widgets/common.py)."""

from __future__ import annotations

from gitesh.widgets.common import TOOLTIP_GAP, TOOLTIP_MARGIN, tooltip_position

SCREEN = (1920, 1080)


def test_tooltip_position_below() -> None:
    assert tooltip_position(100, 200, 220, (300, 40), SCREEN) == (
        100,
        220 + TOOLTIP_GAP,
    )


def test_tooltip_position_above_near_bottom() -> None:
    """No room under the anchor: the tooltip goes above it, not over it."""
    x, y = tooltip_position(100, 1040, 1060, (300, 40), SCREEN)
    assert (x, y) == (100, 1040 - TOOLTIP_GAP - 40)


def test_tooltip_position_shifted_from_right_edge() -> None:
    x, _y = tooltip_position(1800, 200, 220, (300, 40), SCREEN)
    assert x == 1920 - TOOLTIP_MARGIN - 300


def test_tooltip_position_stays_on_screen() -> None:
    """Too tall for either side, or wider than the screen: pinned to the top left."""
    assert tooltip_position(50, 10, 1070, (2000, 600), SCREEN) == (
        TOOLTIP_MARGIN,
        TOOLTIP_MARGIN,
    )

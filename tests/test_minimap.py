"""Minimap drag math and line silhouettes (gitesh/widgets/minimap.py)."""

from __future__ import annotations

from gitesh.widgets.minimap import drag_fraction, line_shape


def test_drag_fraction_inside() -> None:
    assert drag_fraction(50, 200, 0.25) == (0.25, False)


def test_drag_fraction_clamps_top() -> None:
    assert drag_fraction(-30, 200, 0.25) == (0.0, False)


def test_drag_fraction_pinned_at_bottom() -> None:
    # Dragging past the end pins the rectangle and asks for the very end of the text.
    assert drag_fraction(190, 200, 0.25) == (0.75, True)
    assert drag_fraction(150, 200, 0.25) == (0.75, True)


def test_drag_fraction_short_document() -> None:
    # The whole document fits: the rectangle can't move and the view stays at the end.
    assert drag_fraction(20, 200, 1.0) == (0.0, True)


def test_line_shape() -> None:
    assert line_shape("") == (0, 0)
    assert line_shape("    x = 1  ") == (4, 9)
    assert line_shape("\tif a:") == (4, 9)

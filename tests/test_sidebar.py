"""Tests for the sidebar's drag-to-reorder math."""

from __future__ import annotations

import pytest

from gitesh.widgets.sidebar import (
    CARD_GAP,
    SCROLL_EDGE,
    drop_slot,
    edge_scroll_step,
    slot_line,
    slot_offset,
)

# Three cards of 100px with the usual gap between them.
SPANS = [(10, 110), (120, 220), (230, 330)]


@pytest.mark.parametrize(
    ("y", "slot"),
    [(-50, 0), (59, 0), (61, 1), (169, 1), (171, 2), (281, 3), (900, 3)],
)
def test_drop_slot_switches_at_the_middle_of_a_card(y: int, slot: int) -> None:
    assert drop_slot(SPANS, y) == slot


def test_drop_slot_without_cards() -> None:
    assert drop_slot([], 40) == 0


@pytest.mark.parametrize(
    ("index", "slot", "offset"),
    [
        # The slots around the card itself keep it in place.
        (1, 1, 0),
        (1, 2, 0),
        (1, 0, -1),
        (1, 3, 1),
        (0, 3, 2),
        (2, 0, -2),
        (0, 2, 1),
    ],
)
def test_slot_offset(index: int, slot: int, offset: int) -> None:
    assert slot_offset(index, slot) == offset


def test_slot_line_sits_in_the_gaps() -> None:
    assert slot_line(SPANS, 0) == 10 - CARD_GAP // 2
    assert slot_line(SPANS, 1) == 115
    assert slot_line(SPANS, 2) == 225
    assert slot_line(SPANS, 3) == 330 + CARD_GAP // 2
    assert slot_line([], 0) == 0


def test_edge_scroll_step_only_near_the_edges() -> None:
    assert edge_scroll_step(SCROLL_EDGE - 1, 400) == -1
    assert edge_scroll_step(-20, 400) == -1
    assert edge_scroll_step(200, 400) == 0
    assert edge_scroll_step(400 - SCROLL_EDGE + 1, 400) == 1
    assert edge_scroll_step(500, 400) == 1

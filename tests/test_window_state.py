"""Remembered window layout and collapsed cards (gitesh/window_state.py)."""

from __future__ import annotations

from pathlib import Path

from gitesh.window_state import (
    WindowState,
    load_window_state,
    parse_geometry,
    save_window_state,
    update_collapsed,
)


def test_update_collapsed_adds_and_removes() -> None:
    assert update_collapsed([], {"/a": True}) == ["/a"]
    assert update_collapsed(["/a", "/b"], {"/a": False}) == ["/b"]
    assert update_collapsed(["/a"], {"/a": True}) == ["/a"]
    assert update_collapsed(["/a"], {"/b": False}) == ["/a"]


def test_update_collapsed_keeps_repos_not_in_the_changes() -> None:
    # Expand all only touches the listed repos: others (e.g. not loaded) are kept.
    assert update_collapsed(["/gone", "/a"], {"/a": False, "/b": False}) == ["/gone"]
    collapsed = update_collapsed(["/gone"], {"/a": True, "/b": True})
    assert collapsed == ["/gone", "/a", "/b"]


def test_window_state_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "window.json"

    state = WindowState(
        width=800,
        height=600,
        x=10,
        y=-20,
        maximized=True,
        sidebar_width=300,
        collapsed=["/a", "/b"],
        wrap=True,
    )

    save_window_state(state, path)
    assert load_window_state(path) == state


def test_load_window_state_ignores_bad_values(tmp_path: Path) -> None:
    path = tmp_path / "window.json"
    path.write_text(
        '{"width": -5, "maximized": "yes", "collapsed": ["/a", 3], "wrap": "yes"}'
    )

    state = load_window_state(path)
    assert state.width == WindowState().width
    assert state.maximized is False
    assert state.collapsed == ["/a"]
    assert state.wrap is False
    assert load_window_state(tmp_path / "missing.json") == WindowState()


def test_parse_geometry() -> None:
    assert parse_geometry("800x600+10+-20") == (800, 600, 10, -20)
    assert parse_geometry("bad") is None

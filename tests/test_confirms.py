"""Confirmation presets: texts that depend on the repository state."""

from __future__ import annotations

from gitesh import confirms


def test_push_with_upstream() -> None:
    spec = confirms.push("gitesh", "main", 3, "origin/main")
    assert spec.message == "Push gitesh?"
    assert spec.detail == "3 commits on main will be pushed to origin/main."
    assert not spec.danger


def test_push_single_commit() -> None:
    assert "1 commit on" in confirms.push("r", "dev", 1, "origin/dev").detail


def test_push_without_upstream() -> None:
    assert "no upstream yet" in confirms.push("r", "dev", 0, None).detail

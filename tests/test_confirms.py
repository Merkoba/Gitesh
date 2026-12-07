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


def test_create_tag_has_name_input() -> None:
    spec = confirms.create_tag("gitesh", 0)
    assert spec.input_placeholder == "Commit count"
    assert "pushed first" not in spec.detail


def test_create_tag_with_unpushed_commits() -> None:
    assert (
        "2 unpushed commits will be pushed first." in confirms.create_tag("r", 2).detail
    )

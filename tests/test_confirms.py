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
    spec = confirms.push("r", "dev", 2, None)
    assert "no upstream yet" in spec.detail
    assert spec.confirm_text == "Push"


def test_new_branch_without_commits_is_published() -> None:
    spec = confirms.push("r", "dev", 0, None)
    assert spec.message == "Publish r?"
    assert spec.confirm_text == "Publish"


def test_create_tag_has_name_input() -> None:
    spec = confirms.create_tag("gitesh", 0)
    assert spec.input_placeholder == "Commit count"
    assert "pushed first" not in spec.detail


def test_create_tag_with_unpushed_commits() -> None:
    assert (
        "2 unpushed commits will be pushed first." in confirms.create_tag("r", 2).detail
    )


def test_discard_all_counts_files() -> None:
    spec = confirms.discard_all("r", 3, 1)
    assert "changes in 3 files" in spec.detail
    assert "1 untracked file will be deleted" in spec.detail
    assert "untracked" not in confirms.discard_all("r", 1, 0).detail

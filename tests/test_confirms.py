"""Confirmation presets: texts that depend on the repository state."""

from __future__ import annotations

from gitesh import confirms
from gitesh.git import BranchDeleteInfo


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


def test_delete_branch_without_lost_commits_is_a_plain_confirm() -> None:
    info = BranchDeleteInfo(
        sha="abc", upstream="origin/old", published_as="origin/old", unique_count=0
    )

    spec = confirms.delete_branch("r", "old", info)
    assert spec.danger
    assert spec.input_placeholder is None
    assert "origin/old is not deleted" in spec.detail

    # Tracking a local branch (or a deleted remote one) says nothing about the remote.
    local = BranchDeleteInfo(
        sha="abc", upstream="main", published_as=None, unique_count=0
    )
    assert "is not deleted" not in confirms.delete_branch("r", "old", local).detail


def test_delete_branch_with_lost_commits_must_be_typed() -> None:
    commits = [f"abc{n}  Commit {n}" for n in range(5)]
    info = BranchDeleteInfo(
        sha="abc",
        upstream=None,
        published_as=None,
        unique_count=7,
        unique_commits=commits,
    )
    spec = confirms.delete_branch("r", "work", info)
    assert spec.message == "Delete branch work and lose 7 commits?"
    assert spec.input_placeholder == "work"
    assert "abc4  Commit 4" in spec.detail
    assert "…and 2 more" in spec.detail


def test_rename_branch_prefills_the_name() -> None:
    spec = confirms.rename_branch("r", "dev", "origin/dev")
    assert spec.input_value == "dev"
    assert "origin/dev" in spec.detail
    assert "origin" not in confirms.rename_branch("r", "dev", None).detail


def test_remote_url_prefills_the_current_url() -> None:
    spec = confirms.remote_url("r", "origin", "git@host:me/old.git", True)
    assert spec.input_value == "git@host:me/old.git"
    assert "origin" in spec.message

    # Without a remote there is nothing to prefill: the URL adds one.
    added = confirms.remote_url("r", "origin", "", False)
    assert added.input_value == ""
    assert added.confirm_text == "Add remote"

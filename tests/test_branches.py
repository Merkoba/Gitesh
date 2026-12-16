"""The branch picker's rows and branch name checks (gitesh/branches.py)."""

from __future__ import annotations

import pytest

from gitesh.branches import (
    PickerRow,
    branch_name_problem,
    can_delete,
    ahead_count,
    can_merge,
    can_push,
    can_rename,
    default_selection,
    picker_rows,
    primary_action,
    row_detail,
)
from gitesh.git import Branch, BranchList

INFO = BranchList(
    branches=[
        Branch("main", current=True, upstream="origin/main", timestamp=50),
        Branch("old", timestamp=10),
        Branch(
            "feature",
            upstream="origin/feature",
            track="ahead 2, behind 1",
            timestamp=20,
        ),
        Branch("origin/main", remote=True, timestamp=50),
        Branch("origin/feature", remote=True, timestamp=20),
        Branch("origin/review", remote=True, timestamp=40),
    ],
    recent=["main", "old"],
)


def names(rows: list[PickerRow]) -> list[tuple[str, str]]:
    return [(row.kind, row.name) for row in rows]


def test_rows_order_current_recent_then_remote_only() -> None:
    # Recent checkouts beat newer commits; remotes with a local branch are left out.
    assert names(picker_rows(INFO, "")) == [
        ("local", "main"),
        ("local", "old"),
        ("local", "feature"),
        ("remote", "origin/review"),
    ]


def test_filter_ignores_case_and_offers_create() -> None:
    assert names(picker_rows(INFO, "FEAT")) == [
        ("local", "feature"),
        ("create", "FEAT"),
    ]

    assert names(picker_rows(INFO, "  new-thing ")) == [("create", "new-thing")]


def test_no_create_row_for_existing_names() -> None:
    assert names(picker_rows(INFO, "main")) == [("local", "main")]

    # "review" exists on the remote: picking that row checks it out instead.
    assert names(picker_rows(INFO, "review")) == [("remote", "origin/review")]
    assert names(picker_rows(INFO, "origin/review")) == [("remote", "origin/review")]


def test_create_row_reports_bad_names() -> None:
    row = picker_rows(INFO, "bad name")[-1]
    assert row.kind == "create"
    assert row.problem is not None
    assert primary_action(row) is None


@pytest.mark.parametrize(
    "name",
    [
        "-x",
        "HEAD",
        "@",
        "a b",
        "a..b",
        "a~1",
        "a^",
        "a:b",
        "a?",
        "a*",
        "a[",
        "a\\b",
        "a@{1}",
        "a//b",
        "/a",
        "a/",
        "a.",
        ".a",
        "x/.a",
        "a.lock",
        "x.lock/y",
        "a\tb",
    ],
)
def test_invalid_branch_names(name: str) -> None:
    assert branch_name_problem(name) is not None


@pytest.mark.parametrize(
    "name", ["main", "feature/x", "v1.2", "fix-#12", "a@b", "ünïcode"]
)
def test_valid_branch_names(name: str) -> None:
    assert branch_name_problem(name) is None


def test_default_selection_skips_the_current_branch() -> None:
    assert default_selection(picker_rows(INFO, "")) == 1

    # Filtered down to the current branch: the create row after it is selected.
    assert default_selection(picker_rows(INFO, "ma")) == 1

    assert default_selection(picker_rows(INFO, "main")) == 0
    assert default_selection([]) is None


def test_actions_per_row() -> None:
    current, old, _feature, review = picker_rows(INFO, "")
    assert primary_action(current) is None
    assert (can_rename(current), can_delete(current)) == (True, False)
    assert primary_action(old) == "switch"
    assert (can_rename(old), can_delete(old)) == (True, True)
    assert primary_action(review) == "switch"
    assert (can_rename(review), can_delete(review)) == (False, False)

    # Any local branch can be sent to the merge preview, remote-only ones can't.
    assert (can_merge(current), can_merge(old), can_merge(review)) == (
        True,
        True,
        False,
    )

    assert not can_merge(None)
    assert primary_action(PickerRow("create", "new")) == "create"
    assert primary_action(None) is None


def test_row_details() -> None:
    rows = {row.name: row for row in picker_rows(INFO, "")}
    assert row_detail(rows["feature"]) == "↑2 ↓1"
    assert row_detail(rows["old"]) == "not published"
    assert row_detail(rows["main"]) == "current"
    gone = PickerRow(
        "local", "x", Branch("x", upstream="origin/x", track="gone", date="2 days ago")
    )
    assert row_detail(gone) == "deleted on the remote · 2 days ago"


def test_published_as_needs_a_remote_upstream_that_still_exists() -> None:
    assert (
        Branch("a", upstream="origin/a", upstream_remote="origin").published_as()
        == "origin/a"
    )
    assert Branch("a", upstream="main", upstream_remote=".").published_as() is None
    gone = Branch("a", upstream="origin/a", upstream_remote="origin", track="gone")
    assert gone.published_as() is None
    assert Branch("a").published_as() is None


def test_default_selection_prefers_the_asked_branch() -> None:
    rows = picker_rows(INFO, "")
    assert default_selection(rows, "feature") == 2
    assert default_selection(rows, "main") == 0

    # Not listed (or only a remote of that name): the usual row.
    assert default_selection(rows, "gone") == 1
    assert default_selection(rows, "origin/review") == 1


def push_row(**fields: object) -> PickerRow:
    """A local row for a branch tracking origin/topic, changed by fields."""
    branch = Branch("topic", upstream="origin/topic", upstream_remote="origin")

    for name, value in fields.items():
        setattr(branch, name, value)

    return PickerRow("local", branch.name, branch)


def test_can_push_needs_something_to_upload() -> None:
    assert not can_push(push_row())
    assert not can_push(push_row(track="behind 2"))
    assert can_push(push_row(track="ahead 1"))
    assert can_push(push_row(track="ahead 2, behind 1"))

    # Never published, deleted on the remote, or tracking a local branch.
    assert can_push(push_row(upstream=None, upstream_remote=""))
    assert can_push(push_row(track="gone"))
    assert can_push(push_row(upstream="main", upstream_remote="."))
    assert not can_push(
        PickerRow("remote", "origin/x", Branch("origin/x", remote=True))
    )
    assert not can_push(PickerRow("create", "new"))
    assert not can_push(None)


def test_ahead_count() -> None:
    assert ahead_count(Branch("a", track="ahead 12, behind 1")) == 12
    assert ahead_count(Branch("a", track="behind 3")) == 0
    assert ahead_count(Branch("a", track="gone")) == 0

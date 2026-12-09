"""The repo card's main button: Commit while there are changes, then Push (gitesh/widgets/repo_card.py)."""

from __future__ import annotations

from gitesh.git import FileChange, RepoStatus
from gitesh.widgets.repo_card import PrimaryButton, can_push, primary_button

CHANGE = FileChange("a.py", "M")


def status(**fields: object) -> RepoStatus:
    """A pushable status (branch with a remote), changed by fields."""
    base = RepoStatus(branch="main", upstream="origin/main", has_remote=True)

    for name, value in fields.items():
        setattr(base, name, value)

    return base


def test_changes_mean_commit_even_with_commits_to_push() -> None:
    # The accident this prevents: typing a message, clicking, and pushing instead.
    expected = PrimaryButton("Commit", "commit")
    assert primary_button(status(files=[CHANGE], ahead=2), False) == expected


def test_clean_tree_pushes() -> None:
    assert primary_button(status(ahead=2), False) == PrimaryButton("Push (2)", "push")


def test_nothing_to_do_is_disabled() -> None:
    assert primary_button(status(), False) == PrimaryButton("Push", None)
    assert primary_button(status(ahead=1, has_remote=False), False).action is None
    assert primary_button(status(ahead=1, branch="(detached)"), False).action is None


def test_new_branch_without_commits_can_be_published() -> None:
    # Made from a commit the remote already has: nothing ahead, but it isn't on the remote yet.
    new_branch = status(upstream=None)
    assert primary_button(new_branch, False) == PrimaryButton("Publish", "push")
    assert primary_button(new_branch, True) == PrimaryButton("Publish", None)
    assert primary_button(status(upstream=None, has_remote=False), False).action is None
    assert primary_button(status(upstream=None, has_head=False), False).action is None


def test_busy_and_errors_disable_it() -> None:
    # Busy keeps the label (no jumping text), only the action goes.
    assert primary_button(status(ahead=2), True) == PrimaryButton("Push (2)", None)
    assert primary_button(status(files=[CHANGE]), True) == PrimaryButton("Commit", None)

    assert primary_button(status(error="Folder not found"), False).action is None
    assert primary_button(None, False).action is None


def test_can_push_needs_a_remote_and_a_branch() -> None:
    # Ctrl+Enter pushes after its commit only when this holds (with or without commits ahead yet).
    assert can_push(status())
    assert not can_push(status(has_remote=False))
    assert not can_push(status(branch="(detached)"))
    assert not can_push(status(error="Folder not found"))
    assert not can_push(None)

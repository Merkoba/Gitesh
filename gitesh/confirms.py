"""Confirmation presets. Each function returns a ConfirmSpec for ask_confirm()."""

from __future__ import annotations

from gitesh.text import plural
from gitesh.widgets.dialogs import ConfirmSpec

UNDO_HINT = "You can undo this from the notification, or later from the ⋯ menu of the repository (until Gitesh is closed)."


def discard_file(path: str, untracked: bool) -> ConfirmSpec:
    """Discarding the changes of a single file."""

    effect = (
        "This file is untracked, so it will be deleted."
        if untracked
        else "Its uncommitted changes will be lost."
    )

    return ConfirmSpec(
        title="Discard changes",
        message=f"Discard changes to {path}?",
        detail=f"{effect}\n\n{UNDO_HINT}",
        confirm_text="Discard",
        danger=True,
    )


def discard_all(repo_name: str, count: int, untracked: int) -> ConfirmSpec:
    """Discarding every change of a repository."""
    files = plural(count, "file")

    extra = (
        f"\n{plural(untracked, 'untracked file')} will be deleted." if untracked else ""
    )

    return ConfirmSpec(
        title="Discard all changes",
        message=f"Discard all changes in {repo_name}?",
        detail=f"Uncommitted changes in {files} will be lost.{extra}\n\n{UNDO_HINT}",
        confirm_text="Discard all",
        danger=True,
    )


def push(repo_name: str, branch: str, ahead: int, upstream: str | None) -> ConfirmSpec:
    """Pushing the current branch (only when the confirm_push setting is on)."""
    commits = "1 commit" if ahead == 1 else f"{ahead} commits"

    # A new branch with nothing of its own to push is only published.
    verb = "Publish" if upstream is None and ahead == 0 else "Push"

    if upstream is None:
        detail = f"{branch} has no upstream yet: it is pushed to the remote and set to track it."
    else:
        detail = f"{commits} on {branch} will be pushed to {upstream}."

    return ConfirmSpec(
        title=verb,
        message=f"{verb} {repo_name}?",
        detail=detail,
        confirm_text=verb,
    )


def create_tag(repo_name: str, ahead: int) -> ConfirmSpec:
    """Creating and pushing a tag, named by the user or after the commit count."""
    detail = "The tag points to the current commit and is pushed right away.\nLeave the name empty to use the total number of commits."

    if ahead:
        commits = "1 unpushed commit" if ahead == 1 else f"{ahead} unpushed commits"
        detail += f"\n\n{commits} will be pushed first."

    return ConfirmSpec(
        title="Create tag",
        message=f"Tag {repo_name} and push it?",
        detail=detail,
        confirm_text="Create tag",
        input_placeholder="Commit count",
    )


def remove_repo(repo_name: str, path: str) -> ConfirmSpec:
    """Removing a repository from the list (settings only)."""
    return ConfirmSpec(
        title="Remove repository",
        message=f"Remove {repo_name} from Gitesh?",
        detail=f"This only removes its [[repo]] block from the settings file.\nThe folder and the repository are not touched:\n\n{path}",
        confirm_text="Remove",
        danger=True,
    )


def restore_defaults() -> ConfirmSpec:
    """Resetting the settings text to the defaults."""
    return ConfirmSpec(
        title="Restore defaults",
        message="Restore the default settings?",
        detail="Every setting goes back to its default value. Your [[repo]] entries are kept.\nNothing is written until you press Save.",
        confirm_text="Restore defaults",
        danger=True,
    )


def discard_edits() -> ConfirmSpec:
    """Closing the settings editor with unsaved edits."""
    return ConfirmSpec(
        title="Unsaved settings",
        message="Close without saving?",
        detail="Your edits to the settings will be lost.",
        confirm_text="Close without saving",
        danger=True,
    )


def undo_commit(repo_name: str, short: str, subject: str) -> ConfirmSpec:
    """Undoing the last (unpushed) commit."""
    return ConfirmSpec(
        title="Undo last commit",
        message=f"Undo the last commit in {repo_name}?",
        detail=f"{short}  {subject}\n\nThe commit is removed and its changes go back to the working tree, uncommitted.\nNothing is lost.",
        confirm_text="Undo commit",
    )


def edit_release(repo_name: str, tag: str) -> ConfirmSpec:
    """Making a release for a tag that already has one: edit it instead."""
    return ConfirmSpec(
        title="Release exists",
        message=f"{tag} already has a release in {repo_name}. Edit it?",
        detail="Its name, description and the Draft / Pre-release options are replaced by the ones in this window.\nThe tag is not changed.",
        confirm_text="Edit release",
    )

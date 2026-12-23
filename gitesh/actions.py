"""User actions on repositories: commit, push, tag, discard, fetch, pull, remove...

Each action confirms when needed, runs git in the background through
App.run_repo_task (which shows the busy state and errors), and reports
the outcome with a toast.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from gitesh import confirms, editor, git, github, release, suggest
from gitesh.branches import BranchChoice, ahead_count, branch_name_problem
from gitesh.config import (
    SettingsError,
    add_repo_text,
    read_settings_text,
    move_repo_text,
    remove_repo_text,
    save_settings_text,
)
from gitesh.discards import DiscardBatch
from gitesh.github import ReleaseRequest
from gitesh.git import FileChange
from gitesh.info import ICON_PATH
from gitesh.markdown import find_readme
from gitesh.text import error_summary, plural
from gitesh.widgets.branch_dialog import ask_branch
from gitesh.widgets.common import copy_to_clipboard
from gitesh.widgets.dialogs import ask_confirm, ask_confirm_input
from gitesh.widgets.menus import MenuItem
from gitesh.widgets.merge_dialog import ask_merge
from gitesh.widgets.release_dialog import ReleaseDialog
from gitesh.widgets.repo_card import has_push
from gitesh.widgets.repo_wizard import RepoWizard
from gitesh.widgets.unpushed_dialog import show_unpushed

if TYPE_CHECKING:
    from gitesh.app import App, RepoState
    from gitesh.widgets.diff_pane import DiffTarget

# Most commits shown by "Unpushed commits" (a branch with no remote lists its whole history).
UNPUSHED_LIMIT = 300


def undo_refusal(name: str, commit: git.LastCommit) -> str | None:
    """Why the last commit can't be undone from Gitesh, or None if it can."""
    if commit.parents == 0:
        return f"The first commit of {name} can't be undone"

    if commit.parents > 1:
        return f"The last commit of {name} is a merge. Undo it from the command line."

    if commit.pushed:
        return f"The last commit of {name} is already pushed. Undoing it would need a force push."

    return None


def push_outcome(
    name: str, branch: str, count: int, has_upstream: bool, current: bool = True
) -> tuple[str, str]:
    """Toast text and kind after a push that didn't fail.

    A push of a branch that was already up to date uploads nothing: saying "pushed"
    then would hide that the work is somewhere else (on another branch, say).
    A branch that isn't the checked out one (current False) is always named.
    """
    if count:
        where = "" if current else f" on {branch}"
        return f"{name}: {plural(count, 'commit')} pushed{where}", "success"

    if has_upstream:
        where = f" on {branch}" if branch else ""
        return f"{name}: Nothing to push{where}, it was already up to date", "info"

    what = "Branch" if current else branch
    return f"{name}: {what} published", "success"


class RepoActions:
    """Implements every repository action. Owned by App."""

    def __init__(self, app: App) -> None:
        self.app = app

        # Repos whose branch picker is loading or open: a double-click on the branch
        # name would otherwise stack a second picker over the first.
        self.branch_pickers: set[str] = set()

    def state(self, path: str) -> RepoState | None:
        return self.app.repos.get(path)

    # ----- Commit / push -----

    def commit(self, path: str, message: str, push: bool = False) -> None:
        """Commit every change (untracked included).

        Pushes afterwards, without asking, when push is True (Ctrl+Enter) or push_on_commit.
        """
        state = self.state(path)

        if state is None:
            return

        message = message.strip()

        if not message:
            state.card.flash_message()
            return

        if state.status is not None and not state.status.files:
            self.app.toasts.show(f"Nothing to commit in {state.entry.name}", "warning")
            return

        # No toast on success: the cleared message box and the Push (N) button already
        # show the commit. Only pushes announce themselves.
        def done(_result: None) -> None:
            self.app.commit_history.add(path, message)
            state.card.clear_message()

            if push or self.app.settings.push_on_commit:
                self.push(path, confirm=False)

        self.app.run_repo_task(
            path,
            "Committing…",
            lambda: git.commit_all(path, message),
            done,
            "Commit failed",
        )

    def suggest_message(self, path: str) -> None:
        """Fill the commit box with a message from the message_command setting (the ✨ button).

        The repo is busy meanwhile, so it can't be committed with a half-written box.
        """
        state = self.state(path)
        template = self.app.settings.message_command
        instructions = self.app.settings.message_instructions

        if state is None or not template.strip():
            return

        status = state.status

        if status is None or status.error or not status.files:
            self.app.toasts.show(f"Nothing to commit in {state.entry.name}", "warning")
            return

        self.app.run_repo_task(
            path,
            "Writing a message…",
            lambda: suggest.suggest_message(template, path, status, instructions),
            state.card.set_message,
            "Message command failed",
        )

    def push(self, path: str, confirm: bool = True) -> None:
        """Push the current branch (sets the upstream on the first push).

        Asks first when the confirm_push setting is on, unless confirm is False
        (automatic pushes after a commit).
        """
        state = self.state(path)

        if state is None:
            return

        status = state.status
        has_upstream = status is not None and status.upstream is not None

        if confirm and self.app.settings.confirm_push and status is not None:
            spec = confirms.push(
                state.entry.name, status.branch, status.ahead, status.upstream
            )

            if not ask_confirm(self.app.root, spec):
                return

        # The count is taken in the worker: the status can predate a commit (push_on_commit).
        def work() -> tuple[int, str | None]:
            count = git.unpushed_count(path, has_upstream)
            git.push(path, has_upstream)

            # Look up the pushed commit's web page here, still in the worker thread.
            return count, git.head_commit_web_url(path)

        def done(result: tuple[int, str | None]) -> None:
            count, commit_url = result
            branch = status.branch if status is not None else ""
            message, kind = push_outcome(state.entry.name, branch, count, has_upstream)

            on_click = (
                None if commit_url is None else lambda: self.open_url(commit_url, path)
            )

            self.app.toasts.show(message, kind, on_click=on_click)
            self.notify_push(message, path)

        def failed(exc: Exception) -> None:
            self.notify_push(f"{state.entry.name}: Push failed", error_summary(exc))

        self.app.run_repo_task(path, "Pushing…", work, done, "Push failed", failed)

    def notify_push(self, title: str, body: str) -> None:
        """Desktop notification for a push outcome, only when enabled and the window is unfocused."""
        if self.app.settings.notify_on_push and not self.app.is_focused():
            editor.notify(title, body, str(ICON_PATH))

    def undo_commit(
        self, path: str, on_undone: Callable[[], None] | None = None
    ) -> None:
        """Undo the last commit after a confirm, keeping its changes. Pushed commits are refused.

        on_undone runs after a successful undo (the Unpushed commits list reopens with it).
        """

        state = self.state(path)

        if state is None:
            return

        name = state.entry.name

        def checked(commit: git.LastCommit | None) -> None:
            if commit is None:
                self.app.toasts.show(f"{name} has no commits", "warning")
                return

            refusal = undo_refusal(name, commit)

            if refusal is not None:
                self.app.toasts.show(refusal, "warning")
                return

            if not ask_confirm(
                self.app.root, confirms.undo_commit(name, commit.short, commit.subject)
            ):
                return

            def done(_result: None) -> None:
                state.card.restore_message(commit.subject)

                self.app.toasts.show(
                    f"Undid commit {commit.short} in {name}. Its changes are back.",
                    "success",
                )

                if on_undone is not None:
                    on_undone()

            self.app.run_repo_task(
                path,
                "Undoing commit…",
                lambda: git.undo_last_commit(path, commit.sha),
                done,
                "Undo commit failed",
            )

        self.app.run_repo_task(
            path,
            "Checking commit…",
            lambda: git.last_commit(path),
            checked,
            "Undo commit failed",
        )

    def show_unpushed(self, path: str, after_undo: bool = False) -> None:
        """List the commits a push would upload, with the files each one changed.

        after_undo reopens it after "Undo last commit" from the list, so commits can
        be undone one by one; it stays closed once there's nothing left.
        """

        state = self.state(path)

        if state is None:
            return

        name = state.entry.name
        status = state.status
        has_upstream = status is not None and status.upstream is not None

        # Clicking a file in the list closes it and shows that commit's version.
        def open_file(commit: git.UnpushedCommit, file: git.CommittedFile) -> None:
            self.app.show_commit_file(path, file.path, commit.sha)

        def undo() -> None:
            self.undo_commit(path, lambda: self.show_unpushed(path, after_undo=True))

        def done(commits: list[git.UnpushedCommit]) -> None:
            if after_undo and not commits:
                return

            show_unpushed(self.app.root, name, commits, UNPUSHED_LIMIT, open_file, undo)

        self.app.runner.run(
            lambda: git.unpushed_commits(path, has_upstream, UNPUSHED_LIMIT),
            done,
            lambda exc: self.app.show_error("Could not list the commits", exc),
        )

    def fetch(self, path: str) -> None:
        """Fetch the repo. No toast on success: the card refreshes when it ends."""

        self.app.run_repo_task(
            path,
            "Fetching…",
            lambda: git.fetch(path),
            error_title="Fetch failed",
        )

    def pull(self, path: str) -> None:
        """Pull the repo. No toast on success: the card refreshes when it ends."""

        self.app.run_repo_task(
            path,
            "Pulling…",
            lambda: git.pull(path),
            error_title="Pull failed",
        )

    # ----- Branches -----

    def branches(self, path: str, select: str | None = None) -> None:
        """Open the branch picker (⋯ → Branches…, or a click on the card's branch name).

        Like the menu item, only for an idle repo with a readable status and a first commit.
        select is the branch to start on (a click on the card's "unpushed commits" hint).
        """

        state = self.state(path)

        if state is None or state.busy:
            return

        status = state.status

        if status is None or status.error or not status.has_head:
            return

        if path in self.branch_pickers:
            return

        name = state.entry.name
        changed = len(status.files)
        self.branch_pickers.add(path)

        def done(info: git.BranchList) -> None:
            # The repo may have been removed, or started an operation, while the list loaded.
            if self.state(path) is not state or state.busy:
                self.branch_pickers.discard(path)
                return

            try:
                choice = ask_branch(self.app.root, name, info, changed, select)
            finally:
                self.branch_pickers.discard(path)

            if choice is not None:
                self.run_branch_choice(path, choice, info)

        def failed(exc: Exception) -> None:
            self.branch_pickers.discard(path)
            self.app.show_error("Could not list the branches", exc)

        self.app.runner.run(lambda: git.list_branches(path), done, failed)

    def run_branch_choice(
        self, path: str, choice: BranchChoice, info: git.BranchList
    ) -> None:
        """Carry out what was picked in the branch picker."""
        branch = choice.branch

        if choice.action == "switch" and branch is not None:
            self.app.run_repo_task(
                path,
                "Switching branch…",
                lambda: git.switch_branch(path, branch),
                error_title="Could not switch branch",
            )
        elif choice.action == "create":
            self.app.run_repo_task(
                path,
                "Creating branch…",
                lambda: git.create_branch(path, choice.name),
                error_title="Could not create the branch",
            )
        elif choice.action == "rename" and branch is not None:
            self.rename_branch(path, branch, info)
        elif choice.action == "delete":
            self.delete_branch(path, choice.name)
        elif choice.action == "merge":
            self.merge_branch(path, choice.name)
        elif choice.action == "push" and branch is not None:
            self.push_branch(path, branch)

    def push_branch(self, path: str, branch: git.Branch) -> None:
        """Push a branch picked in the branch picker, without switching to it.

        The checked out branch goes through push(), like the card's button. Asks first
        when the confirm_push setting is on.
        """
        if branch.current:
            self.push(path)
            return

        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name
        published = branch.published_as()

        if self.app.settings.confirm_push:
            spec = confirms.push(repo_name, branch.name, ahead_count(branch), published)

            if not ask_confirm(self.app.root, spec):
                return

        # The count is taken right before pushing: the picker's list can be a while old.
        def work() -> tuple[int, str | None]:
            count = git.branch_unpushed_count(path, branch)
            git.push_branch(path, branch)
            ref = f"refs/heads/{branch.name}"
            return count, git.head_commit_web_url(path, ref)

        def done(result: tuple[int, str | None]) -> None:
            count, commit_url = result

            message, kind = push_outcome(
                repo_name, branch.name, count, published is not None, current=False
            )

            on_click = (
                None if commit_url is None else lambda: self.open_url(commit_url, path)
            )

            self.app.toasts.show(message, kind, on_click=on_click)
            self.notify_push(message, path)

        def failed(exc: Exception) -> None:
            self.notify_push(f"{repo_name}: Push failed", error_summary(exc))

        self.app.run_repo_task(path, "Pushing…", work, done, "Push failed", failed)

    def rename_branch(
        self, path: str, branch: git.Branch, info: git.BranchList
    ) -> None:
        """Ask for a new name, then rename. Canceling goes back to the picker."""
        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name
        spec = confirms.rename_branch(repo_name, branch.name, branch.published_as())
        new_name = ask_confirm_input(self.app.root, spec)

        if new_name is None or new_name in ("", branch.name):
            self.branches(path)
            return

        taken = {other.name for other in info.branches if not other.remote}

        problem = (
            f"There's already a branch named {new_name}"
            if new_name in taken
            else branch_name_problem(new_name)
        )

        if problem is not None:
            self.app.toasts.show(f"{repo_name}: {problem}", "warning")
            return

        def done(_result: None) -> None:
            self.app.toasts.show(
                f"{repo_name}: renamed {branch.name} to {new_name}", "success"
            )

        self.app.run_repo_task(
            path,
            "Renaming branch…",
            lambda: git.rename_branch(path, branch.name, new_name),
            done,
            "Could not rename the branch",
        )

    def delete_branch(self, path: str, name: str) -> None:
        """Delete a local branch, after a confirm that says which commits would be lost.

        Commits found on no other branch, remote branch or tag make it a typed confirm
        (the branch name). The branch is only deleted if it didn't move meanwhile, and
        the notification afterwards can restore it.
        """

        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name

        def confirmed(info: git.BranchDeleteInfo) -> bool:
            spec = confirms.delete_branch(repo_name, name, info)

            if not info.unique_count:
                return ask_confirm(self.app.root, spec)

            typed = ask_confirm_input(self.app.root, spec)

            if typed is not None and typed != name:
                self.app.toasts.show(
                    f"{name} was not deleted: the typed name didn't match", "warning"
                )

            return typed == name

        def checked(info: git.BranchDeleteInfo) -> None:
            if self.state(path) is not state:
                return

            if not confirmed(info):
                return

            def done(_result: None) -> None:
                self.app.toasts.show(
                    f"{repo_name}: deleted branch {name}",
                    "success",
                    action=("Restore", lambda: self.restore_branch(path, name, info)),
                    timeout_ms=12000,
                )

            self.app.run_repo_task(
                path,
                "Deleting branch…",
                lambda: git.delete_branch(path, name, info.sha),
                done,
                "Could not delete the branch",
            )

        self.app.runner.run(
            lambda: git.branch_delete_info(path, name),
            checked,
            lambda exc: self.app.show_error("Could not check the branch", exc),
        )

    def restore_branch(self, path: str, name: str, info: git.BranchDeleteInfo) -> None:
        """Recreate a branch deleted from Gitesh (the notification's Restore button)."""
        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name

        self.app.run_repo_task(
            path,
            "Restoring branch…",
            lambda: git.restore_branch(path, name, info.sha, info.upstream),
            lambda _result: self.app.toasts.show(
                f"{repo_name}: restored branch {name}", "success"
            ),
            "Could not restore the branch",
        )

    # ----- Merge -----

    def merge_branch(self, path: str, source: str | None = None) -> None:
        """Merge a local branch into the main one, after a preview.

        source is the current branch (⋯ → Merge branch…) unless one is given (the branch
        picker's Merge…). The preview (commits, files, conflicts) is worked out in the
        background, after fetching, without touching the working tree. Uncommitted
        changes, a detached HEAD, nothing to merge and merging the main branch itself
        are refused with a notification.
        """

        state = self.state(path)

        if state is None or state.busy:
            return

        status = state.status

        if status is None or status.error or not status.has_head:
            return

        name = state.entry.name

        if status.branch == "(detached)":
            self.app.toasts.show(
                f"{name}: check out a branch before merging (HEAD is detached)",
                "warning",
            )

            return

        if status.files:
            self.app.toasts.show(
                f"{name}: commit or discard the changes before merging", "warning"
            )

            return

        branch = source or status.branch

        # A refusal comes back as its text: run_repo_task would show a raised one as an error.
        def look() -> git.MergePreview | str:
            try:
                return git.merge_preview(path, branch)
            except git.MergeError as exc:
                return str(exc)

        def checked(preview: git.MergePreview | str) -> None:
            if isinstance(preview, str):
                self.app.toasts.show(f"{name}: {preview}", "warning")
                return

            target = preview.target

            if not preview.count:
                self.app.toasts.show(
                    f"{name}: {target} already has every commit of {branch}", "info"
                )

                return

            choice = ask_merge(
                self.app.root, name, preview, self.app.settings.merge_squash
            )

            if choice is None:
                return

            def done(_result: None) -> None:
                verb = "squashed" if choice.squash_message is not None else "merged"
                pushed = " and pushed" if choice.push else ""
                message = f"{name}: {verb} {branch} into {target}{pushed}"
                self.app.toasts.show(message, "success")

                if choice.push:
                    self.notify_push(message, path)

            self.app.run_repo_task(
                path,
                "Merging…",
                lambda: git.merge_branch(
                    path, branch, target, choice.push, choice.squash_message
                ),
                done,
                "Merge failed",
            )

        # A repo task (busy state): the preview fetches, which can take a moment.
        self.app.run_repo_task(
            path, "Checking the merge…", look, checked, "Could not check the merge"
        )

    # ----- Tag -----

    def tag(self, path: str) -> None:
        """Tag HEAD and push it, after a confirm where the tag can be named.

        The dialog opens right away (no busy state): its unpushed count comes from
        the status snapshot. The git work happens afterwards, in create_tag().
        Without confirm_tag there's no dialog and the commit count is the name.
        """
        state = self.state(path)

        if state is None or state.busy:
            return

        name = ""

        if self.app.settings.confirm_tag:
            status = state.status
            ahead = status.ahead if status is not None else 0

            typed = ask_confirm_input(
                self.app.root, confirms.create_tag(state.entry.name, ahead)
            )

            if typed is None:
                return

            name = typed

        self.create_tag(path, name)

    def create_tag(self, path: str, name: str) -> None:
        """In the background: pick the name (commit count when empty), check it,
        push unpushed commits, then create and push the tag.

        Invalid or existing names (locally or on the remote) only show a warning,
        and nothing is pushed then.
        """
        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name
        status = state.status
        has_upstream = status is not None and status.upstream is not None

        # Returns (tag name, warning). The warning is set when the tag can't be made.
        def work() -> tuple[str, str | None]:
            # The commit count is only asked for when it's going to be the name.
            tag = name or str(git.commit_count(path))

            if not git.valid_tag_name(path, tag):
                return tag, f"{tag} is not a valid tag name. Nothing done."

            remote = git.preferred_remote(path)

            if git.tag_exists(path, tag, remote):
                return tag, f"Tag {tag} already exists in {repo_name}. Nothing done."

            # Asked now rather than trusting the status snapshot, which can predate a commit.
            if git.unpushed_count(path, has_upstream):
                git.push(path, has_upstream)

            git.create_and_push_tag(path, tag, remote)
            return tag, None

        def done(result: tuple[str, str | None]) -> None:
            tag, warning = result

            if warning is not None:
                self.app.toasts.show(warning, "warning")
                return

            message = f"Tagged {repo_name} as {tag} and pushed it"
            self.app.toasts.show(message, "success")
            self.notify_push(message, path)

        def failed(exc: Exception) -> None:
            label = f"Tag {name}" if name else "Tag"
            self.notify_push(f"{repo_name}: {label} failed", error_summary(exc))

        busy = f"Tagging {name}…" if name else "Tagging…"
        self.app.run_repo_task(path, busy, work, done, "Tag failed", failed)

    # ----- Release -----

    def make_release(self, path: str) -> None:
        """Open the Make release window, after finding the GitHub repo and the version.

        Refused (with the reason) when gh is missing or the remote isn't on GitHub.
        """
        state = self.state(path)

        if state is None or state.busy:
            return

        name = state.entry.name
        prefix = self.app.settings.release_tag_prefix
        fillers = [self.app.settings.default_commit_message]

        def opened(setup: release.ReleaseSetup) -> None:
            dialog = ReleaseDialog(
                self.app.root,
                name,
                setup,
                self.app.runner,
                lambda tag: release.check_tag(path, setup, tag),
                lambda tag: release.commit_notes(path, setup.slug, tag, fillers),
            )

            dialog.show()

            if dialog.result is not None:
                self.publish_release(path, setup, dialog.result, dialog.edit)

        self.app.runner.run(
            lambda: release.prepare(path, prefix),
            opened,
            lambda exc: self.app.show_error("Can't make a release", exc),
        )

    def publish_release(
        self,
        path: str,
        setup: release.ReleaseSetup,
        request: ReleaseRequest,
        edit: bool,
    ) -> None:
        """In the background: make sure the tag is on GitHub, then create or edit the release.

        A missing tag is created on the current commit after pushing unpushed
        commits (like Tag). A tag that only exists here is pushed as it is.
        """
        state = self.state(path)

        if state is None:
            return

        repo_name = state.entry.name
        tag = request.tag

        # run_repo_task skips busy repos without a word: say it, or the release is silently lost.
        if state.busy:
            message = f"{repo_name} is busy. Release {tag} not made."
            self.app.toasts.show(message, "warning")
            return

        status = state.status
        has_upstream = status is not None and status.upstream is not None

        def work() -> str:
            if not git.remote_tag_exists(path, tag, setup.remote):
                if git.local_tag_exists(path, tag):
                    git.push_tag(path, tag, setup.remote)
                else:
                    if git.unpushed_count(path, has_upstream):
                        git.push(path, has_upstream)

                    git.create_and_push_tag(path, tag, setup.remote)

            if edit:
                return github.edit_release(path, setup.slug, request)

            return github.create_release(path, setup.slug, request)

        def done(url: str) -> None:
            verb = "Updated the release" if edit else "Released"
            kind = " (draft)" if request.draft else ""
            message = f"{verb} {tag} of {repo_name}{kind}"
            on_click = (lambda: self.open_url(url, path)) if url else None
            self.app.toasts.show(message, "success", on_click=on_click, timeout_ms=8000)
            self.notify_push(message, path)

        def failed(exc: Exception) -> None:
            self.notify_push(f"{repo_name}: Release {tag} failed", error_summary(exc))

        self.app.run_repo_task(
            path, f"Releasing {tag}…", work, done, "Release failed", failed
        )

    # ----- Discard / undo -----

    def discard_file(self, path: str, change: FileChange) -> None:
        state = self.state(path)

        if state is None or not ask_confirm(
            self.app.root, confirms.discard_file(change.path, change.status == "U")
        ):
            return

        self.discard(path, [change], change.path)

    def discard_all(self, path: str) -> None:
        state = self.state(path)

        if state is None or state.status is None or not state.status.files:
            return

        files = list(state.status.files)
        untracked = sum(1 for change in files if change.status == "U")

        if ask_confirm(
            self.app.root, confirms.discard_all(state.entry.name, len(files), untracked)
        ):
            self.discard(path, files, f"All changes ({plural(len(files), 'file')})")

    def discard(self, path: str, changes: list[FileChange], label: str) -> None:
        """Back up the files, discard their changes, and offer an Undo."""
        state = self.state(path)

        if state is None:
            return

        has_head = state.status.has_head if state.status else True

        rel_paths = [change.path for change in changes] + [
            change.orig_path for change in changes if change.orig_path
        ]

        def work() -> DiscardBatch:
            batch = self.app.discards.snapshot(path, label, rel_paths)
            git.discard_changes(path, changes, has_head)
            return batch

        def done(batch: DiscardBatch) -> None:
            message = (
                f"Discarded {label}"
                if len(changes) > 1
                else f"Discarded changes to {label}"
            )

            self.app.toasts.show(
                message,
                "info",
                action=("Undo", lambda: self.undo_discard(batch.batch_id)),
                timeout_ms=10000,
            )

        self.app.run_repo_task(path, "Discarding…", work, done, "Discard failed")

    def undo_discard(self, batch_id: int) -> None:
        batch = self.app.discards.get(batch_id)

        if batch is None:
            self.app.toasts.show("That discard can no longer be undone.", "warning")
            return

        def done(count: int) -> None:
            self.app.toasts.show(f"Restored {plural(count, 'file')}", "success")

        self.app.run_repo_task(
            batch.repo_path,
            "Restoring…",
            lambda: self.app.discards.restore(batch_id),
            done,
            "Undo failed",
        )

    # ----- Menu, folders, editor -----

    def menu_items(self, path: str) -> list[MenuItem]:
        """Items of a repo's ⋯ menu. Add new repo actions here."""
        state = self.state(path)
        busy = state is None or state.busy

        has_head = (
            state is not None and state.status is not None and state.status.has_head
        )

        # Like the card's button: nothing to upload, nothing to click.
        pushable = state is not None and has_push(state.status)
        batches = self.app.discards.for_repo(path)

        undo_items = [
            MenuItem(batch.describe(), command=self.undo_command(batch.batch_id))
            for batch in batches
        ]

        readme = find_readme(path)

        return [
            MenuItem("Fetch", command=lambda: self.fetch(path), enabled=not busy),
            MenuItem("Pull", command=lambda: self.pull(path), enabled=not busy),
            MenuItem(
                "Push",
                command=lambda: self.push(path),
                enabled=pushable and not busy,
            ),
            MenuItem(
                "Branches…",
                command=lambda: self.branches(path),
                enabled=has_head and not busy,
            ),
            MenuItem(
                "Merge branch…",
                command=lambda: self.merge_branch(path),
                enabled=has_head and not busy,
            ),
            MenuItem(separator=True),
            MenuItem(
                "View README",
                command=lambda: self.app.show_readme(path, readme or ""),
                enabled=readme is not None,
            ),
            MenuItem("Open folder", command=lambda: self.open_folder(path)),
            MenuItem("Open terminal", command=lambda: self.open_terminal(path)),
            MenuItem("Open repo", command=lambda: self.open_remote(path)),
            MenuItem(separator=True),
            MenuItem(
                "Unpushed commits…",
                command=lambda: self.show_unpushed(path),
                enabled=has_head,
            ),
            MenuItem(
                "Undo last commit…",
                command=lambda: self.undo_commit(path),
                enabled=has_head and not busy,
            ),
            MenuItem(
                "Undo discard",
                children=undo_items,
                enabled=bool(undo_items) and not busy,
            ),
            MenuItem(separator=True),
            MenuItem("More", children=self.more_items(path)),
            MenuItem(
                "Remove from list…", command=lambda: self.remove_repo(path), danger=True
            ),
        ]

    def more_items(self, path: str) -> list[MenuItem]:
        """The ⋯ menu's More submenu: the actions that are rarely needed."""
        state = self.state(path)
        busy = state is None or state.busy

        has_head = (
            state is not None and state.status is not None and state.status.has_head
        )

        return [
            MenuItem(
                "Make release…",
                command=lambda: self.make_release(path),
                enabled=has_head and not busy,
            ),
            MenuItem(
                "Remote URL…",
                command=lambda: self.change_remote_url(path),
                enabled=not busy,
            ),
            MenuItem("Copy path", command=lambda: self.copy_text(path)),
            MenuItem(separator=True),
            MenuItem(
                "Move",
                children=self.move_items(path),
                enabled=len(self.app.settings.repos) > 1,
            ),
        ]

    def move_items(self, path: str) -> list[MenuItem]:
        """The ⋯ menu's Move submenu: where the repo can go in the list."""
        paths = [repo.path for repo in self.app.settings.repos]
        index = paths.index(path) if path in paths else 0
        can_go_up = index > 0
        can_go_down = index < len(paths) - 1
        count = len(paths)

        return [
            MenuItem(
                "To the top",
                command=lambda: self.move_repo(path, -count),
                enabled=can_go_up,
            ),
            MenuItem("Up", command=lambda: self.move_repo(path, -1), enabled=can_go_up),
            MenuItem(
                "Down", command=lambda: self.move_repo(path, 1), enabled=can_go_down
            ),
            MenuItem(
                "To the bottom",
                command=lambda: self.move_repo(path, count),
                enabled=can_go_down,
            ),
        ]

    def file_menu_items(self, repo_path: str, change: FileChange) -> list[MenuItem]:
        """Right-click menu for a changed file row in the sidebar."""
        state = self.state(repo_path)
        busy = state is None or state.busy
        full_path = Path(repo_path) / change.path
        folder = full_path.parent

        return [
            MenuItem(
                "Open in editor",
                command=lambda: self.open_repo_file_at_view(repo_path, change.path),
                enabled=full_path.exists(),
            ),
            MenuItem(
                "Open containing folder",
                command=lambda: self.open_folder(str(folder)),
                enabled=folder.exists(),
            ),
            MenuItem(separator=True),
            MenuItem("Copy relative path", command=lambda: self.copy_text(change.path)),
            MenuItem("Copy full path", command=lambda: self.copy_text(str(full_path))),
            MenuItem(separator=True),
            MenuItem(
                "Discard…",
                command=lambda: self.discard_file(repo_path, change),
                enabled=not busy,
                danger=True,
            ),
        ]

    def undo_command(self, batch_id: int) -> Callable[[], None]:
        return lambda: self.undo_discard(batch_id)

    def open_folder(self, path: str) -> None:
        try:
            editor.open_folder(path)
        except OSError as exc:
            self.app.show_error("Could not open the folder", str(exc))

    def open_terminal(self, path: str) -> None:
        template = self.app.settings.terminal

        try:
            editor.open_terminal(template, path)
        except (OSError, ValueError) as exc:
            detail = (
                f"{exc}\n\nThe terminal setting is: {template}"
                if template.strip()
                else str(exc)
            )

            self.app.show_error("Could not open the terminal", detail)

    def open_remote(self, path: str) -> None:
        """Open the web page of the repo's remote (e.g. on GitHub) in the browser."""

        self.app.runner.run(
            lambda: git.remote_web_url(path),
            lambda url: self.open_url(url, path),
            lambda exc: self.app.show_error("Could not open the remote", exc),
        )

    def change_remote_url(self, path: str) -> None:
        """Ask for the URL of the repo's remote (⋯ → More → Remote URL…), then set it.

        A repo without a remote gets one named origin. The new URL is fetched
        right away: a URL that leads nowhere is kept (the repository may not
        exist yet), but the toast says that it couldn't be reached.
        """
        state = self.state(path)

        if state is None or state.busy:
            return

        repo_name = state.entry.name

        def asked(info: git.RemoteInfo) -> None:
            spec = confirms.remote_url(repo_name, info.name, info.url, info.exists)
            url = ask_confirm_input(self.app.root, spec)

            if url is None or url == info.url:
                return

            problem = git.remote_url_problem(url)

            if problem is not None:
                self.app.toasts.show(f"{repo_name}: {problem}", "warning")
                return

            def work() -> str | None:
                git.set_remote_url(path, info, url)

                try:
                    git.fetch_remote(path, info.name)
                except git.GitError as exc:
                    return error_summary(exc)

                return None

            def done(fetch_error: str | None) -> None:
                what = f"{info.name} now points to {url}"

                if fetch_error is None:
                    self.app.toasts.show(f"{repo_name}: {what}", "success")
                    return

                self.app.toasts.show(
                    f"{repo_name}: {what}, but fetching from it failed: {fetch_error}",
                    "warning",
                )

            self.app.run_repo_task(
                path, "Updating remote…", work, done, "Could not change the remote URL"
            )

        self.app.runner.run(
            lambda: git.remote_info(path),
            asked,
            lambda exc: self.app.show_error("Could not read the remote", exc),
        )

    def open_url(self, url: str, path: str) -> None:
        """Open a URL in the browser, showing an error if that fails."""
        try:
            editor.open_url(url, path)
        except OSError as exc:
            self.app.show_error("Could not open the browser", str(exc))

    def copy_text(self, text: str) -> None:
        copy_to_clipboard(self.app.root, text)

    def open_repo_file_at_view(self, repo_path: str, rel_path: str) -> None:
        """Open a file in the editor at the current diff line if shown, else line 1."""
        target = self.app.diff_pane.target

        line = (
            self.app.diff_pane.current_line()
            if target is not None
            and (target.repo_path, target.path) == (repo_path, rel_path)
            else 1
        )

        self.open_repo_file(repo_path, rel_path, line)

    def open_file(self, target: DiffTarget, line: int) -> None:
        """Open the shown file in the configured editor."""
        self.open_repo_file(target.repo_path, target.path, line)

    def open_repo_file(self, repo_path: str, rel_path: str, line: int) -> None:
        """Open a repo-relative file in the configured editor."""
        if not (Path(repo_path) / rel_path).exists():
            self.app.toasts.show(
                "This file doesn't exist in the working copy anymore.", "warning"
            )

            return

        template = self.app.settings.editor

        try:
            editor.open_in_editor(template, repo_path, rel_path, line)
        except (OSError, ValueError) as exc:
            self.app.show_error(
                "Could not open the editor",
                f"{exc}\n\nThe editor setting is: {template}",
            )

    # ----- Registering repositories -----

    def add_repo(self) -> None:
        """Run the wizard and append a [[repo]] block to the settings file.

        The wizard also offers the repos removed before (App.removed_repos).
        """

        wizard = RepoWizard(
            self.app.root,
            [repo.path for repo in self.app.settings.repos],
            self.app.removed_repos,
        )

        wizard.show()

        if wizard.result is None:
            return

        name, path = wizard.result

        try:
            settings = save_settings_text(
                add_repo_text(read_settings_text(), name, path)
            )
        except (SettingsError, OSError) as exc:
            self.app.show_error(
                "Could not add the repository",
                f"{exc}\n\nFix the settings file (⚙ Settings) and try again.",
            )

            return

        self.app.apply_settings(settings)

    def move_repo(self, path: str, offset: int) -> None:
        """Move a repo's [[repo]] block up (negative offset) or down in the settings file.

        The list's order is the order of the blocks, so the cards follow.
        """
        try:
            settings = save_settings_text(
                move_repo_text(read_settings_text(), path, offset)
            )
        except (SettingsError, OSError) as exc:
            self.app.show_error("Could not move the repository", str(exc))
            return

        self.app.apply_settings(settings)

    def remove_repo(self, path: str) -> None:
        """Remove a repo's [[repo]] block from the settings file, after a confirm.

        App.apply_settings() then remembers it, so Add repo can offer it again.
        """
        state = self.state(path)

        if state is None or not ask_confirm(
            self.app.root, confirms.remove_repo(state.entry.name, path)
        ):
            return

        try:
            settings = save_settings_text(remove_repo_text(read_settings_text(), path))
        except (SettingsError, OSError) as exc:
            self.app.show_error("Could not remove the repository", str(exc))
            return

        self.app.apply_settings(settings)

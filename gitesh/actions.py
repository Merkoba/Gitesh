"""User actions on repositories: commit, push, tag, discard, fetch, pull, remove...

Each action confirms when needed, runs git in the background through
App.run_repo_task (which shows the busy state and errors), and reports
the outcome with a toast.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from gitesh import confirms, editor, git
from gitesh.config import (
    SettingsError,
    add_repo_text,
    read_settings_text,
    remove_repo_text,
    save_settings_text,
)
from gitesh.discards import DiscardBatch
from gitesh.git import FileChange
from gitesh.info import ICON_PATH
from gitesh.widgets.common import copy_to_clipboard
from gitesh.widgets.dialogs import ask_confirm, ask_confirm_input
from gitesh.widgets.menus import MenuItem
from gitesh.widgets.repo_wizard import RepoWizard
from gitesh.widgets.unpushed_dialog import push_hint_text, show_unpushed

if TYPE_CHECKING:
    from gitesh.app import App, RepoState
    from gitesh.widgets.diff_pane import DiffTarget

# Most commits shown by "Unpushed commits" (a branch with no remote lists its whole history).
UNPUSHED_LIMIT = 300

# What the Push tooltip depends on: HEAD's sha, the upstream and the ahead count.
type PushHintKey = tuple[str, str | None, int]


def hint_key(status: git.RepoStatus) -> PushHintKey:
    return status.head, status.upstream, status.ahead


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def error_summary(exc: Exception, limit: int = 200) -> str:
    """First non-empty line of an error, shortened, for a notification body."""
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    text = lines[0] if lines else type(exc).__name__
    return text if len(text) <= limit else text[: limit - 1] + "…"


def undo_refusal(name: str, commit: git.LastCommit) -> str | None:
    """Why the last commit can't be undone from Gitesh, or None if it can."""
    if commit.parents == 0:
        return f"The first commit of {name} can't be undone"

    if commit.parents > 1:
        return f"The last commit of {name} is a merge. Undo it from the command line."

    if commit.pushed:
        return f"The last commit of {name} is already pushed. Undoing it would need a force push."

    return None


class RepoActions:
    """Implements every repository action. Owned by App."""

    def __init__(self, app: App) -> None:
        self.app = app

        # Push tooltip per repo: (hint_key(), text). Git runs again only when the key changes.
        self.push_hints: dict[str, tuple[PushHintKey, str]] = {}

        # Repos whose push tooltip is being built, with the key it's for.
        self.push_hints_pending: dict[str, PushHintKey] = {}

    def state(self, path: str) -> RepoState | None:
        return self.app.repos.get(path)

    # ----- Commit / push -----

    def commit(self, path: str, message: str) -> None:
        """Commit every change (untracked included). Pushes too if push_on_commit."""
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

            if self.app.settings.push_on_commit:
                self.push(path, confirm=False)

        self.app.run_repo_task(
            path,
            "Committing…",
            lambda: git.commit_all(path, message),
            done,
            "Commit failed",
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
            pushed = plural(count, "commit") if count else "Branch"

            on_click = (
                None if commit_url is None else lambda: self.open_url(commit_url, path)
            )

            message = f"{state.entry.name}: {pushed} pushed"
            self.app.toasts.show(message, "success", on_click=on_click)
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

    def push_hint(self, path: str, on_ready: Callable[[str], None]) -> None:
        """The Push button's tooltip (commits and files to upload).

        Cached per repo until HEAD, the upstream or the ahead count change, so
        hovering the button again doesn't run git. Otherwise it's built in the
        background, once even if the pointer re-enters meanwhile.
        """

        state = self.state(path)

        if state is None or state.status is None or state.status.ahead <= 0:
            on_ready("")
            return

        status = state.status
        key = hint_key(status)
        cached = self.push_hints.get(path)

        if cached is not None and cached[0] == key:
            on_ready(cached[1])
            return

        if self.push_hints_pending.get(path) == key:
            return

        self.push_hints_pending[path] = key
        has_upstream = status.upstream is not None

        # None when git failed: nothing is cached, so the next hover tries again.
        def finish(commits: list[git.UnpushedCommit] | None) -> None:
            if self.push_hints_pending.get(path) == key:
                del self.push_hints_pending[path]

            text = "" if commits is None else push_hint_text(commits)

            if commits is not None:
                self.push_hints[path] = (key, text)

            on_ready(text)

        self.app.runner.run(
            lambda: git.unpushed_commits(path, has_upstream, UNPUSHED_LIMIT),
            finish,
            lambda _exc: finish(None),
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

        batches = self.app.discards.for_repo(path)

        undo_items = [
            MenuItem(batch.describe(), command=self.undo_command(batch.batch_id))
            for batch in batches
        ]

        return [
            MenuItem("Fetch", command=lambda: self.fetch(path), enabled=not busy),
            MenuItem("Pull", command=lambda: self.pull(path), enabled=not busy),
            MenuItem("Push", command=lambda: self.push(path), enabled=not busy),
            MenuItem(separator=True),
            MenuItem("Open folder", command=lambda: self.open_folder(path)),
            MenuItem("Open repo", command=lambda: self.open_remote(path)),
            MenuItem("Copy path", command=lambda: self.copy_text(path)),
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
            MenuItem(
                "Remove from list…", command=lambda: self.remove_repo(path), danger=True
            ),
        ]

    def undo_command(self, batch_id: int) -> Callable[[], None]:
        return lambda: self.undo_discard(batch_id)

    def open_folder(self, path: str) -> None:
        try:
            editor.open_folder(path)
        except OSError as exc:
            self.app.show_error("Could not open the folder", str(exc))

    def open_remote(self, path: str) -> None:
        """Open the web page of the repo's remote (e.g. on GitHub) in the browser."""

        self.app.runner.run(
            lambda: git.remote_web_url(path),
            lambda url: self.open_url(url, path),
            lambda exc: self.app.show_error("Could not open the remote", exc),
        )

    def open_url(self, url: str, path: str) -> None:
        """Open a URL in the browser, showing an error if that fails."""
        try:
            editor.open_url(url, path)
        except OSError as exc:
            self.app.show_error("Could not open the browser", str(exc))

    def copy_text(self, text: str) -> None:
        copy_to_clipboard(self.app.root, text)

    def open_file(self, target: DiffTarget, line: int) -> None:
        """Open the shown file in the configured editor."""

        if not (Path(target.repo_path) / target.path).exists():
            self.app.toasts.show(
                "This file doesn't exist in the working copy anymore.", "warning"
            )

            return

        template = self.app.settings.editor

        try:
            editor.open_in_editor(template, target.repo_path, target.path, line)
        except (OSError, ValueError) as exc:
            self.app.show_error(
                "Could not open the editor",
                f"{exc}\n\nThe editor setting is: {template}",
            )

    # ----- Registering repositories -----

    def add_repo(self) -> None:
        """Run the wizard and append a [[repo]] block to the settings file."""

        wizard = RepoWizard(
            self.app.root, {repo.path for repo in self.app.settings.repos}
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

    def remove_repo(self, path: str) -> None:
        """Remove a repo's [[repo]] block from the settings file, after a confirm."""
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

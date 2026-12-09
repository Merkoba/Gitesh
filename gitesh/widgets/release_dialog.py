"""The "Make release" window: tag, name, description and options of a GitHub release.

The tag starts as the version found in the project's files (release.detect_version)
and is checked in the background as it's edited: whether it exists here or on
GitHub, where it points and whether it already has a release. "Fill from commits"
writes the meaningful commit messages since the previous tag into the description.
Create checks the tag once more, offers to edit an existing release, and closes
with `result` set. The actual work (tag, push, gh) is done by RepoActions.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from gitesh import confirms
from gitesh.github import ReleaseRequest
from gitesh.release import CommitNotes, ReleaseSetup, TagCheck, describe_check
from gitesh.tasks import TaskRunner
from gitesh.text import error_summary, plural
from gitesh.theme import (
    FONT_MONO,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_SMALL,
    FONT_UI_TITLE,
    Colors,
)
from gitesh.widgets.common import CheckToggle, FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal, ask_confirm

# Milliseconds of typing pause before the tag is checked (the check asks GitHub).
CHECK_DELAY_MS = 600

# Colors of the status lines, by describe_check() kind.
STATUS_KIND_COLORS = {
    "ok": Colors.success,
    "warning": Colors.warning,
    "danger": Colors.danger,
    "dim": Colors.text_dim,
}

DRAFT_HINT = "Save it unpublished on GitHub"
PRE_HINT = "Mark it as not ready for production"

NOTES_HINT = (
    "GitHub writes notes from the pull requests and commits since the previous "
    "release, and adds them after your description."
)


def source_text(setup: ReleaseSetup) -> str:
    """Line under the title: where the suggested tag comes from."""
    if setup.source is None:
        return f"No version found in the project files. Releasing to {setup.slug}."

    return (
        f"Version {setup.source.version} found in {setup.source.file}. "
        f"Releasing to {setup.slug}."
    )


def notes_status(notes: CommitNotes) -> tuple[str, str]:
    """Status line after "Fill from commits": (text, kind)."""
    since = f"since {notes.since_label()}" if notes.since else "in the history"

    if not notes.total:
        return f"No commits {since}", "warning"

    if not notes.used:
        return (
            f"None of the {plural(notes.total, 'commit')} {since} has a telling message",
            "warning",
        )

    return f"Used {notes.used} of {plural(notes.total, 'commit')} {since}", "dim"


class ReleaseDialog(Modal):
    """After show(), `result` is the ReleaseRequest (None if closed) and `edit`
    is True when an existing release is to be edited."""

    def __init__(
        self,
        parent: tk.Misc,
        repo_name: str,
        setup: ReleaseSetup,
        runner: TaskRunner,
        check: Callable[[str], TagCheck],
        load_notes: Callable[[str], CommitNotes],
    ) -> None:
        super().__init__(parent, f"Make release · {repo_name}")
        self.repo_name = repo_name
        self.runner = runner
        self.check = check
        self.load_notes = load_notes
        self.result: ReleaseRequest | None = None
        self.edit = False
        self.closed = False
        self.check_job: str | None = None

        # The tag text last checked (or queued for a check): keys that don't change it are ignored.
        self.last_tag = setup.suggested_tag.strip()

        # Bumped by every check: only the latest one's answer is shown.
        self.check_serial = 0

        # True while Create is waiting for its check (the button is disabled meanwhile).
        self.submitting = False

        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=f"Make a release of {repo_name}",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            body,
            text=source_text(setup),
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x", pady=(4, 16))

        self.field_label(body, "TAG")
        self.tag_entry = PlaceholderEntry(body, placeholder="e.g. v1.0.0")
        self.tag_entry.configure(width=60)
        self.tag_entry.pack(fill="x", pady=(4, 0))
        self.tag_entry.set_value(setup.suggested_tag)
        self.tag_entry.bind("<KeyRelease>", self.on_tag_key)
        self.tag_status = self.status_label(body)
        self.tag_status.pack(fill="x", pady=(4, 10))
        self.field_label(body, "NAME (OPTIONAL)")
        self.name_entry = PlaceholderEntry(body, placeholder="Defaults to the tag")
        self.name_entry.pack(fill="x", pady=(4, 12))
        notes_header = tk.Frame(body, bg=Colors.panel)
        notes_header.pack(fill="x")

        tk.Label(
            notes_header,
            text="DESCRIPTION (MARKDOWN)",
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(side="left")

        self.fill_button = FlatButton(
            notes_header,
            "Fill from commits",
            self.fill_from_commits,
            kind="ghost",
            font=FONT_UI_SMALL,
            tooltip='Add the commit messages since the previous tag, skipping ones like "Mods" or "Fixes"',
        )

        self.fill_button.pack(side="right")
        self.notes = self.build_notes(body)
        self.notes_status = self.status_label(body)
        self.notes_status.pack(fill="x", pady=(4, 8))
        row = tk.Frame(body, bg=Colors.panel)
        row.pack(fill="x")
        self.generate_toggle = CheckToggle(row, "Generate notes", tooltip=NOTES_HINT)
        self.generate_toggle.pack(side="left")
        self.draft_toggle = CheckToggle(row, "Draft", tooltip=DRAFT_HINT)
        self.draft_toggle.pack(side="left", padx=(8, 0))
        self.prerelease_toggle = CheckToggle(row, "Pre-release", tooltip=PRE_HINT)
        self.prerelease_toggle.pack(side="left", padx=(8, 0))
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", pady=(18, 0))

        self.create_button = FlatButton(
            buttons,
            "Create release",
            self.submit,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=18,
            pady=6,
        )

        self.create_button.pack(side="right")

        FlatButton(buttons, "Cancel", self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

        tk.Label(
            buttons,
            text="Ctrl+Enter creates",
            font=FONT_UI_SMALL,
            fg=Colors.text_faint,
            bg=Colors.panel,
        ).pack(side="left")

        self.bind("<Control-Return>", lambda _event: self.submit())

        # In the description, Ctrl+Enter must not also insert a line break (Text's <Return>).
        self.notes.bind("<Control-Return>", self.on_notes_submit)

        self.tag_entry.bind("<Return>", lambda _event: self.submit())
        self.name_entry.bind("<Return>", lambda _event: self.submit())

        # With a suggested tag, the name is the next thing to type.
        self.initial_focus = self.name_entry if setup.suggested_tag else self.tag_entry

        self.start_check()

    def on_notes_submit(self, _event: tk.Event[tk.Misc]) -> str:
        self.submit()
        return "break"

    def field_label(self, master: tk.Misc, text: str) -> None:
        tk.Label(
            master,
            text=text,
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

    def status_label(self, master: tk.Misc) -> tk.Label:
        return tk.Label(
            master,
            text="",
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
            justify="left",
            wraplength=520,
        )

    def build_notes(self, master: tk.Misc) -> tk.Text:
        """The description box: a framed, word-wrapped text with a thin scrollbar."""
        box = tk.Frame(master, bg=Colors.border)
        box.pack(fill="both", expand=True, pady=(4, 0))

        text = tk.Text(
            box,
            height=12,
            width=60,
            wrap="word",
            font=FONT_MONO,
            bg=Colors.input,
            fg=Colors.text,
            insertbackground=Colors.text_bright,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            undo=True,
        )

        scrollbar = ttk.Scrollbar(
            box,
            orient="vertical",
            command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        scrollbar.pack(side="right", fill="y")
        return text

    def set_status(self, label: tk.Label, text: str, kind: str) -> None:
        label.configure(text=text, fg=STATUS_KIND_COLORS.get(kind, Colors.text_dim))

    def close(self) -> None:
        # Background answers arriving after this are dropped (see self.closed).
        self.closed = True

        if self.check_job is not None:
            self.after_cancel(self.check_job)

        super().close()

    def tag(self) -> str:
        return self.tag_entry.value().strip()

    def notes_text(self) -> str:
        return self.notes.get("1.0", "end-1c")

    # ----- Tag checks -----

    def on_tag_key(self, event: tk.Event[tk.Misc]) -> None:
        """Check the tag again once typing pauses. Keys that don't edit it (Tab, arrows) are ignored."""
        if event.keysym in ("Return", "Escape") or self.tag() == self.last_tag:
            return

        self.last_tag = self.tag()

        if self.check_job is not None:
            self.after_cancel(self.check_job)

        # A pending answer would describe the old tag: drop it, and stop a Create
        # that was waiting for it (it would finish with a tag the user didn't confirm).
        self.check_serial += 1
        self.set_submitting(False)
        self.set_status(self.tag_status, "", "dim")
        self.check_job = self.after(CHECK_DELAY_MS, self.start_check)

    def start_check(self) -> None:
        """Check the tag in the background and show its state under the input."""
        self.check_job = None
        tag = self.tag()
        self.last_tag = tag

        if not tag:
            self.set_status(self.tag_status, "Type a tag name", "dim")
            return

        self.check_serial += 1
        serial = self.check_serial
        self.set_status(self.tag_status, "Checking the tag…", "dim")

        self.runner.run(
            lambda: self.check(tag),
            lambda result: self.on_checked(serial, result),
            lambda exc: self.on_check_failed(serial, exc),
        )

    def is_current(self, serial: int) -> bool:
        return not self.closed and serial == self.check_serial

    def on_checked(self, serial: int, result: TagCheck) -> None:
        if not self.is_current(serial):
            return

        text, kind = describe_check(result)
        self.set_status(self.tag_status, text, kind)

        if self.submitting:
            self.finish_submit(result)
        elif result.release is not None:
            self.adopt_release(result)

    def on_check_failed(self, serial: int, exc: Exception) -> None:
        if not self.is_current(serial):
            return

        text = f"Could not check the tag: {error_summary(exc)}"
        self.set_status(self.tag_status, text, "danger")
        self.set_submitting(False)

    def adopt_release(self, result: TagCheck) -> None:
        """Bring an existing release's content into the empty fields, since it's going to be edited."""
        release = result.release

        if release is None or self.name_entry.value() or self.notes_text().strip():
            return

        if release.name and release.name != result.tag:
            self.name_entry.set_value(release.name)

        self.notes.insert("1.0", release.body)
        self.draft_toggle.set_checked(release.draft)
        self.prerelease_toggle.set_checked(release.prerelease)
        self.set_status(self.notes_status, "Filled from the existing release", "dim")

    # ----- Fill from commits -----

    def fill_from_commits(self) -> None:
        tag = self.tag()
        self.fill_button.set_enabled(False)
        self.set_status(self.notes_status, "Reading the commits…", "dim")

        self.runner.run(
            lambda: self.load_notes(tag),
            self.on_notes,
            self.on_notes_failed,
        )

    def on_notes(self, notes: CommitNotes) -> None:
        if self.closed:
            return

        self.fill_button.set_enabled(True)
        text, kind = notes_status(notes)
        self.set_status(self.notes_status, text, kind)

        if not notes.text:
            return

        # Typed text is kept: the list goes after it.
        current = self.notes_text().rstrip()
        separator = "\n\n" if current else ""
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", f"{current}{separator}{notes.text}\n")
        self.notes.see("end")

    def on_notes_failed(self, exc: Exception) -> None:
        if self.closed:
            return

        self.fill_button.set_enabled(True)
        text = f"Could not read the commits: {error_summary(exc)}"
        self.set_status(self.notes_status, text, "danger")

    # ----- Create -----

    def set_submitting(self, submitting: bool) -> None:
        self.submitting = submitting
        self.create_button.set_enabled(not submitting)

    def submit(self) -> None:
        """Check the tag once more (it may have changed on GitHub), then finish_submit()."""
        if self.submitting:
            return

        if not self.tag():
            self.tag_entry.flash_error()
            return

        if self.check_job is not None:
            self.after_cancel(self.check_job)

        self.set_submitting(True)
        self.start_check()

    def finish_submit(self, result: TagCheck) -> None:
        """Close with the request, or stay open when the tag is invalid or editing is refused."""
        if not result.valid:
            self.set_submitting(False)
            return

        if result.release is not None:
            if not ask_confirm(self, confirms.edit_release(self.repo_name, result.tag)):
                self.set_submitting(False)
                return

            self.edit = True

        self.result = ReleaseRequest(
            tag=result.tag,
            name=self.name_entry.value().strip(),
            notes=self.notes_text().strip(),
            generate_notes=self.generate_toggle.checked,
            draft=self.draft_toggle.checked,
            prerelease=self.prerelease_toggle.checked,
        )

        self.close()

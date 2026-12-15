"""Text of the "Merge branch" dialog (gitesh/widgets/merge_dialog.py)."""

from __future__ import annotations

from gitesh.git import CommittedFile, MergePreview
from gitesh.widgets.merge_dialog import (
    can_merge,
    default_squash_message,
    list_lines,
    plan_text,
    push_hint,
    summary_text,
)


def make_preview(
    conflicts: list[str] | None, upstream: str | None = "origin/main"
) -> MergePreview:
    return MergePreview(
        source="feature",
        target="main",
        target_upstream=upstream,
        has_remote=True,
        count=3,
        commits=["bbb2222  Rename and edit", "aaa1111  Add a"],
        files=[CommittedFile("new.py", "R", "old.py"), CommittedFile("a.py", "A")],
        conflicts=conflicts,
    )


def test_summary_of_a_clean_merge() -> None:
    assert summary_text(make_preview([])) == (
        "3 commits touching 2 files. No conflicts.",
        "ok",
    )


def test_summary_with_conflicts() -> None:
    text, kind = summary_text(make_preview(["a.py"]))
    assert kind == "danger"
    assert "1 file would conflict" in text
    assert "Merge main into feature" in text


def test_summary_when_conflicts_cant_be_checked() -> None:
    text, kind = summary_text(make_preview(None))
    assert kind == "warning"
    assert "can't check for conflicts" in text


def test_summary_notes_about_the_remote() -> None:
    preview = make_preview([])
    preview.target_behind = 2
    text, kind = summary_text(preview)
    assert kind == "ok"
    assert text.endswith("main is 2 commits behind origin/main: it's updated first.")

    # An unreachable remote makes a clean verdict only a probable one.
    preview.fetch_error = "Could not resolve host"
    text, kind = summary_text(preview)
    assert kind == "warning"
    assert "Couldn't reach the remote (Could not resolve host)" in text


def test_diverged_main_branch_cant_be_merged_into() -> None:
    preview = make_preview([])
    assert can_merge(preview)
    preview.diverged = True
    preview.target_behind = 1
    text, kind = summary_text(preview)
    assert kind == "danger"
    assert "main and origin/main each have commits" in text
    assert "updated first" not in text
    assert not can_merge(preview)
    assert not can_merge(make_preview(["a.py"]))
    assert can_merge(make_preview(None))


def test_plan_and_push_hint() -> None:
    preview = make_preview([])
    assert "feature is merged into it" in plan_text(preview, squash=False)
    assert "as one new commit" in plan_text(preview, squash=True)
    assert "feature is kept" in plan_text(preview, squash=True)
    assert "updated from origin/main" in push_hint(preview)
    assert "published" in push_hint(make_preview([], upstream=None))


def test_default_squash_message() -> None:
    preview = make_preview([])
    assert default_squash_message(preview) == "Merge feature"

    # A single commit keeps its own subject.
    preview.count = 1
    preview.commits = ["aaa1111  Add a  thing"]
    assert default_squash_message(preview) == "Add a  thing"


def test_list_lines() -> None:
    text = "".join(part for part, _tag in list_lines(make_preview([])))

    assert text == (
        "COMMITS\n"
        "    bbb2222  Rename and edit\n"
        "    aaa1111  Add a\n"
        "    …and 1 more\n"
        "\n"
        "FILES\n"
        "    R  old.py → new.py\n"
        "    A  a.py\n"
    )


def test_list_lines_put_conflicts_first() -> None:
    parts = list_lines(make_preview(["a.py"]))
    assert parts[:2] == [("CONFLICTS\n", "heading"), ("    a.py\n", "conflict")]
    assert ("R", "status_R") in parts

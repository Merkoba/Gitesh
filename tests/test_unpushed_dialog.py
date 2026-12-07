"""Text of the "Unpushed commits" dialog (gitesh/widgets/unpushed_dialog.py)."""

from __future__ import annotations

from gitesh.git import CommittedFile, UnpushedCommit
from gitesh.widgets.unpushed_dialog import list_lines, push_hint_text, summary_text

COMMITS = [
    UnpushedCommit(
        "b" * 40,
        "bbb",
        "Rename and edit",
        "1 minute ago",
        [CommittedFile("new.py", "R", "old.py"), CommittedFile("a.py", "M")],
    ),
    UnpushedCommit("c" * 40, "ccc", "Merge", "2 minutes ago"),
    UnpushedCommit(
        "a" * 40, "aaa", "Add a", "1 hour ago", [CommittedFile("a.py", "A")]
    ),
]


def test_list_lines() -> None:
    layout = list_lines(COMMITS)
    parts = layout.parts

    assert "".join(text for text, _tag in parts) == (
        "bbb  Rename and edit  1 minute ago\n"
        "    R  old.py → new.py\n"
        "    M  a.py\n"
        "\n"
        "ccc  Merge  2 minutes ago\n"
        "    (no file changes)\n"
        "\n"
        "aaa  Add a  1 hour ago\n"
        "    A  a.py\n"
    )

    assert ("R", "status_R") in parts
    assert ("bbb", "sha") in parts

    # Text line -> (commit, file), for clicks: the merge has no file lines.
    assert layout.files == {2: (0, 0), 3: (0, 1), 9: (2, 0)}


def test_summary_text() -> None:
    # a.py is changed by two commits but counted once.
    assert summary_text(COMMITS, 300).startswith("3 commits touching 2 files. Newest")
    assert "only the newest 3" in summary_text(COMMITS, 3)
    assert summary_text([], 300).startswith("Nothing to push")


def test_push_hint_text() -> None:
    assert push_hint_text(COMMITS) == "3 commits touching 2 files:\na.py\nnew.py"

    assert push_hint_text(COMMITS, limit=1) == (
        "3 commits touching 2 files:\na.py\n… and 1 more"
    )

    assert push_hint_text([]) == ""

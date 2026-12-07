"""Git output parsing, and a few calls against a real temporary repository (gitesh/git.py)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gitesh import git
from gitesh.git import parse_status_v2, status_letter, web_url


@pytest.mark.parametrize(
    ("xy", "letter"),
    [(".M", "M"), ("M.", "M"), ("A.", "A"), (".A", "A"), (".D", "D"), ("R.", "R")],
)
def test_status_letter(xy: str, letter: str) -> None:
    assert status_letter(xy) == letter


# `git status --porcelain=v2 --branch -z` output, one NUL-separated token per item.
STATUS_TOKENS = (
    "# branch.oid abc123",
    "# branch.head main",
    "# branch.upstream origin/main",
    "# branch.ab +2 -1",
    "1 .M N... 100644 100644 100644 aaa bbb src/b.py",
    "2 R. N... 100644 100644 100644 aaa bbb R100 new name.py",
    "old name.py",
    "? Untracked.txt",
    "",
)


def test_parse_status_v2() -> None:
    status = parse_status_v2("\0".join(STATUS_TOKENS))
    assert (status.branch, status.upstream) == ("main", "origin/main")
    assert (status.ahead, status.behind, status.has_head) == (2, 1, True)
    assert status.head == "abc123"

    assert [(c.path, c.status, c.orig_path) for c in status.files] == [
        ("new name.py", "R", "old name.py"),
        ("src/b.py", "M", None),
        ("Untracked.txt", "U", None),
    ]


def test_parse_status_v2_initial_commit() -> None:
    status = parse_status_v2("# branch.oid (initial)\0# branch.head main\0")
    assert (status.has_head, status.head) == (False, "")


@pytest.mark.parametrize(
    ("remote", "page"),
    [
        ("git@github.com:user/repo.git", "https://github.com/user/repo"),
        ("https://token@github.com/user/repo.git", "https://github.com/user/repo"),
        ("ssh://git@host.org:2222/user/repo.git", "https://host.org/user/repo"),
        ("git://host.org/repo", "https://host.org/repo"),
        ("http://host.local/repo/", "http://host.local/repo"),
        ("/home/me/repo", None),
        ("C:/repos/thing", None),
        ("file:///srv/repo.git", None),
    ],
)
def test_web_url(remote: str, page: str | None) -> None:
    assert web_url(remote) == page


def run(repo: Path, *args: str) -> None:
    """Run a git command in a test repo, with a fixed identity."""

    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with one commit adding a.txt."""
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    run(tmp_path, "add", "a.txt")
    run(tmp_path, "commit", "-q", "-m", "First")
    return tmp_path


def test_get_status_and_history(repo: Path) -> None:
    (repo / "a.txt").write_text("one\nTWO\n")
    (repo / "b.txt").write_text("new\n")
    status = git.get_status(str(repo))
    assert status.error is None
    assert status.branch == "main"

    assert [(c.path, c.status) for c in status.files] == [
        ("a.txt", "M"),
        ("b.txt", "U"),
    ]

    history = git.file_history(str(repo), "a.txt")
    assert [entry.subject for entry in history] == ["First"]


def test_get_status_missing_folder(tmp_path: Path) -> None:
    assert git.get_status(str(tmp_path / "nope")).error == "Folder not found"


# `git log --format=COMMIT_LOG_FORMAT --name-status -M` output: a rename, a copy, a merge.
COMMIT_LOG = (
    "\x1eaaa111\x1faaa\x1fSecond\x1f2 minutes ago\n\n"
    "M\tsrc/a.py\nR087\told name.py\tnew name.py\nC075\tbase.py\tcopy.py\nT\tlink\n"
    "\x1ebbb222\x1fbbb\x1fMerge branch 'x'\x1f1 hour ago\n"
    "\x1eccc333\x1fccc\x1fFirst\x1f2 hours ago\n\n"
    "A\tsrc/a.py\nD\tgone.txt\n"
)


def test_parse_commit_files() -> None:
    commits = git.parse_commit_files(COMMIT_LOG)
    assert [c.subject for c in commits] == ["Second", "Merge branch 'x'", "First"]
    assert (commits[0].short, commits[0].date) == ("aaa", "2 minutes ago")

    assert [(f.status, f.path, f.orig_path) for f in commits[0].files] == [
        ("M", "src/a.py", None),
        ("R", "new name.py", "old name.py"),
        ("A", "copy.py", None),
        ("M", "link", None),
    ]

    assert commits[1].files == []

    assert [(f.status, f.path) for f in commits[2].files] == [
        ("A", "src/a.py"),
        ("D", "gone.txt"),
    ]

    assert git.unique_files(commits) == [
        "copy.py",
        "gone.txt",
        "link",
        "new name.py",
        "src/a.py",
    ]


def test_unpushed_commits(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    # Without any remote, every commit is unpushed.
    commits = git.unpushed_commits(str(repo), has_upstream=False)

    assert [(c.subject, [f.path for f in c.files]) for c in commits] == [
        ("First", ["a.txt"]),
    ]

    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    assert git.unpushed_commits(str(repo), has_upstream=True) == []

    (repo / "b.txt").write_text("b\n")
    run(repo, "add", "b.txt")
    run(repo, "commit", "-q", "-m", "Add b")
    (repo / "a.txt").write_text("changed\n")
    run(repo, "commit", "-q", "-am", "Change a")

    # Newest first, the order "Undo last commit" takes them back.
    commits = git.unpushed_commits(str(repo), has_upstream=True)

    assert [(c.subject, [f.path for f in c.files]) for c in commits] == [
        ("Change a", ["a.txt"]),
        ("Add b", ["b.txt"]),
    ]

    assert git.unpushed_count(str(repo), has_upstream=True) == 2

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
    assert history[0].timestamp > 0


def test_paths_are_not_patterns(repo: Path) -> None:
    """A file name with glob characters only matches itself (discard, diff, history)."""
    (repo / "file[1].txt").write_text("a\n")
    (repo / "file1.txt").write_text("b\n")
    run(repo, "add", ".")
    run(repo, "commit", "-q", "-m", "Second")
    (repo / "file[1].txt").write_text("a\nA\n")
    (repo / "file1.txt").write_text("b\nB\n")
    status = git.get_status(str(repo))
    change = status.find("file[1].txt")
    assert change is not None

    diff = git.working_diff(str(repo), change, change.path, True, 3)
    assert "file1.txt" not in diff

    assert [entry.path for entry in git.file_history(str(repo), "file[1].txt")] == [
        "file[1].txt"
    ]

    git.discard_changes(str(repo), [change], True)
    assert [c.path for c in git.get_status(str(repo)).files] == ["file1.txt"]
    assert (repo / "file1.txt").read_text() == "b\nB\n"


def test_ahead_count_without_upstream(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The cached ahead count follows new commits and remote branches that move."""
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    assert git.get_status(str(repo)).ahead == 1

    run(repo, "commit", "-q", "--allow-empty", "-m", "Second")
    assert git.get_status(str(repo)).ahead == 2

    # A remote branch gets the commits (like a fetch after someone pushed them), still no upstream.
    run(repo, "update-ref", "refs/remotes/origin/other", "HEAD")
    status = git.get_status(str(repo))
    assert (status.upstream, status.ahead) == (None, 0)


def test_unpushed_commits_on_a_branch_that_is_not_checked_out(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """A branch committed to and then left (back on main) is still reported."""
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    assert git.get_status(str(repo)).unpushed_branches == []

    # A branch at a pushed commit has nothing of its own to upload.
    run(repo, "switch", "-q", "-c", "feature")
    run(repo, "switch", "-q", "main")
    assert git.get_status(str(repo)).unpushed_branches == []

    run(repo, "switch", "-q", "feature")
    run(repo, "commit", "-q", "--allow-empty", "-m", "Work")
    status = git.get_status(str(repo))
    assert (status.ahead, status.unpushed_branches) == (1, [])

    run(repo, "switch", "-q", "main")
    status = git.get_status(str(repo))
    assert (status.ahead, status.unpushed_branches) == (0, ["feature"])

    run(repo, "push", "-q", "origin", "feature")
    assert git.get_status(str(repo)).unpushed_branches == []


def test_push_branch_that_is_not_checked_out(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """A branch is published, then pushed again, while main stays checked out."""
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    run(repo, "switch", "-q", "-c", "feature")
    run(repo, "commit", "-q", "--allow-empty", "-m", "Work")
    run(repo, "switch", "-q", "main")
    path = str(repo)
    feature = branch_names(path)["feature"]
    assert git.branch_push_target(path, feature) == ("origin", "feature", True)
    assert git.branch_unpushed_count(path, feature) == 1
    git.push_branch(path, feature)

    # Published and tracked, with main still checked out.
    feature = branch_names(path)["feature"]
    assert (feature.upstream, feature.track) == ("origin/feature", "")
    assert git.branch_unpushed_count(path, feature) == 0
    assert git.get_status(path).branch == "main"
    assert git.get_status(path).unpushed_branches == []

    run(repo, "switch", "-q", "feature")
    run(repo, "commit", "-q", "--allow-empty", "-m", "More")
    run(repo, "switch", "-q", "main")
    feature = branch_names(path)["feature"]
    assert git.branch_push_target(path, feature) == ("origin", "feature", False)
    assert git.branch_unpushed_count(path, feature) == 1
    git.push_branch(path, feature)
    assert branch_names(path)["feature"].track == ""
    url = git.head_commit_web_url(path, "refs/heads/feature")
    assert url is None or url.endswith(feature.sha)


def test_push_target_leaves_a_local_upstream_alone(repo: Path) -> None:
    run(repo, "remote", "add", "origin", "https://example.com/r.git")
    branch = git.Branch("topic", upstream="main", upstream_remote=".")
    assert git.branch_push_target(str(repo), branch) == ("origin", "topic", False)


# `git diff --numstat -z` output: a text file, a binary file and a rename.
NUMSTAT = "3\t1\tsrc/a.py\0-\t-\tlogo.png\x002\t0\t\0old name.py\0new name.py\0"


def test_parse_numstat() -> None:
    assert git.parse_numstat(NUMSTAT) == {
        "src/a.py": (3, 1),
        "logo.png": (None, None),
        "new name.py": (2, 0),
    }

    assert git.parse_numstat("") == {}


def test_count_file_lines(tmp_path: Path) -> None:
    (tmp_path / "text").write_bytes(b"one\ntwo\nthree")
    (tmp_path / "empty").write_bytes(b"")
    (tmp_path / "binary").write_bytes(b"\x89PNG\0\n\n")
    assert git.count_file_lines(tmp_path / "text") == 3
    assert git.count_file_lines(tmp_path / "empty") == 0
    assert git.count_file_lines(tmp_path / "binary") is None
    assert git.count_file_lines(tmp_path / "missing") is None


def line_counts(repo: Path) -> dict[str, tuple[int | None, int | None]]:
    """The (added, deleted) lines get_status() reports, by path."""
    status = git.get_status(str(repo))
    return {change.path: (change.added, change.deleted) for change in status.files}


def test_get_status_line_counts(repo: Path) -> None:
    (repo / "a.txt").write_text("one\nTWO\nthree\n")
    (repo / "b.txt").write_text("new\nfile\n")
    (repo / "c.bin").write_bytes(b"\0\1\2")
    status = git.get_status(str(repo))

    assert line_counts(repo) == {
        "a.txt": (2, 1),
        "b.txt": (2, 0),
        "c.bin": (None, None),
    }

    assert status.line_totals() == (4, 1)

    # An edit is counted again, although the list of changed files is the same.
    (repo / "a.txt").write_text("one\n")
    assert line_counts(repo)["a.txt"] == (0, 1)

    # Staging doesn't change the comparison with HEAD, and a deleted file loses all its lines.
    run(repo, "add", "b.txt")
    (repo / "a.txt").unlink()

    assert line_counts(repo) == {
        "a.txt": (0, 2),
        "b.txt": (2, 0),
        "c.bin": (None, None),
    }


def test_get_status_line_counts_before_the_first_commit(tmp_path: Path) -> None:
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    (tmp_path / "b.txt").write_text("three\n")
    run(tmp_path, "add", "a.txt")
    assert line_counts(tmp_path) == {"a.txt": (2, 0), "b.txt": (1, 0)}


def test_get_status_line_counts_of_a_rename(repo: Path) -> None:
    run(repo, "mv", "a.txt", "renamed.txt")
    (repo / "renamed.txt").write_text("one\ntwo\nthree\n")
    assert line_counts(repo) == {"renamed.txt": (1, 0)}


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


# `git log -z -M --numstat --format=ACTIVITY_LOG_FORMAT` output: a text file, a binary
# file and a rename; a merge without files; a commit with a malformed time (skipped).
ACTIVITY_LOG = (
    "\x1eaaa111\x1faaa\x1fSecond\x1fAna\x1fana@x\x1f1700000100\x00\n"
    "3\t1\tsrc/a.py\x00-\t-\tlogo.png\x002\t0\t\x00old name.py\x00new name.py\x00"
    "\x1ebbb222\x1fbbb\x1fMerge branch 'x'\x1fAna\x1fana@x\x1f1700000050\x00"
    "\x1eccc333\x1fccc\x1fBroken\x1fAna\x1fana@x\x1fsoon\x00"
)


def test_parse_activity_log() -> None:
    commits = git.parse_activity_log(ACTIVITY_LOG)
    assert [c.subject for c in commits] == ["Second", "Merge branch 'x'"]
    first = commits[0]

    assert (first.short, first.author, first.email, first.time) == (
        "aaa",
        "Ana",
        "ana@x",
        1700000100,
    )

    assert [(f.path, f.added, f.deleted, f.orig_path) for f in first.files] == [
        ("src/a.py", 3, 1, None),
        ("logo.png", None, None, None),
        ("new name.py", 2, 0, "old name.py"),
    ]

    assert first.totals() == (5, 1)
    assert commits[1].files == []


def test_parse_recent_tags() -> None:
    raw = "v3\x1f300\nv2\x1f200\nv1\x1f100\nbroken\x1f\n"

    assert [(tag.name, tag.time) for tag in git.parse_recent_tags(raw, 150)] == [
        ("v3", 300),
        ("v2", 200),
    ]


def test_recent_activity(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    run(repo, "config", "user.email", "t@t")
    run(repo, "tag", "v1")
    activity = git.recent_activity(str(repo), 0, 100)
    assert activity.user_email == "t@t"
    assert [tag.name for tag in activity.tags] == ["v1"]

    # Without any remote nothing counts as unpushed.
    assert [(c.subject, c.pushed, c.totals()) for c in activity.commits] == [
        ("First", True, (2, 0)),
    ]

    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    run(repo, "mv", "a.txt", "renamed.txt")
    run(repo, "commit", "-q", "-m", "Rename")
    activity = git.recent_activity(str(repo), 0, 100)

    assert [(c.subject, c.pushed) for c in activity.commits] == [
        ("Rename", False),
        ("First", True),
    ]

    assert [(f.path, f.orig_path) for f in activity.commits[0].files] == [
        ("renamed.txt", "a.txt")
    ]

    # Nothing in the window.
    future = git.recent_activity(str(repo), 2**32, 100)
    assert (future.commits, future.tags) == ([], [])


def test_valid_tag_name(repo: Path) -> None:
    for name in ["1200", "v1.2.0", "release/2026-12"]:
        assert git.valid_tag_name(str(repo), name), name

    for name in [
        "",
        "-v1",
        "two words",
        "a..b",
        "a//b",
        "end.",
        "x.lock",
        "a~1",
        "a:b",
    ]:
        assert not git.valid_tag_name(str(repo), name), name


def commit_file(repo: Path, name: str, message: str) -> None:
    (repo / name).write_text(message)
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", message)


def test_release_tag_helpers(repo: Path) -> None:
    path = str(repo)
    assert git.previous_tag(path, "HEAD") is None
    run(repo, "tag", "v1.0.0")
    first = git.tag_commit(path, "v1.0.0")
    commit_file(repo, "b.txt", "Add the b file")
    commit_file(repo, "c.txt", "Mods")
    run(repo, "tag", "-a", "v1.1.0", "-m", "Annotated")
    assert git.local_tag_exists(path, "v1.0.0")
    assert not git.local_tag_exists(path, "v9")

    # Annotated tags resolve to their commit, not to the tag object.
    head = git.run_git(path, ["rev-parse", "HEAD"]).strip()
    assert git.tag_commit(path, "v1.1.0") == head
    assert first != head

    # The previous tag skips the one being released.
    assert git.previous_tag(path, "HEAD") == "v1.1.0"
    assert git.previous_tag(path, "v1.1.0", "v1.1.0") == "v1.0.0"
    assert git.commit_subjects(path, "v1.0.0..v1.1.0", 10) == ["Mods", "Add the b file"]
    assert git.commit_subjects(path, "v1.0.0..v1.1.0", 1) == ["Mods"]


def branch_names(path: str) -> dict[str, git.Branch]:
    return {branch.name: branch for branch in git.list_branches(path).branches}


def test_branch_listing_and_recent_order(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    run(repo, "fetch", "-q", "origin")
    run(repo, "remote", "set-head", "origin", "main")
    run(repo, "branch", "feature")
    run(repo, "switch", "-q", "feature")
    run(repo, "switch", "-q", "main")
    path = str(repo)
    listing = git.list_branches(path)
    branches = {branch.name: branch for branch in listing.branches}

    # origin/HEAD is a symbolic ref and isn't listed.
    assert sorted(branches) == ["feature", "main", "origin/main"]
    assert branches["main"].current
    assert branches["main"].upstream == "origin/main"
    assert branches["main"].published_as() == "origin/main"
    assert branches["origin/main"].remote
    assert branches["feature"].upstream is None
    assert listing.recent[:2] == ["main", "feature"]


def test_parse_recent_checkouts() -> None:
    raw = (
        "checkout: moving from main to feature/x\n"
        "commit: Something\n"
        "checkout: moving from dev to main\n"
        "checkout: moving from main to feature/x\n"
    )

    assert git.parse_recent_checkouts(raw) == ["feature/x", "main"]


def test_switch_create_and_remote_branches(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    path = str(repo)
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "branch", "shared")
    run(repo, "push", "-q", "origin", "shared")
    run(repo, "branch", "-D", "shared")

    # Uncommitted changes come along to the new branch.
    (repo / "a.txt").write_text("changed\n")
    git.create_branch(path, "work")
    status = git.get_status(path)
    assert status.branch == "work"
    assert [change.path for change in status.files] == ["a.txt"]

    # A remote-only branch gets a local branch that tracks it.
    git.switch_branch(path, branch_names(path)["origin/shared"])
    status = git.get_status(path)
    assert (status.branch, status.upstream) == ("shared", "origin/shared")

    git.switch_branch(path, branch_names(path)["main"])
    assert git.get_status(path).branch == "main"


def test_rename_branch_drops_the_old_upstream(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    path = str(repo)
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    git.rename_branch(path, "main", "trunk")
    status = git.get_status(path)
    assert (status.branch, status.upstream) == ("trunk", None)

    # An upstream that is a local branch has nothing to do with the remote: it's kept.
    run(repo, "branch", "--track", "local-follow", "trunk")
    git.rename_branch(path, "local-follow", "follower")
    assert branch_names(path)["follower"].upstream == "trunk"

    # Unpublished branches rename the same way.
    run(repo, "branch", "side")
    git.rename_branch(path, "side", "other")
    assert "other" in branch_names(path)
    assert "side" not in branch_names(path)


def test_delete_info_counts_commits_found_nowhere_else(repo: Path) -> None:
    path = str(repo)
    run(repo, "branch", "merged")
    run(repo, "switch", "-q", "-c", "feature")
    commit_file(repo, "b.txt", "Only on feature")
    run(repo, "switch", "-q", "main")

    # A branch whose name prefixes another must not be hidden by --exclude.
    run(repo, "branch", "feature-2", "feature")

    assert git.branch_delete_info(path, "merged").unique_count == 0
    assert git.branch_delete_info(path, "feature").unique_count == 0
    run(repo, "branch", "-D", "feature-2")
    info = git.branch_delete_info(path, "feature")
    assert info.unique_count == 1
    assert info.unique_commits[0].endswith("Only on feature")

    # A tag keeps the commit, so nothing is lost. A tag named like the branch doesn't confuse the upstream.
    run(repo, "tag", "feature", "feature")
    run(repo, "branch", "--set-upstream-to=main", "feature")
    info = git.branch_delete_info(path, "feature")
    assert info.unique_count == 0
    assert info.upstream == "main"
    assert info.published_as is None


def test_delete_branch_only_when_unmoved_and_restore(repo: Path) -> None:
    path = str(repo)
    run(repo, "switch", "-q", "-c", "feature")
    commit_file(repo, "b.txt", "Feature work")
    run(repo, "switch", "-q", "main")
    info = git.branch_delete_info(path, "feature")

    # The branch moved after the check: it's not deleted.
    run(repo, "switch", "-q", "feature")
    commit_file(repo, "c.txt", "More work")
    run(repo, "switch", "-q", "main")

    with pytest.raises(ValueError, match="changed since it was checked"):
        git.delete_branch(path, "feature", info.sha)

    assert git.branch_sha(path, "feature") is not None
    info = git.branch_delete_info(path, "feature")
    git.delete_branch(path, "feature", info.sha)
    assert git.branch_sha(path, "feature") is None
    git.restore_branch(path, "feature", info.sha, info.upstream)
    assert git.branch_sha(path, "feature") == info.sha


def test_delete_info_of_a_missing_branch(repo: Path) -> None:
    with pytest.raises(ValueError, match="no branch named nope"):
        git.branch_delete_info(str(repo), "nope")


def feature_repo(repo: Path) -> str:
    """Give the repo an identity (merges commit) and a feature branch one commit ahead of main."""
    run(repo, "config", "user.name", "T")
    run(repo, "config", "user.email", "t@t")
    run(repo, "switch", "-q", "-c", "feature")
    commit_file(repo, "b.txt", "Feature work")
    return str(repo)


def add_remote(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bare remote named origin that main is pushed to and tracks."""
    remote = tmp_path_factory.mktemp("remote")
    run(remote, "init", "-q", "--bare", "-b", "main")
    run(repo, "remote", "add", "origin", str(remote))
    run(repo, "push", "-q", "-u", "origin", "main")
    return remote


def test_default_branch(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    path = str(repo)
    assert git.default_branch(path) == "main"

    # The remote's default branch wins over the usual names.
    run(repo, "branch", "trunk")
    add_remote(repo, tmp_path_factory)
    run(repo, "push", "-q", "origin", "trunk")
    run(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    assert git.default_branch(path) == "trunk"

    # ...unless there's no local branch of that name.
    run(repo, "branch", "-D", "trunk")
    assert git.default_branch(path) == "main"
    run(repo, "branch", "-m", "main", "work")
    assert git.default_branch(path) is None


def test_merge_preview_of_a_clean_merge(repo: Path) -> None:
    path = feature_repo(repo)
    run(repo, "mv", "a.txt", "renamed.txt")
    run(repo, "commit", "-q", "-m", "Rename a")
    preview = git.merge_preview(path, "feature")
    assert (preview.source, preview.target) == ("feature", "main")
    assert (preview.target_upstream, preview.has_remote) == (None, False)
    assert preview.count == 2

    assert [line.split("  ", 1)[1] for line in preview.commits] == [
        "Rename a",
        "Feature work",
    ]

    assert [(f.path, f.status, f.orig_path) for f in preview.files] == [
        ("b.txt", "A", None),
        ("renamed.txt", "R", "a.txt"),
    ]

    assert preview.conflicts == []


def test_merge_preview_finds_conflicts_without_touching_the_repo(repo: Path) -> None:
    path = feature_repo(repo)
    (repo / "a.txt").write_text("feature side\n")
    run(repo, "commit", "-q", "-am", "Edit a on feature")
    run(repo, "switch", "-q", "main")
    (repo / "a.txt").write_text("main side\n")
    run(repo, "commit", "-q", "-am", "Edit a on main")
    run(repo, "switch", "-q", "feature")
    head = git.branch_sha(path, "feature")
    preview = git.merge_preview(path, "feature")
    assert preview.conflicts == ["a.txt"]

    # Only what feature did since the split, not main's own edit.
    assert preview.count == 2
    assert sorted(f.path for f in preview.files) == ["a.txt", "b.txt"]
    assert git.current_branch(path) == "feature"
    assert git.branch_sha(path, "feature") == head
    assert git.get_status(path).files == []


def test_merge_preview_refusals(repo: Path) -> None:
    path = feature_repo(repo)

    with pytest.raises(git.MergeError, match="main is the main branch"):
        git.merge_preview(path, "main")

    # Nothing to merge is not an error: the count says it.
    run(repo, "branch", "same", "main")
    assert git.merge_preview(path, "same").count == 0
    run(repo, "branch", "-m", "main", "work")

    with pytest.raises(git.MergeError, match="no main or master"):
        git.merge_preview(path, "feature")


def test_merge_branch_keeps_the_branch_and_ends_on_target(repo: Path) -> None:
    path = feature_repo(repo)
    feature = git.branch_sha(path, "feature")
    git.merge_branch(path, "feature", "main", push_target=False)
    assert git.current_branch(path) == "main"
    assert git.branch_sha(path, "main") == feature
    assert git.branch_sha(path, "feature") == feature
    assert (repo / "b.txt").exists()


def test_merge_branch_backs_out_of_conflicts(repo: Path) -> None:
    path = feature_repo(repo)
    (repo / "a.txt").write_text("feature side\n")
    run(repo, "commit", "-q", "-am", "Edit a on feature")
    run(repo, "switch", "-q", "main")
    (repo / "a.txt").write_text("main side\n")
    run(repo, "commit", "-q", "-am", "Edit a on main")
    run(repo, "switch", "-q", "feature")
    main = git.branch_sha(path, "main")

    with pytest.raises(git.MergeError, match=r"conflicts with main in:\n\na\.txt"):
        git.merge_branch(path, "feature", "main", push_target=False)

    assert git.current_branch(path) == "feature"
    assert git.branch_sha(path, "main") == main
    assert git.get_status(path).files == []
    assert (repo / "a.txt").read_text() == "feature side\n"


def test_merge_branch_refuses_uncommitted_changes_and_detached_head(repo: Path) -> None:
    path = feature_repo(repo)
    (repo / "new.txt").write_text("untracked\n")

    with pytest.raises(git.MergeError, match="uncommitted changes"):
        git.merge_branch(path, "feature", "main", push_target=False)

    assert git.current_branch(path) == "feature"
    (repo / "new.txt").unlink()
    run(repo, "switch", "-q", "--detach")

    with pytest.raises(git.MergeError, match="detached"):
        git.merge_branch(path, "feature", "main", push_target=False)


def test_merge_branch_pulls_first_and_pushes(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = add_remote(repo, tmp_path_factory)
    path = feature_repo(repo)

    # Someone else pushed to main meanwhile: the merge must include it.
    other = tmp_path_factory.mktemp("other")
    run(other, "clone", "-q", str(remote), ".")
    commit_file(other, "c.txt", "From elsewhere")
    run(other, "push", "-q")
    assert git.merge_preview(path, "feature").target_upstream == "origin/main"
    git.merge_branch(path, "feature", "main", push_target=True)
    assert git.current_branch(path) == "main"
    assert (repo / "b.txt").exists()
    assert (repo / "c.txt").exists()
    status = git.get_status(path)
    assert (status.ahead, status.behind) == (0, 0)
    run(other, "pull", "-q")
    assert (other / "b.txt").exists()


def test_merge_branch_goes_back_when_the_pull_fails(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = add_remote(repo, tmp_path_factory)
    path = feature_repo(repo)
    main = git.branch_sha(path, "main")
    run(repo, "remote", "set-url", "origin", str(remote / "gone"))

    with pytest.raises(git.GitError):
        git.merge_branch(path, "feature", "main", push_target=True)

    assert git.current_branch(path) == "feature"
    assert git.branch_sha(path, "main") == main

    # Without the push the remote isn't needed at all.
    git.merge_branch(path, "feature", "main", push_target=False)
    assert git.current_branch(path) == "main"


def test_merge_branch_keeps_the_merge_when_the_push_fails(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    path = feature_repo(repo)
    run(repo, "remote", "add", "origin", str(tmp_path_factory.mktemp("x") / "gone"))

    with pytest.raises(git.MergeError, match="was merged into main, but pushing"):
        git.merge_branch(path, "feature", "main", push_target=True)

    assert git.current_branch(path) == "main"
    assert git.branch_sha(path, "main") == git.branch_sha(path, "feature")


def test_merge_commit_message_names_the_branch(repo: Path) -> None:
    path = feature_repo(repo)
    run(repo, "switch", "-q", "main")
    commit_file(repo, "c.txt", "Main moved on")
    run(repo, "switch", "-q", "feature")
    git.merge_branch(path, "feature", "main", push_target=False)
    commit = git.last_commit(path)
    assert commit is not None
    assert (commit.subject, commit.parents) == ("Merge branch 'feature'", 2)


def test_merge_branch_squashes_into_one_commit(repo: Path) -> None:
    path = feature_repo(repo)
    commit_file(repo, "c.txt", "More feature work")
    feature = git.branch_sha(path, "feature")
    git.merge_branch(path, "feature", "main", False, "The whole feature")
    commit = git.last_commit(path)
    assert commit is not None
    assert (commit.subject, commit.parents) == ("The whole feature", 1)
    assert git.current_branch(path) == "main"
    assert (repo / "b.txt").exists()
    assert (repo / "c.txt").exists()
    assert git.commit_count(path) == 2
    assert git.branch_sha(path, "feature") == feature
    assert git.get_status(path).files == []

    # Squashing the same branch again has nothing to add: taken back, not an empty commit.
    run(repo, "switch", "-q", "feature")
    main = git.branch_sha(path, "main")

    with pytest.raises(git.MergeError, match="nothing to squash"):
        git.merge_branch(path, "feature", "main", False, "Again")

    assert git.current_branch(path) == "feature"
    assert git.branch_sha(path, "main") == main


def test_squash_backs_out_of_conflicts(repo: Path) -> None:
    path = feature_repo(repo)
    (repo / "a.txt").write_text("feature side\n")
    run(repo, "commit", "-q", "-am", "Edit a on feature")
    run(repo, "switch", "-q", "main")
    (repo / "a.txt").write_text("main side\n")
    run(repo, "commit", "-q", "-am", "Edit a on main")
    run(repo, "switch", "-q", "feature")
    main = git.branch_sha(path, "main")

    with pytest.raises(git.MergeError, match="conflicts with main"):
        git.merge_branch(path, "feature", "main", False, "Squashed")

    assert git.current_branch(path) == "feature"
    assert git.branch_sha(path, "main") == main
    assert git.get_status(path).files == []
    run(repo, "switch", "-q", "main")
    assert not (repo / "b.txt").exists()
    assert git.get_status(path).files == []


def push_from_elsewhere(
    remote: Path, tmp_path_factory: pytest.TempPathFactory, name: str
) -> None:
    """Another clone commits a file to main and pushes it."""
    other = tmp_path_factory.mktemp("other")
    run(other, "clone", "-q", str(remote), ".")
    commit_file(other, name, f"Add {name} elsewhere")
    run(other, "push", "-q")


def test_merge_preview_fetches_and_compares_with_the_remote(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = add_remote(repo, tmp_path_factory)
    path = feature_repo(repo)

    # Elsewhere, main got the same file feature adds: only a fetch can show the conflict.
    push_from_elsewhere(remote, tmp_path_factory, "b.txt")
    stale = git.merge_preview(path, "feature", fetch=False)
    assert (stale.target_behind, stale.conflicts) == (0, [])
    preview = git.merge_preview(path, "feature")
    assert (preview.target_behind, preview.diverged) == (1, False)
    assert preview.fetch_error is None
    assert preview.conflicts == ["b.txt"]

    # The local main wasn't moved by looking.
    assert git.upstream_gap(path, "main", "origin/main") == (0, 1)


def test_merge_preview_when_the_remote_cant_be_reached_or_diverged(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = add_remote(repo, tmp_path_factory)
    path = feature_repo(repo)
    push_from_elsewhere(remote, tmp_path_factory, "c.txt")
    run(repo, "fetch", "-q")
    run(repo, "remote", "set-url", "origin", str(remote / "gone"))
    preview = git.merge_preview(path, "feature")
    assert preview.fetch_error
    assert (preview.target_behind, preview.diverged, preview.count) == (1, False, 1)

    # A local commit on main too: neither side can be fast-forwarded to the other.
    run(repo, "switch", "-q", "main")
    commit_file(repo, "d.txt", "Local only")
    run(repo, "switch", "-q", "feature")
    preview = git.merge_preview(path, "feature", fetch=False)
    assert preview.diverged

    with pytest.raises(git.MergeError, match="each have commits the other doesn't"):
        git.merge_branch(path, "feature", "main", push_target=False)

    assert git.current_branch(path) == "feature"


def test_merge_branch_updates_main_without_the_network_when_not_pushing(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    remote = add_remote(repo, tmp_path_factory)
    path = feature_repo(repo)
    push_from_elsewhere(remote, tmp_path_factory, "c.txt")
    run(repo, "fetch", "-q")
    run(repo, "remote", "set-url", "origin", str(remote / "gone"))

    # A pull configured to rebase must not matter: main is only fast-forwarded.
    run(repo, "config", "pull.rebase", "true")
    git.merge_branch(path, "feature", "main", push_target=False)
    assert (repo / "b.txt").exists()
    assert (repo / "c.txt").exists()
    assert git.upstream_gap(path, "main", "origin/main")[1] == 0


def test_merge_preview_of_a_missing_branch(repo: Path) -> None:
    with pytest.raises(git.MergeError, match="no local branch named nope"):
        git.merge_preview(str(repo), "nope")


def test_remote_info_and_set_remote_url(repo: Path, tmp_path: Path) -> None:
    path = str(repo)
    old = tmp_path / "old.git"
    new = tmp_path / "new.git"
    old.mkdir()
    new.mkdir()
    run(old, "init", "-q", "--bare")
    run(new, "init", "-q", "--bare")

    # No remote yet: the URL adds origin.
    info = git.remote_info(path)
    assert info == git.RemoteInfo("origin", "", exists=False)
    git.set_remote_url(path, info, str(old))
    run(repo, "push", "-q", "-u", "origin", "main")
    info = git.remote_info(path)
    assert info == git.RemoteInfo("origin", str(old))

    # Changing it keeps the remote and the branch tracking it.
    git.set_remote_url(path, info, str(new))
    assert git.remote_info(path).url == str(new)
    assert git.get_status(path).upstream == "origin/main"
    git.fetch_remote(path, "origin")

    # Setting a URL contacts nothing: one that leads nowhere only fails when fetched.
    git.set_remote_url(path, info, str(tmp_path / "missing.git"))

    with pytest.raises(git.GitError):
        git.fetch_remote(path, "origin")


def test_remote_info_prefers_origin(repo: Path) -> None:
    run(repo, "remote", "add", "backup", "https://example.com/backup.git")
    assert git.remote_info(str(repo)).name == "backup"
    run(repo, "remote", "add", "origin", "https://example.com/main.git")
    assert git.remote_info(str(repo)).url == "https://example.com/main.git"


@pytest.mark.parametrize(
    ("url", "usable"),
    [
        ("git@github.com:user/glue.git", True),
        ("https://github.com/user/glue", True),
        ("/srv/git/glue.git", True),
        ("", False),
        ("https://github.com/user/my repo", False),
        ("--upload-pack=evil", False),
    ],
)
def test_remote_url_problem(url: str, usable: bool) -> None:
    assert (git.remote_url_problem(url) is None) == usable

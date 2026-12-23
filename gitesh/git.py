"""Thin wrapper around the git command line.

Every function here is blocking and meant to run in a background thread
(see tasks.TaskRunner). Nothing in this module touches Tk.
"""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from gitesh.system import NO_WINDOW_FLAGS
from gitesh.text import error_summary

# Hash of git's empty tree, used as the "before" side when there is no parent.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# Seconds before network operations (push, pull, fetch) are abandoned.
NETWORK_TIMEOUT = 300

# Max arguments per git call when passing many paths at once.
PATH_CHUNK = 200

# Ahead counts of branches without an upstream, per repo: ((HEAD sha, remote branch tips), count).
# Counting walks the history, so it only runs again when HEAD or a remote branch moves.
# Status checks of several repos run in parallel threads, hence the lock.
ahead_cache: dict[str, tuple[tuple[str, str], int]] = {}
ahead_cache_lock = threading.Lock()

# Other branches with unpushed commits, per repo: ((HEAD sha, branch tips), names).
# Like the ahead count, only looked up again when a local or remote branch moves.
unpushed_branches_cache: dict[str, tuple[tuple[str, str], list[str]]] = {}

# Untracked files are read to count their lines: bigger ones get no counts.
MAX_COUNT_BYTES = 2_000_000

# Like git, a file with a NUL byte in its first bytes is taken as binary.
BINARY_CHECK_BYTES = 8000

# (added, deleted) lines of a file, None for the counts that aren't known (binary files).
type LineCounts = tuple[int | None, int | None]

# Line counts of the changed files, per repo: (HEAD sha + the files' state keys, counts by path).
# Counting diffs every changed file, so it only runs again when one of them (or HEAD) changes.
line_counts_cache: dict[str, tuple[tuple[object, ...], dict[str, LineCounts]]] = {}
line_counts_lock = threading.Lock()


class GitError(Exception):
    """A git command failed. Holds the arguments and git's output."""

    def __init__(self, args: list[str], output: str, code: int) -> None:
        super().__init__(output.strip() or f"git exited with code {code}")
        self.git_args = args
        self.output = output.strip()
        self.code = code

    def command(self) -> str:
        """The failed command, for error messages."""
        return "git " + " ".join(self.git_args)


@dataclass
class FileChange:
    """A changed file in the working tree.

    status is one letter: M modified, A added, D deleted, R renamed,
    U untracked, C conflict. mtime_ns/size let the UI notice edits to a
    file whose status letter didn't change. added/deleted are the changed
    line counts against HEAD (None when unknown: binary or very large files).
    """

    path: str
    status: str
    orig_path: str | None = None
    mtime_ns: int = 0
    size: int = -1
    added: int | None = None
    deleted: int | None = None

    def state_key(self) -> tuple[object, ...]:
        """Everything that, when changed, means the diff must be reloaded."""
        return (self.path, self.status, self.orig_path, self.mtime_ns, self.size)


@dataclass
class RepoStatus:
    """Snapshot of a repository: branch, ahead/behind counts and changed files."""

    branch: str = ""
    upstream: str | None = None
    ahead: int = 0
    behind: int = 0
    has_remote: bool = False
    has_head: bool = True

    # Sha of HEAD ("" before the first commit).
    head: str = ""

    # Local branches, other than the checked out one, with commits that no remote branch has.
    unpushed_branches: list[str] = field(default_factory=list)

    files: list[FileChange] = field(default_factory=list)
    error: str | None = None

    def find(self, path: str) -> FileChange | None:
        """Return the change for a path (matching the old path of renames too)."""
        for change in self.files:
            if path in (change.path, change.orig_path):
                return change

        return None

    def line_totals(self) -> tuple[int, int]:
        """Added and deleted lines of every changed file (files without counts add nothing)."""
        added = sum(change.added or 0 for change in self.files)
        deleted = sum(change.deleted or 0 for change in self.files)
        return added, deleted


@dataclass
class HistoryEntry:
    """A commit that touched a file, with the file's path at that commit.

    date is relative ("3 days ago"), timestamp the unix author time.
    """

    commit: str
    short: str
    subject: str
    author: str
    date: str
    timestamp: int
    parent: str | None
    path: str
    old_path: str


def git_env(optional_locks: bool) -> dict[str, str]:
    """Environment for git: never prompt, stable English output."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"

    # Paths after "--" are file names, not patterns: without this, discarding
    # "file[1].txt" would also discard "file1.txt" (and diffs would mix them).
    env["GIT_LITERAL_PATHSPECS"] = "1"

    # Background status checks must not take the index lock, otherwise they
    # could make the user's own git commands fail with "index.lock exists".
    if not optional_locks:
        env["GIT_OPTIONAL_LOCKS"] = "0"

    return env


def run_git(
    repo: str,
    args: list[str],
    *,
    ok_codes: tuple[int, ...] = (0,),
    timeout: float | None = None,
    optional_locks: bool = True,
) -> str:
    """Run git inside repo and return stdout as text. Raises GitError on failure."""

    output = run_git_bytes(
        repo,
        args,
        ok_codes=ok_codes,
        timeout=timeout,
        optional_locks=optional_locks,
    )

    return output.decode("utf-8", errors="replace")


def run_git_bytes(
    repo: str,
    args: list[str],
    *,
    ok_codes: tuple[int, ...] = (0,),
    timeout: float | None = None,
    optional_locks: bool = True,
) -> bytes:
    """Run git inside repo and return stdout untouched (binary content). Raises GitError on failure."""
    command = ["git", "-c", "core.quotepath=false", "-c", "color.ui=never", *args]

    try:
        proc = subprocess.run(
            command,
            cwd=repo,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=git_env(optional_locks),
            timeout=timeout,
            check=False,
            creationflags=NO_WINDOW_FLAGS,
            # A new session has no controlling terminal: ssh can't wait on a passphrase or
            # host-key prompt in the terminal Gitesh was started from (the push would hang
            # until NETWORK_TIMEOUT). It uses SSH_ASKPASS or fails at once instead. POSIX only.
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(args, f"Timed out after {timeout:g} seconds", -1) from exc
    except OSError as exc:
        raise GitError(args, str(exc), -1) from exc

    if proc.returncode not in ok_codes:
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        raise GitError(args, f"{stderr}\n{stdout}", proc.returncode)

    return proc.stdout


def chunks(items: list[str]) -> list[list[str]]:
    """Split a list of paths into command-line sized groups."""

    return [
        items[index : index + PATH_CHUNK] for index in range(0, len(items), PATH_CHUNK)
    ]


def status_letter(xy: str) -> str:
    """Collapse git's two-letter XY status into a single letter."""

    if "R" in xy or "C" in xy[:1]:
        return "R"

    # "A." / "AM" / "AD" are staged new files, ".A" is an intent-to-add (git add -N).
    if "A" in xy:
        return "A"

    if "D" in xy:
        return "D"

    return "M"


def parse_status_v2(raw: str) -> RepoStatus:
    """Parse `git status --porcelain=v2 --branch -z` output."""
    status = RepoStatus()
    tokens = raw.split("\0")
    index = 0

    while index < len(tokens):
        entry = tokens[index]
        index += 1

        if entry.startswith("# branch.oid"):
            status.has_head = not entry.endswith("(initial)")
            status.head = entry[len("# branch.oid ") :] if status.has_head else ""
        elif entry.startswith("# branch.head "):
            status.branch = entry[len("# branch.head ") :]
        elif entry.startswith("# branch.upstream "):
            status.upstream = entry[len("# branch.upstream ") :]
        elif entry.startswith("# branch.ab "):
            ahead, behind = entry[len("# branch.ab ") :].split()
            status.ahead = abs(int(ahead))
            status.behind = abs(int(behind))
        elif entry.startswith("1 "):
            parts = entry.split(" ", 8)

            status.files.append(
                FileChange(path=parts[8], status=status_letter(parts[1]))
            )
        elif entry.startswith("2 "):
            # Renames carry the original path as the next NUL-separated token.
            parts = entry.split(" ", 9)

            orig = tokens[index] if index < len(tokens) else None
            index += 1
            status.files.append(FileChange(path=parts[9], status="R", orig_path=orig))
        elif entry.startswith("u "):
            parts = entry.split(" ", 10)
            status.files.append(FileChange(path=parts[10], status="C"))
        elif entry.startswith("? "):
            status.files.append(FileChange(path=entry[2:], status="U"))

    status.files.sort(key=lambda change: change.path.lower())
    return status


def get_status(repo: str) -> RepoStatus:
    """Collect the status of a repository. Errors are reported in .error."""
    if not Path(repo).is_dir():
        return RepoStatus(error="Folder not found")

    try:
        raw = run_git(
            repo,
            ["status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all"],
            optional_locks=False,
        )
    except GitError as exc:
        return RepoStatus(error=exc.output.splitlines()[0] if exc.output else str(exc))

    status = parse_status_v2(raw)

    # Without an upstream, count the commits that no remote branch has yet.
    try:
        if status.upstream is not None:
            status.has_remote = True
        else:
            status.has_remote = bool(
                run_git(repo, ["remote"], optional_locks=False).strip()
            )

            if status.has_remote and status.has_head:
                status.ahead = unpublished_count(repo, status.head)

        if status.has_remote and status.has_head:
            status.unpushed_branches = other_unpushed_branches(
                repo, status.branch, status.head
            )
    except (GitError, ValueError):
        pass

    for change in status.files:
        try:
            info = (Path(repo) / change.path).lstat()
            change.mtime_ns = info.st_mtime_ns
            change.size = info.st_size
        except OSError:
            pass

    fill_line_counts(repo, status)
    return status


def parse_numstat(raw: str) -> dict[str, LineCounts]:
    """Parse `git diff --numstat -z` output into (added, deleted) by path.

    Every entry ends with a NUL ("added\\tdeleted\\tpath"). Renames leave the
    path empty and follow with two more NUL-ended entries, the old path and the
    new one: they're stored under the new path. Binary files have "-" counts.
    """
    counts: dict[str, LineCounts] = {}
    tokens = raw.split("\0")
    index = 0

    while index < len(tokens):
        parts = tokens[index].split("\t", 2)
        index += 1

        if len(parts) < 3:
            continue

        path = parts[2]

        if not path:
            if index + 1 >= len(tokens):
                break

            path = tokens[index + 1]
            index += 2

        counts[path] = (parse_numstat_count(parts[0]), parse_numstat_count(parts[1]))

    return counts


def count_file_lines(path: Path) -> int | None:
    """Lines of a file as git counts them, or None when binary, too large or unreadable."""
    try:
        # Git stores a link as one line: its target.
        if path.is_symlink():
            return 1

        if path.stat().st_size > MAX_COUNT_BYTES:
            return None

        data = path.read_bytes()
    except OSError:
        return None

    if b"\0" in data[:BINARY_CHECK_BYTES]:
        return None

    # A last line without a newline at its end is still a line.
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def working_line_counts(repo: str, status: RepoStatus) -> dict[str, LineCounts]:
    """Added / deleted lines of every changed file against HEAD, by path.

    Tracked files come from one `git diff --numstat` (the same comparison the
    diff view shows). Untracked files aren't in it: all their lines are added.
    """
    counts: dict[str, LineCounts] = {}

    if any(change.status != "U" for change in status.files):
        base = "HEAD" if status.has_head else EMPTY_TREE
        args = ["diff", "--no-ext-diff", "-M", "--numstat", "-z", base]
        counts = parse_numstat(run_git(repo, args, optional_locks=False))

    for change in status.files:
        if change.status == "U":
            lines = count_file_lines(Path(repo) / change.path)
            counts[change.path] = (lines, None if lines is None else 0)

    return counts


def fill_line_counts(repo: str, status: RepoStatus) -> None:
    """Set added / deleted on the changed files, counting only when something changed.

    The files' state keys (status, mtime, size) and HEAD tell whether the last
    counts still hold, so a poll that finds nothing new costs no extra git call.
    """
    if not status.files:
        return

    key = (status.head, *(change.state_key() for change in status.files))

    with line_counts_lock:
        cached = line_counts_cache.get(repo)

    if cached is not None and cached[0] == key:
        counts = cached[1]
    else:
        try:
            counts = working_line_counts(repo, status)
        except GitError:
            return

        with line_counts_lock:
            line_counts_cache[repo] = (key, counts)

    for change in status.files:
        change.added, change.deleted = counts.get(change.path, (None, None))


def unpublished_count(repo: str, head: str) -> int:
    """Commits on HEAD that no remote branch has, cached until HEAD or a remote branch moves.

    Listing the remote branch tips is cheap. The count can walk the whole history
    (a remote that was never fetched), so it isn't repeated on every poll.
    """
    tips = run_git(
        repo,
        ["for-each-ref", "--format=%(objectname)", "refs/remotes"],
        optional_locks=False,
    )

    key = (head, tips)

    with ahead_cache_lock:
        cached = ahead_cache.get(repo)

    if cached is not None and cached[0] == key:
        return cached[1]

    count = run_git(
        repo,
        ["rev-list", "--count", "HEAD", "--not", "--remotes"],
        optional_locks=False,
    )

    value = int(count.strip() or 0)

    with ahead_cache_lock:
        ahead_cache[repo] = (key, value)

    return value


def other_unpushed_branches(repo: str, current: str, head: str) -> list[str]:
    """Local branches, other than the checked out one, with commits that no remote branch has.

    Work committed on a branch that isn't checked out (made by a tool, or left behind
    after switching back) is invisible otherwise: the card only shows the current
    branch, and Push only uploads that one. Cached until a branch or HEAD moves.
    """
    tips = run_git(
        repo,
        [
            "for-each-ref",
            "--format=%(objectname) %(refname)",
            "refs/heads",
            "refs/remotes",
        ],
        optional_locks=False,
    )

    key = (head, tips)

    with ahead_cache_lock:
        cached = unpushed_branches_cache.get(repo)

    if cached is not None and cached[0] == key:
        return cached[1]

    # A branch is unpushed when its tip is among the commits no remote branch reaches.
    raw = run_git(
        repo, ["rev-list", "--branches", "--not", "--remotes"], optional_locks=False
    )

    unpushed = set(raw.split())
    names: list[str] = []

    for line in tips.splitlines():
        sha, _, ref = line.partition(" ")
        name = ref.removeprefix("refs/heads/")

        if name != ref and name != current and sha in unpushed:
            names.append(name)

    with ahead_cache_lock:
        unpushed_branches_cache[repo] = (key, names)

    return names


def repo_toplevel(path: str) -> str | None:
    """Return the repository root containing path, or None if not a repo."""
    try:
        return run_git(path, ["rev-parse", "--show-toplevel"]).strip() or None
    except GitError:
        return None


def preferred_remote(repo: str) -> str:
    """The remote to push to: origin if present, else the first one."""
    remotes = run_git(repo, ["remote"]).split()

    if not remotes:
        raise GitError(["remote"], "This repository has no remote configured.", 1)

    return "origin" if "origin" in remotes else remotes[0]


def web_url(remote_url: str) -> str | None:
    """Turn a remote URL into the https page of the repository, if it looks like one.

    Handles scp-like SSH (git@host:user/repo.git), ssh:// / git:// URLs and
    http(s) URLs with credentials. Local paths and file:// URLs give None.
    """
    url = remote_url.strip()

    if url.startswith(("http://", "https://", "ssh://", "git://", "git+ssh://")):
        scheme, rest = url.split("://", 1)
        host, _, path = rest.partition("/")

        # Drop credentials, and the port of SSH URLs (it isn't the web port).
        host = host.rpartition("@")[2]

        if not scheme.startswith("http"):
            host = host.split(":")[0]
            scheme = "https"
    elif (
        "://" not in url
        and ":" in url
        and "/" not in url.partition(":")[0]
        and len(url.partition(":")[0]) > 1
    ):
        # scp-like syntax: [user@]host:path (a single letter before ":" is a Windows drive, like C:/repos)
        host, _, path = url.partition(":")

        host = host.rpartition("@")[2]
        scheme = "https"
    else:
        return None

    path = path.strip("/").removesuffix(".git")

    if not host or not path:
        return None

    return f"{scheme}://{host}/{path}"


def remote_web_url(repo: str) -> str:
    """Web page of the preferred remote. Raises GitError if there is none."""
    remote = preferred_remote(repo)
    url = run_git(repo, ["remote", "get-url", remote]).strip()
    page = web_url(url)

    if page is None:
        raise GitError(
            ["remote", "get-url", remote], f"The remote URL has no web page: {url}", 1
        )

    return page


@dataclass
class RemoteInfo:
    """The remote that "Remote URL…" edits. exists is False when the repo has no remote yet."""

    name: str
    url: str = ""
    exists: bool = True


def remote_info(repo: str) -> RemoteInfo:
    """The preferred remote and its URL, or a not yet existing "origin" for a repo without remotes."""
    remotes = run_git(repo, ["remote"]).split()

    if not remotes:
        return RemoteInfo("origin", exists=False)

    name = "origin" if "origin" in remotes else remotes[0]
    return RemoteInfo(name, run_git(repo, ["remote", "get-url", name]).strip())


def remote_url_problem(url: str) -> str | None:
    """Why a typed remote URL can't be used, or None if it looks usable.

    Only catches what git would misread: whether the URL leads anywhere is
    found out by fetching from it.
    """
    if not url:
        return "The remote URL is empty"

    if any(char.isspace() for char in url):
        return "A remote URL can't have spaces"

    if url.startswith("-"):
        return "A remote URL can't start with a dash"

    return None


def set_remote_url(repo: str, info: RemoteInfo, url: str) -> None:
    """Point a remote at another URL, adding the remote if the repo doesn't have it yet.

    Local only: nothing is contacted. Branches keep tracking the remote by name.
    """
    if info.exists:
        run_git(repo, ["remote", "set-url", info.name, url])
    else:
        run_git(repo, ["remote", "add", info.name, url])


def fetch_remote(repo: str, name: str) -> None:
    """Fetch one remote, pruning deleted branches."""
    run_git(repo, ["fetch", "--prune", name], timeout=NETWORK_TIMEOUT)


def head_commit_web_url(repo: str, ref: str = "HEAD") -> str | None:
    """Web page of the HEAD commit (or ref's) on the preferred remote, or None if there is none.

    Uses the /commit/<sha> path, which GitHub, Gitea/Forgejo and Codeberg serve
    directly and GitLab redirects to its /-/commit/<sha> page.
    """
    try:
        sha = run_git(repo, ["rev-parse", "--verify", f"{ref}^{{commit}}"]).strip()
        return f"{remote_web_url(repo)}/commit/{sha}"
    except GitError:
        return None


@dataclass
class LastCommit:
    """The HEAD commit, as seen by "Undo last commit"."""

    sha: str
    short: str
    subject: str
    parents: int
    pushed: bool


def last_commit(repo: str) -> LastCommit | None:
    """Describe HEAD, or return None when the repository has no commits yet.

    pushed means some remote-tracking branch already contains it (as of the
    last fetch), so undoing it would rewrite published history.
    """

    raw = run_git(
        repo, ["log", "-1", "--format=%H%x00%h%x00%P%x00%s", "HEAD"], ok_codes=(0, 128)
    )

    if not raw.strip():
        return None

    sha, short, parents, subject = raw.rstrip("\n").split("\x00", 3)
    pushed = bool(run_git(repo, ["branch", "-r", "--contains", sha]).strip())

    return LastCommit(
        sha=sha,
        short=short,
        subject=subject,
        parents=len(parents.split()),
        pushed=pushed,
    )


def undo_last_commit(repo: str, sha: str) -> None:
    """Remove the HEAD commit, keeping its changes in the working tree (git reset HEAD~1).

    sha is the commit the user confirmed: if HEAD moved since then, nothing is done.
    """

    head = run_git(repo, ["rev-parse", "HEAD"]).strip()

    if head != sha:
        raise GitError(
            ["reset", "HEAD~1"],
            "The last commit changed in the meantime. Nothing was undone.",
            1,
        )

    run_git(repo, ["reset", "--mixed", f"{sha}~1"])


def commit_all(repo: str, message: str) -> None:
    """Stage everything (including untracked files) and commit."""
    run_git(repo, ["add", "-A"])
    run_git(repo, ["commit", "-m", message])


def unpushed_count(repo: str, has_upstream: bool) -> int:
    """Commits on HEAD that the upstream (or, without one, any remote branch) doesn't have yet.

    Asked right before pushing or tagging, since a status snapshot can predate a commit.
    """

    args = ["rev-list", "--count", *unpushed_range(has_upstream)]

    try:
        return int(run_git(repo, args).strip() or 0)
    except (GitError, ValueError):
        return 0


@dataclass
class CommittedFile:
    """A file changed by a commit. status is M, A, D or R (copies count as added)."""

    path: str
    status: str
    orig_path: str | None = None


@dataclass
class UnpushedCommit:
    """A commit that isn't on the remote yet, with the files it changed."""

    sha: str
    short: str
    subject: str
    date: str
    files: list[CommittedFile] = field(default_factory=list)


def unpushed_range(has_upstream: bool) -> list[str]:
    """Revision arguments for the commits on HEAD that aren't pushed yet."""
    return ["@{upstream}..HEAD"] if has_upstream else ["HEAD", "--not", "--remotes"]


def parse_name_status(raw: str) -> list[CommittedFile]:
    """Parse `--name-status` lines ("M<TAB>path", "R100<TAB>old<TAB>new") into files."""
    files: list[CommittedFile] = []

    for line in raw.splitlines():
        parts = line.split("\t")

        if len(parts) < 2 or not parts[0]:
            continue

        # R100 / C75 carry a similarity score and two paths (old, new).
        code = parts[0][0]

        if code in "RC" and len(parts) >= 3:
            status = "R" if code == "R" else "A"
            orig = parts[1] if code == "R" else None
            files.append(CommittedFile(parts[2], status, orig))
        else:
            status = code if code in "MAD" else "M"
            files.append(CommittedFile(parts[1], status))

    return files


def parse_commit_files(raw: str) -> list[UnpushedCommit]:
    """Parse `git log --format=COMMIT_LOG_FORMAT --name-status` output."""
    commits: list[UnpushedCommit] = []

    for chunk in raw.split("\x1e")[1:]:
        header, _, rest = chunk.partition("\n")
        fields = header.split("\x1f")

        if len(fields) < 4:
            continue

        commit = UnpushedCommit(
            sha=fields[0], short=fields[1], subject=fields[2], date=fields[3]
        )

        commit.files = parse_name_status(rest)
        commits.append(commit)

    return commits


# Header of each commit for parse_commit_files(): sha, short sha, subject, relative date.
COMMIT_LOG_FORMAT = "%x1e%H%x1f%h%x1f%s%x1f%ar"


def unpushed_commits(
    repo: str, has_upstream: bool, limit: int = 300
) -> list[UnpushedCommit]:
    """Commits not pushed yet (newest first, the order "Undo last commit" takes them).

    Merge commits are listed without files (git shows no diff for them by default).
    """

    raw = run_git(
        repo,
        [
            "log",
            "-M",
            f"--max-count={limit}",
            f"--format={COMMIT_LOG_FORMAT}",
            "--name-status",
            *unpushed_range(has_upstream),
        ],
    )

    return parse_commit_files(raw)


def unique_files(commits: list[UnpushedCommit]) -> list[str]:
    """Every path changed across the commits, once each, sorted."""
    return sorted({file.path for commit in commits for file in commit.files})


@dataclass
class ActivityFile:
    """A file changed by a recent commit. added/deleted are None for binary files."""

    path: str
    added: int | None
    deleted: int | None
    orig_path: str | None = None


@dataclass
class ActivityCommit:
    """A recent commit for the activity overview. time is a unix timestamp."""

    sha: str
    short: str
    subject: str
    author: str
    email: str
    time: int
    files: list[ActivityFile] = field(default_factory=list)
    pushed: bool = True

    def totals(self) -> tuple[int, int]:
        """Lines added and deleted across the text files."""
        added = sum(file.added or 0 for file in self.files)
        deleted = sum(file.deleted or 0 for file in self.files)
        return added, deleted


@dataclass
class RecentTag:
    """A tag created recently. time is a unix timestamp."""

    name: str
    time: int


@dataclass
class RepoActivity:
    """What happened in a repository lately. user_email is the repo's user.email ("" if unset)."""

    commits: list[ActivityCommit] = field(default_factory=list)
    tags: list[RecentTag] = field(default_factory=list)
    user_email: str = ""


# One record per commit: \x1e, then the fields split by \x1f, then a NUL (from -z).
ACTIVITY_LOG_FORMAT = "%x1e%H%x1f%h%x1f%s%x1f%an%x1f%ae%x1f%ct"


def parse_numstat_count(value: str) -> int | None:
    """A --numstat count: a number, or "-" for binary files."""
    return int(value) if value.isdigit() else None


def parse_activity_log(raw: str) -> list[ActivityCommit]:
    """Parse `git log -z --numstat --format=ACTIVITY_LOG_FORMAT` output.

    With -z every numstat entry ends with a NUL ("added\\tdeleted\\tpath"), and
    renames leave the path empty and follow with two more NUL-ended entries:
    the old path and the new one. Paths are never quoted in this form.
    """
    commits: list[ActivityCommit] = []

    for chunk in raw.split("\x1e")[1:]:
        header, _, rest = chunk.partition("\x00")
        fields = header.split("\x1f")

        if len(fields) < 6 or not fields[5].strip().isdigit():
            continue

        commit = ActivityCommit(
            sha=fields[0],
            short=fields[1],
            subject=fields[2],
            author=fields[3],
            email=fields[4],
            time=int(fields[5].strip()),
        )

        tokens = rest.lstrip("\n").split("\x00")
        index = 0

        while index < len(tokens):
            parts = tokens[index].split("\t", 2)
            index += 1

            if len(parts) < 3:
                continue

            added = parse_numstat_count(parts[0])
            deleted = parse_numstat_count(parts[1])

            # A rename: the old and new paths come as the next two entries.
            if not parts[2] and index + 1 < len(tokens):
                orig, path = tokens[index], tokens[index + 1]
                index += 2
                commit.files.append(ActivityFile(path, added, deleted, orig))
            elif parts[2]:
                commit.files.append(ActivityFile(parts[2], added, deleted))

        commits.append(commit)

    return commits


def parse_recent_tags(raw: str, since: int) -> list[RecentTag]:
    """Parse `for-each-ref --format=%(refname:short)%1f%(creatordate:unix)`, keeping tags made after since."""
    tags: list[RecentTag] = []

    for line in raw.splitlines():
        name, _, stamp = line.partition("\x1f")

        if name and stamp.isdigit() and int(stamp) >= since:
            tags.append(RecentTag(name, int(stamp)))

    return tags


def recent_activity(repo: str, since: int, limit: int) -> RepoActivity:
    """Commits (all local branches, newest first, at most limit) and tags made after since (unix time).

    Commits that no remote-tracking branch contains are marked pushed=False.
    Repos without remotes mark none, since there is nowhere to push.
    """

    raw = run_git(
        repo,
        [
            "log",
            "-z",
            "-M",
            "--numstat",
            f"--max-age={since}",
            f"--max-count={limit}",
            f"--format={ACTIVITY_LOG_FORMAT}",
            "--branches",
        ],
    )

    # --max-age (a raw timestamp: --since=@N is only read as one for large N, @0 means "now")
    # only stops the walk early: with --branches git can still list older tips.
    commits = [commit for commit in parse_activity_log(raw) if commit.time >= since]

    if commits and run_git(repo, ["remote"]).strip():
        unpushed = set(
            run_git(
                repo,
                ["rev-list", f"--max-age={since}", "--branches", "--not", "--remotes"],
            ).split()
        )

        for commit in commits:
            commit.pushed = commit.sha not in unpushed

    raw_tags = run_git(
        repo,
        [
            "for-each-ref",
            "--sort=-creatordate",
            "--count=50",
            "--format=%(refname:short)%1f%(creatordate:unix)",
            "refs/tags",
        ],
    )

    email = run_git(repo, ["config", "user.email"], ok_codes=(0, 1)).strip()
    return RepoActivity(commits, parse_recent_tags(raw_tags, since), email)


def push(repo: str, has_upstream: bool) -> None:
    """Push the current branch, setting the upstream on the first push."""

    if has_upstream:
        run_git(repo, ["push"], timeout=NETWORK_TIMEOUT)
    else:
        run_git(
            repo,
            ["push", "-u", preferred_remote(repo), "HEAD"],
            timeout=NETWORK_TIMEOUT,
        )


def branch_push_target(repo: str, branch: Branch) -> tuple[str, str, bool]:
    """Where a local branch is pushed: (remote, branch name there, set the upstream).

    A published branch goes to the remote branch it tracks. Any other goes to the
    preferred remote under its own name and starts tracking it, except when it
    tracks another local branch (remote "."): that setup is left alone.
    """
    published = branch.published_as()

    if published is not None:
        remote = branch.upstream_remote
        return remote, published.removeprefix(f"{remote}/"), False

    return preferred_remote(repo), branch.name, branch.upstream_remote != "."


def push_branch(repo: str, branch: Branch) -> None:
    """Push a local branch, which doesn't have to be the one checked out."""
    remote, name, track = branch_push_target(repo, branch)
    refspec = f"refs/heads/{branch.name}:refs/heads/{name}"
    args = ["push", "-u", remote, refspec] if track else ["push", remote, refspec]
    run_git(repo, args, timeout=NETWORK_TIMEOUT)


def branch_unpushed_count(repo: str, branch: Branch) -> int:
    """Commits of a local branch that its remote branch (or, unpublished, any remote branch) lacks."""
    ref = f"refs/heads/{branch.name}"
    published = branch.published_as()

    revisions = (
        [f"refs/remotes/{published}..{ref}"]
        if published is not None
        else [ref, "--not", "--remotes"]
    )

    try:
        return int(run_git(repo, ["rev-list", "--count", *revisions]).strip() or 0)
    except (GitError, ValueError):
        return 0


def fetch(repo: str) -> None:
    """Fetch all remotes, pruning deleted branches."""
    run_git(repo, ["fetch", "--all", "--prune"], timeout=NETWORK_TIMEOUT)


def pull(repo: str) -> None:
    """Pull the current branch using the user's git configuration."""
    run_git(repo, ["pull"], timeout=NETWORK_TIMEOUT)


# ----- Branches -----

# One line per ref for parse_branches(), fields separated by NUL (ref names can't hold one).
BRANCH_FORMAT = (
    "%(refname)%00%(symref)%00%(objectname)%00%(HEAD)%00"
    "%(upstream:short)%00%(upstream:remotename)%00%(upstream:track,nobracket)%00"
    "%(committerdate:unix)%00%(committerdate:relative)"
)

# How many reflog entries are read to order branches by last use.
REFLOG_LIMIT = 500


@dataclass
class Branch:
    """A local branch, or a remote one (named like "origin/feature")."""

    name: str
    remote: bool = False
    current: bool = False
    sha: str = ""
    upstream: str | None = None

    # Remote of the upstream ("origin"), "." when the upstream is a local branch.
    upstream_remote: str = ""

    # git's tracking summary: "ahead 2, behind 1", "gone" (upstream deleted) or "".
    track: str = ""

    timestamp: int = 0
    date: str = ""

    def published_as(self) -> str | None:
        """The remote branch this one is published as, or None (no upstream, a local one, or deleted)."""
        if self.upstream_remote in ("", ".") or self.track == "gone":
            return None

        return self.upstream


@dataclass
class BranchList:
    """Every branch, plus the local ones by last checkout (most recent first)."""

    branches: list[Branch] = field(default_factory=list)
    recent: list[str] = field(default_factory=list)


@dataclass
class BranchDeleteInfo:
    """What deleting a branch would lose: commits found on no other branch, remote branch or tag."""

    sha: str

    # The upstream to track again on restore, and the remote branch it's published as (if any).
    upstream: str | None
    published_as: str | None

    unique_count: int

    # "abc1234  Subject" of the newest unique commits (a few at most).
    unique_commits: list[str] = field(default_factory=list)


def parse_branches(raw: str) -> list[Branch]:
    """Parse `git for-each-ref --format=BRANCH_FORMAT refs/heads refs/remotes`.

    Symbolic refs (like origin/HEAD) are skipped: they only point at another branch.
    """

    branches: list[Branch] = []

    for line in raw.splitlines():
        fields = line.split("\0")

        if len(fields) != 9 or fields[1]:
            continue

        (
            refname,
            _symref,
            sha,
            head,
            upstream,
            upstream_remote,
            track,
            timestamp,
            date,
        ) = fields

        remote = refname.startswith("refs/remotes/")
        prefix = "refs/remotes/" if remote else "refs/heads/"

        if not refname.startswith(prefix):
            continue

        branches.append(
            Branch(
                name=refname[len(prefix) :],
                remote=remote,
                current=head == "*",
                sha=sha,
                upstream=upstream or None,
                upstream_remote=upstream_remote,
                track=track,
                timestamp=int(timestamp) if timestamp.isdigit() else 0,
                date=date,
            )
        )

    return branches


def parse_recent_checkouts(raw: str) -> list[str]:
    """Branch names from reflog subjects ("checkout: moving from a to b"), most recent first, once each."""
    names: list[str] = []
    marker = "checkout: moving from "

    for line in raw.splitlines():
        if not line.startswith(marker):
            continue

        # Branch names can't contain spaces, so " to " only appears as the separator.
        _source, separator, target = line[len(marker) :].rpartition(" to ")

        if separator and target and target not in names:
            names.append(target)

    return names


def list_branches(repo: str) -> BranchList:
    """Local and remote branches, and the local ones by last checkout."""
    raw = run_git(
        repo,
        ["for-each-ref", f"--format={BRANCH_FORMAT}", "refs/heads", "refs/remotes"],
        optional_locks=False,
    )

    # A repo without a HEAD reflog (logs disabled, fresh clone) just has no recent order.
    try:
        reflog = run_git(
            repo,
            ["reflog", "show", "--format=%gs", "-n", str(REFLOG_LIMIT), "HEAD", "--"],
            optional_locks=False,
        )
    except GitError:
        reflog = ""

    return BranchList(parse_branches(raw), parse_recent_checkouts(reflog))


def switch_branch(repo: str, branch: Branch) -> None:
    """Check out a branch. A remote one gets a local branch that tracks it.

    Uncommitted changes come along; git refuses (and changes nothing) when they'd be overwritten.
    """

    if branch.remote:
        run_git(repo, ["switch", "--track", branch.name])
    else:
        run_git(repo, ["switch", branch.name])


def create_branch(repo: str, name: str) -> None:
    """Create a branch at HEAD and switch to it, keeping uncommitted changes."""
    run_git(repo, ["switch", "-c", name])


def rename_branch(repo: str, old: str, new: str) -> None:
    """Rename a local branch.

    A remote upstream is dropped: it still points at the old name on the remote,
    where a plain push would fail. The next push publishes the branch under its new
    name. An upstream that is another local branch (remote ".") is kept.
    """

    run_git(repo, ["branch", "-m", "--", old, new])
    remote = run_git(repo, ["config", f"branch.{new}.remote"], ok_codes=(0, 1)).strip()

    if remote and remote != ".":
        run_git(repo, ["branch", "--unset-upstream", "--", new])


def branch_sha(repo: str, name: str) -> str | None:
    """Commit of a local branch, or None if there's no such branch."""
    output = run_git(
        repo,
        ["rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}"],
        ok_codes=(0, 1),
    )

    return output.strip() or None


def unique_commit_args(name: str) -> list[str]:
    """rev-list arguments for the commits only a local branch has.

    Commits on any other local branch, remote branch or tag survive the branch's deletion.
    --exclude applies to the --branches after it, and its pattern is relative to refs/heads.
    """

    return [
        f"refs/heads/{name}",
        "--not",
        f"--exclude={name}",
        "--branches",
        "--remotes",
        "--tags",
    ]


def branch_delete_info(repo: str, name: str, limit: int = 5) -> BranchDeleteInfo:
    """Look at a local branch before deleting it (see BranchDeleteInfo)."""
    sha = branch_sha(repo, name)

    if sha is None:
        raise ValueError(f"There's no branch named {name}")

    count = run_git(repo, ["rev-list", "--count", *unique_commit_args(name)])

    log = run_git(
        repo,
        ["log", "--format=%h  %s", "-n", str(limit), *unique_commit_args(name)],
    )

    # for-each-ref on the full ref: "name@{upstream}" could resolve a tag of the same name.
    raw = run_git(
        repo,
        ["for-each-ref", f"--format={BRANCH_FORMAT}", f"refs/heads/{name}"],
    )

    branch = next((item for item in parse_branches(raw) if item.name == name), None)

    return BranchDeleteInfo(
        sha=sha,
        upstream=branch.upstream if branch is not None else None,
        published_as=branch.published_as() if branch is not None else None,
        unique_count=int(count.strip()),
        unique_commits=log.splitlines(),
    )


def delete_branch(repo: str, name: str, sha: str) -> None:
    """Delete a local branch, only if it still points at sha (what the user confirmed).

    -D is used because the caller already showed which commits would be lost, and
    -d's own check (merged into HEAD or the upstream) would refuse branches whose
    commits are safe on another branch.
    """

    current = branch_sha(repo, name)

    if current != sha:
        raise ValueError(
            f"{name} changed since it was checked, so it wasn't deleted. Try again."
        )

    run_git(repo, ["branch", "-D", "--", name])


def restore_branch(repo: str, name: str, sha: str, upstream: str | None) -> None:
    """Recreate a deleted branch at sha, tracking its old upstream again when that still exists."""
    run_git(repo, ["branch", "--", name, sha])

    if upstream is not None:
        run_git(
            repo,
            ["branch", f"--set-upstream-to={upstream}", "--", name],
            ok_codes=(0, 128),
        )


# ----- Merge -----

# Most commits listed by merge_preview() (the count is always complete).
MERGE_COMMIT_LIMIT = 200

# Seconds the merge preview waits for the remote before using what was last fetched.
PREVIEW_FETCH_TIMEOUT = 30


class MergeError(Exception):
    """A merge that Gitesh won't start, or took back. The message is written for the user."""


@dataclass
class MergePreview:
    """What merging source into target would do, worked out without touching the working tree.

    The remote's version of target counts as target when it's only ahead (the merge
    fast-forwards target to it first), so the preview matches what the merge will do.
    """

    source: str
    target: str

    # The remote branch the target tracks, and whether there's a remote to push it to at all.
    target_upstream: str | None
    has_remote: bool

    # Commits of source that target doesn't have: the count, and the newest as "abc1234  Subject".
    count: int
    commits: list[str] = field(default_factory=list)

    # Files changed on source since it left target.
    files: list[CommittedFile] = field(default_factory=list)

    # Paths that would conflict. None when it can't be told (git older than 2.38).
    conflicts: list[str] | None = None

    # Commits the remote's target has that the local one doesn't (it's updated to them first).
    target_behind: int = 0

    # The local target and the remote's each have commits the other lacks: it can't be updated.
    diverged: bool = False

    # Why the remote couldn't be asked (the preview then uses what was fetched last), or None.
    fetch_error: str | None = None


def current_branch(repo: str) -> str | None:
    """Name of the checked out branch, or None on a detached HEAD."""
    args = ["symbolic-ref", "--quiet", "--short", "HEAD"]
    return run_git(repo, args, ok_codes=(0, 1)).strip() or None


def default_branch(repo: str) -> str | None:
    """The local branch that work is merged into, or None when it can't be told.

    That's the remote's default branch (origin/HEAD, set by a clone) when there's a local
    branch of that name, else init.defaultBranch, main or master, whichever exists first.
    """

    candidates: list[str] = []
    remotes = run_git(repo, ["remote"]).split()

    for remote in sorted(remotes, key=lambda name: name != "origin"):
        head = run_git(
            repo,
            ["symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD"],
            ok_codes=(0, 1, 128),
        ).strip()

        if head.startswith(f"{remote}/"):
            candidates.append(head[len(remote) + 1 :])

    configured = run_git(repo, ["config", "init.defaultBranch"], ok_codes=(0, 1))
    candidates += [configured.strip(), "main", "master"]

    for name in candidates:
        if name and branch_sha(repo, name) is not None:
            return name

    return None


def local_branch(repo: str, name: str) -> Branch | None:
    """A local branch with its tracking details, or None if there's no such branch."""
    raw = run_git(
        repo,
        ["for-each-ref", f"--format={BRANCH_FORMAT}", f"refs/heads/{name}"],
    )

    return next((item for item in parse_branches(raw) if item.name == name), None)


def upstream_gap(repo: str, name: str, upstream: str) -> tuple[int, int]:
    """(ahead, behind) of a local branch against its remote branch, as fetched last."""
    output = run_git(
        repo,
        [
            "rev-list",
            "--left-right",
            "--count",
            f"refs/heads/{name}...refs/remotes/{upstream}",
        ],
    )

    ahead, behind = output.split()
    return int(ahead), int(behind)


def merge_conflicts(repo: str, source: str, target_ref: str) -> list[str] | None:
    """Paths that would conflict when merging the branch source into target_ref, found without a checkout.

    `git merge-tree --write-tree` does the merge in memory (git 2.38+): it exits with 1 on
    conflicts and prints the tree, then the conflicted paths. None when git can't do that.
    """

    try:
        output = run_git(
            repo,
            [
                "merge-tree",
                "--write-tree",
                "--name-only",
                "--no-messages",
                "-z",
                target_ref,
                f"refs/heads/{source}",
            ],
            ok_codes=(0, 1),
        )
    except GitError:
        return None

    return [path for path in output.split("\0")[1:] if path]


def merge_preview(repo: str, source: str, fetch: bool = True) -> MergePreview:
    """Look at merging the local branch source into the default branch (see MergePreview).

    With fetch, the target's remote is fetched first, so the preview is made against what
    the remote has now, like a pull request page. A failed fetch (offline) isn't an error:
    the preview says so and uses what was fetched last.

    Raises MergeError when there's no default branch to merge into, or source is it.
    """

    target = default_branch(repo)

    if target is None:
        raise MergeError(
            "Couldn't tell which branch to merge into: there's no main or master branch."
        )

    if target == source:
        raise MergeError(
            f"{source} is the main branch. Pick the branch you want to merge into it."
        )

    if branch_sha(repo, source) is None:
        raise MergeError(f"There's no local branch named {source}.")

    branch = local_branch(repo, target)
    upstream = branch.published_as() if branch is not None else None
    target_ref = f"refs/heads/{target}"
    fetch_error: str | None = None
    behind = 0
    diverged = False

    if upstream is not None and branch is not None:
        if fetch:
            try:
                run_git(
                    repo,
                    ["fetch", branch.upstream_remote],
                    timeout=PREVIEW_FETCH_TIMEOUT,
                )
            except GitError as exc:
                fetch_error = error_summary(exc)

        ahead, behind = upstream_gap(repo, target, upstream)
        diverged = ahead > 0 and behind > 0

        # Only ahead: the merge fast-forwards target to it first, so that's what to compare with.
        if behind and not diverged:
            target_ref = f"refs/remotes/{upstream}"

    span = f"{target_ref}..refs/heads/{source}"
    count = int(run_git(repo, ["rev-list", "--count", span]).strip())
    log = run_git(repo, ["log", "--format=%h  %s", "-n", str(MERGE_COMMIT_LIMIT), span])

    # Three dots: the changes source made since the two branches split.
    names = run_git(
        repo,
        ["diff", "-M", "--name-status", f"{target_ref}...refs/heads/{source}"],
    )

    return MergePreview(
        source=source,
        target=target,
        target_upstream=upstream,
        has_remote=bool(run_git(repo, ["remote"]).split()),
        count=count,
        commits=log.splitlines(),
        files=parse_name_status(names),
        conflicts=merge_conflicts(repo, source, target_ref) if count else [],
        target_behind=behind,
        diverged=diverged,
        fetch_error=fetch_error,
    )


def update_target(repo: str, target: str, branch: Branch | None, fetch: bool) -> None:
    """Fast-forward the checked out target to its remote branch (fetched first, with fetch).

    Fetch + `merge --ff-only` rather than `git pull`, which could rebase or make a merge
    commit depending on the user's configuration. Raises MergeError when the two diverged.
    """

    upstream = branch.published_as() if branch is not None else None

    if upstream is None or branch is None:
        return

    if fetch:
        run_git(repo, ["fetch", branch.upstream_remote], timeout=NETWORK_TIMEOUT)

    ahead, behind = upstream_gap(repo, target, upstream)

    if ahead and behind:
        raise MergeError(
            f"{target} and {upstream} each have commits the other doesn't. "
            f"Pull {target} first (switch to it, then ⋯ → Pull)."
        )

    if behind:
        run_git(repo, ["merge", "--ff-only", f"refs/remotes/{upstream}"])


def apply_merge(
    repo: str, source: str, target: str, squash_message: str | None
) -> None:
    """Merge the branch source into the checked out target, or squash it with a message.

    A GitError can leave a half-done merge behind (conflicts): the caller cleans up.
    Raises MergeError when a squash has nothing to add.
    """

    if squash_message is None:
        # The full ref can't be mistaken for a tag of the same name, but git would put it
        # in the message as it is, so the message is given: git's own wording.
        into = "" if target in ("main", "master") else f" into {target}"
        message = f"Merge branch '{source}'{into}"
        run_git(repo, ["merge", "-m", message, f"refs/heads/{source}"])
    else:
        run_git(repo, ["merge", "--squash", f"refs/heads/{source}"])

        # Nothing staged: target already has these changes, and the commit would fail.
        if not run_git(repo, ["diff", "--cached", "--name-only"]).strip():
            raise MergeError(
                f"{target} already has every change of {source}: there's nothing to squash."
            )

        run_git(repo, ["commit", "-m", squash_message])


def merge_branch(
    repo: str,
    source: str,
    target: str,
    push_target: bool,
    squash_message: str | None = None,
) -> None:
    """Merge the local branch source into target, leaving target checked out. source is kept.

    target is first fast-forwarded to its remote branch (fetched right before, with
    push_target), so the merge is made on what the remote has. With push_target it's
    pushed afterwards. With a squash_message, the changes of source land as one new
    commit with that message instead (source then isn't recorded as merged).

    Nothing is merged unless it merges cleanly: when updating target fails, or on a
    conflict, the merge is dropped and the branch that was checked out comes back (target
    may keep the remote's commits it was updated to). Only a failed push leaves the merge
    in place (target then has unpushed commits). Uncommitted changes are refused up front,
    since they'd travel to target and get mixed into the merge.
    """

    original = current_branch(repo)

    if original is None:
        raise MergeError("HEAD is detached. Check out a branch before merging.")

    if run_git(repo, ["status", "--porcelain", "--untracked-files=all"]).strip():
        raise MergeError(
            "There are uncommitted changes. Commit or discard them before merging."
        )

    branch = local_branch(repo, target)

    if original != target:
        run_git(repo, ["switch", target])

    def back_out() -> None:
        """Drop a half-done merge and return to the branch the user was on.

        The tree was clean when this started, so resetting only removes what the merge did.
        A squash leaves no merge to abort, hence the reset.
        """

        run_git(repo, ["merge", "--abort"], ok_codes=(0, 1, 128))
        run_git(repo, ["reset", "--merge"], ok_codes=(0, 1, 128))

        if original != target:
            run_git(repo, ["switch", original])

    try:
        update_target(repo, target, branch, push_target)
        apply_merge(repo, source, target, squash_message)
    except MergeError:
        back_out()
        raise
    except GitError as exc:
        conflicted = run_git(
            repo, ["diff", "--name-only", "--diff-filter=U"], ok_codes=(0, 1, 128, 129)
        )

        paths = [path for path in conflicted.split("\n") if path]
        back_out()

        if paths:
            raise MergeError(
                f"{source} conflicts with {target} in:\n\n"
                + "\n".join(paths)
                + f"\n\nNothing was merged, and {original} is checked out again."
            ) from exc

        raise

    if not push_target:
        return

    try:
        push(repo, branch is not None and branch.published_as() is not None)
    except GitError as exc:
        raise MergeError(
            f"{source} was merged into {target}, but pushing {target} failed:\n\n"
            f"{exc.output}\n\nThe merge is kept: push {target} when the problem is solved."
        ) from exc


def commit_count(repo: str) -> int:
    """Total number of commits reachable from HEAD."""
    return int(run_git(repo, ["rev-list", "--count", "HEAD"]).strip())


def valid_tag_name(repo: str, name: str) -> bool:
    """Check that name is a usable tag name (git's ref name rules, as typed).

    Names starting with "-" are refused too, since git would read them as options.
    """

    if not name or name.startswith("-"):
        return False

    # --normalize prints the cleaned ref (or nothing when invalid). A name that it
    # changes (e.g. "a//b") is refused so the tag is created exactly as typed.
    ref = f"refs/tags/{name}"

    normalized = run_git(
        repo, ["check-ref-format", "--normalize", ref], ok_codes=(0, 1)
    ).strip()

    return normalized == ref


def local_tag_exists(repo: str, name: str) -> bool:
    """Check whether a tag exists in the local repository."""
    return bool(run_git(repo, ["tag", "--list", name]).strip())


def remote_tag_exists(repo: str, name: str, remote: str) -> bool:
    """Check whether a tag exists on the remote (asks the remote over the network)."""

    remote_tags = run_git(
        repo,
        ["ls-remote", "--tags", remote, f"refs/tags/{name}"],
        timeout=NETWORK_TIMEOUT,
    )

    return bool(remote_tags.strip())


def tag_exists(repo: str, name: str, remote: str) -> bool:
    """Check whether a tag exists locally or on the remote."""
    return local_tag_exists(repo, name) or remote_tag_exists(repo, name, remote)


def tag_commit(repo: str, name: str) -> str:
    """Sha of the commit a local tag points to (annotated tags are peeled)."""
    return run_git(
        repo, ["rev-parse", "--verify", f"refs/tags/{name}^{{commit}}"]
    ).strip()


def push_tag(repo: str, name: str, remote: str) -> None:
    """Push an existing local tag."""
    run_git(repo, ["push", remote, f"refs/tags/{name}"], timeout=NETWORK_TIMEOUT)


def previous_tag(
    repo: str,
    base: str,
    exclude: str | None = None,
    matches: list[str] | None = None,
) -> str | None:
    """The closest tag reachable from base, other than exclude and matching one
    of the matches globs (e.g. "v*") when given. None when there's none, or no
    base (like "HEAD^" on the first commit)."""
    skip = [f"--exclude={exclude}"] if exclude else []
    only = [f"--match={match}" for match in matches or []]

    output = run_git(
        repo,
        ["describe", "--tags", "--abbrev=0", *skip, *only, base],
        ok_codes=(0, 128),
    )

    return output.strip() or None


def commit_subjects(repo: str, rev_range: str, limit: int) -> list[str]:
    """Subjects of the non-merge commits in a range (e.g. "v1.0..HEAD"), newest first."""

    output = run_git(
        repo,
        ["log", "--no-merges", "--format=%s", f"--max-count={limit}", rev_range, "--"],
    )

    return [line for line in output.splitlines() if line.strip()]


def create_and_push_tag(repo: str, name: str, remote: str) -> None:
    """Create a lightweight tag and push it. The tag is removed if the push fails."""
    run_git(repo, ["tag", name])

    try:
        run_git(repo, ["push", remote, f"refs/tags/{name}"], timeout=NETWORK_TIMEOUT)
    except GitError:
        run_git(repo, ["tag", "-d", name], ok_codes=(0, 1))
        raise


def discard_changes(repo: str, changes: list[FileChange], has_head: bool) -> None:
    """Throw away the working-tree changes of the given files.

    Tracked files are restored from HEAD. Untracked and newly added files are
    deleted. For renames, the new path is removed and the old one restored.
    """

    tracked = [change.path for change in changes if change.status in ("M", "D", "C")]
    added = [change.path for change in changes if change.status in ("A", "R")]
    untracked = [change.path for change in changes if change.status == "U"]

    tracked += [
        change.orig_path
        for change in changes
        if change.status == "R" and change.orig_path
    ]

    for group in chunks(added):
        run_git(repo, ["rm", "--cached", "--force", "--quiet", "--", *group])

    if has_head:
        for group in chunks(tracked):
            run_git(
                repo,
                ["restore", "--source=HEAD", "--staged", "--worktree", "--", *group],
            )

    for rel_path in added + untracked:
        target = Path(repo) / rel_path

        if target.is_file() or target.is_symlink():
            target.unlink()


def file_history(repo: str, path: str, limit: int = 1000) -> list[HistoryEntry]:
    """Commits that changed a file (newest first), following renames.

    Commits that didn't touch the file (e.g. merges) are skipped, so stepping
    through the list only shows versions where something happened.
    """

    fmt = "%x1e%H%x1f%h%x1f%s%x1f%an%x1f%ar%x1f%P%x1f%at"

    try:
        raw = run_git(
            repo,
            [
                "log",
                "--follow",
                "-M",
                f"--max-count={limit}",
                f"--format={fmt}",
                "--name-status",
                "--",
                path,
            ],
        )
    except GitError:
        return []

    entries: list[HistoryEntry] = []

    for chunk in raw.split("\x1e")[1:]:
        header, _, rest = chunk.partition("\n")
        fields = header.split("\x1f")
        file_lines = [line for line in rest.splitlines() if line.strip()]

        if len(fields) < 7 or not file_lines:
            continue

        parts = file_lines[0].split("\t")

        if len(parts) >= 3:
            old_path, new_path = parts[1], parts[2]
        elif len(parts) == 2:
            old_path = new_path = parts[1]
        else:
            continue

        parents = fields[5].split()

        entries.append(
            HistoryEntry(
                commit=fields[0],
                short=fields[1],
                subject=fields[2],
                author=fields[3],
                date=fields[4],
                timestamp=int(fields[6]) if fields[6].isdigit() else 0,
                parent=parents[0] if parents else None,
                path=new_path,
                old_path=old_path,
            ),
        )

    return entries


def diff_args(context: int) -> list[str]:
    """Common arguments for diffs that Gitesh parses."""
    return ["diff", "--no-color", "--no-ext-diff", "-M", f"--unified={context}"]


def working_diff(
    repo: str, change: FileChange | None, path: str, has_head: bool, context: int
) -> str:
    """Unified diff of a file's working copy against HEAD.

    change is None for files without uncommitted changes (the diff is empty).
    """

    if change is not None and change.status == "U":
        args = [
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-index",
            f"--unified={context}",
            "--",
            "/dev/null",
            path,
        ]

        return run_git(repo, args, ok_codes=(0, 1))

    base = "HEAD" if has_head else EMPTY_TREE
    paths = [path]

    if change is not None and change.orig_path:
        paths = [change.orig_path, path]

    return run_git(repo, [*diff_args(context), base, "--", *paths])


def commit_diff(repo: str, entry: HistoryEntry, context: int) -> str:
    """Unified diff of a file as changed by one commit."""
    base = entry.parent or EMPTY_TREE

    paths = (
        [entry.path] if entry.old_path == entry.path else [entry.old_path, entry.path]
    )

    return run_git(repo, [*diff_args(context), base, entry.commit, "--", *paths])


def show_file(repo: str, commit: str, path: str) -> str | None:
    """Content of a file at a commit, or None if it doesn't exist there."""
    try:
        return run_git(repo, ["show", f"{commit}:{path}"])
    except GitError:
        return None


def show_file_bytes(repo: str, commit: str, path: str) -> bytes | None:
    """Raw content of a file at a commit (images), or None if it doesn't exist there."""
    try:
        return run_git_bytes(repo, ["show", f"{commit}:{path}"])
    except GitError:
        return None

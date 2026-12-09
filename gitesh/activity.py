"""The "Recent activity" overview, without Tk: what happened lately across the repos.

The diff pane shows it when no file is selected. This module merges the
commits and tags of every repo into one timeline (newest first, grouped by
day), lays it out as (text, tag) pairs for a Text widget, and says what a
click on each line does. ActivityCache remembers each repo's activity until
something that could change it does (see activity_key()).

widgets/activity_view.py only inserts the layout and forwards the clicks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from gitesh.clock import CLOCK_WIDTH, clock_text
from gitesh.git import ActivityCommit, RecentTag, RepoActivity, RepoStatus
from gitesh.text import plural

# Most commits fetched per repo, and shown in the whole timeline.
MAX_COMMITS = 100

# Files listed under an opened commit before the "… N more files" line.
FILES_SHOWN = 20

# Repo names longer than this are shortened, to keep the subject column aligned.
MAX_NAME_WIDTH = 18

# Commit subjects longer than this are shortened with …, so a long one doesn't
# push the author and stats off the right edge. The full subject is a tooltip.
MAX_SUBJECT_WIDTH = 60


@dataclass
class RepoFeed:
    """One repo's input to the overview.

    activity is None while it loads (or when it failed: error says why).
    ahead is the unpushed count from the repo's status.
    """

    path: str
    name: str
    activity: RepoActivity | None
    ahead: int = 0
    error: str | None = None


@dataclass
class FeedEvent:
    """A line of the timeline: a commit or a tag of one repo."""

    repo_path: str
    repo_name: str
    time: int
    commit: ActivityCommit | None = None
    tag: RecentTag | None = None
    mine: bool = True


@dataclass(frozen=True)
class Action:
    """What a click on a line does.

    kind is "toggle" (open / close a commit's file list), "file" (show a file
    at a commit), "more" (list all the files of a commit) or "unpushed" (the
    repo's unpushed commits).
    """

    kind: str
    repo_path: str
    sha: str = ""
    path: str = ""


@dataclass
class ActivityLayout:
    """The text as (text, tag) pairs, and the action of each clickable line (1-based).

    hints holds the tooltip of the lines that have one (a shortened subject's full text).
    """

    parts: list[tuple[str, str]] = field(default_factory=list)
    actions: dict[int, Action] = field(default_factory=dict)
    hints: dict[int, str] = field(default_factory=dict)


def merge_events(feeds: list[RepoFeed], limit: int) -> tuple[list[FeedEvent], bool]:
    """Every repo's commits and tags in one list, newest first.

    Only the newest limit commits are kept (tags don't count); the flag says
    whether some were left out. A commit is "mine" when its author email is
    the repo's user.email (or when that isn't set).
    """
    commits: list[FeedEvent] = []
    tags: list[FeedEvent] = []

    for feed in feeds:
        activity = feed.activity

        if activity is None:
            continue

        user = activity.user_email.lower()

        for commit in activity.commits:
            mine = not user or commit.email.lower() == user

            commits.append(
                FeedEvent(feed.path, feed.name, commit.time, commit=commit, mine=mine)
            )

        tags.extend(
            FeedEvent(feed.path, feed.name, tag.time, tag=tag) for tag in activity.tags
        )

    commits.sort(key=lambda event: event.time, reverse=True)
    truncated = len(commits) > limit
    commits = commits[:limit]

    # Tags older than the oldest kept commit would sit alone at the bottom: drop them too.
    if truncated and commits:
        oldest = commits[-1].time
        tags = [event for event in tags if event.time >= oldest]

    events = commits + tags

    # A lightweight tag has no date of its own: it takes its commit's, so the
    # two tie. The tag came after the commit, so on a tie it goes above it.
    events.sort(key=lambda event: (event.time, event.tag is not None), reverse=True)
    return events, truncated


def day_label(day: date, today: date) -> str:
    """Heading of a day group: Today, Yesterday, else the weekday and date."""
    if day == today:
        return "Today"

    if day == today - timedelta(days=1):
        return "Yesterday"

    year = f", {day.year}" if day.year != today.year else ""
    return f"{day:%A}, {day:%B} {day.day}{year}"


def summary_text(events: list[FeedEvent], days: int, truncated: bool) -> str:
    """The line under the title: period, counts and lines changed."""
    commits = [event.commit for event in events if event.commit is not None]
    period = "Last day" if days == 1 else f"Last {days} days"

    if not commits:
        return f"{period}  ·  no commits"

    repos = len({event.repo_path for event in events if event.commit is not None})
    added = sum(commit.totals()[0] for commit in commits)
    deleted = sum(commit.totals()[1] for commit in commits)
    newest = f" (newest {len(commits)})" if truncated else ""

    return (
        f"{period}  ·  {plural(len(commits), 'commit')}{newest} in "
        f"{plural(repos, 'repo')}  ·  +{added} -{deleted}"
    )


def short_name(name: str, width: int) -> str:
    """The repo name padded (or shortened with …) to the column width."""
    if len(name) > width:
        return name[: width - 1] + "…"

    return name.ljust(width)


def clip_text(text: str, width: int) -> str:
    """The text shortened with … to at most width characters."""
    if len(text) > width:
        return text[: width - 1].rstrip() + "…"

    return text


def stats_text(commit: ActivityCommit) -> str:
    """ "+12 -3 · 2 files" for a commit line."""
    added, deleted = commit.totals()
    return f"+{added} -{deleted}  ·  {plural(len(commit.files), 'file')}"


def path_pieces(path: str) -> list[tuple[str, str]]:
    """A file path as (text, tag) pieces: the folder part dim, the file name plain."""
    folder, slash, name = path.rpartition("/")

    if not slash:
        return [(path, "path")]

    return [(folder + slash, "path_dir"), (name, "path")]


def stats_pieces(added: int | None, deleted: int | None) -> list[tuple[str, str]]:
    """A file's line counts as (text, tag) pieces, colored like the diff."""
    if added is None or deleted is None:
        return [("binary", "dim")]

    return [(f"+{added}", "stat_added"), (" ", ""), (f"-{deleted}", "stat_deleted")]


def activity_lines(
    feeds: list[RepoFeed],
    days: int,
    now: datetime,
    expanded: set[tuple[str, str]],
    show_all: set[tuple[str, str]],
    loading: bool = False,
    limit: int = MAX_COMMITS,
) -> ActivityLayout:
    """Lay out the overview, to insert in order into a Text widget.

    expanded holds the (repo path, sha) of the commits whose files are listed,
    show_all those listed past FILES_SHOWN. Times are shown in local time.
    """
    layout = ActivityLayout()
    parts = layout.parts
    events, truncated = merge_events(feeds, limit)

    # Text lines start at 1. add() appends a whole line and returns its number.
    # line_tag goes on every piece and the newline too: Tk reads a line's
    # spacing above from its first character and the spacing below from its last.
    line = 0

    def add(*pieces: tuple[str, str], line_tag: str = "") -> int:
        nonlocal line

        if line_tag:
            pieces = tuple((text, f"{tag} {line_tag}".strip()) for text, tag in pieces)

        parts.extend(pieces)
        parts.append(("\n", line_tag))
        line += 1
        return line

    # The toolbar already says "Recent activity": the text starts with the summary.
    add((summary_text(events, days, truncated), "dim"))

    unpushed = [feed for feed in feeds if feed.ahead > 0]

    if unpushed:
        add()

    for feed in unpushed:
        number = add(
            ("↑ ", "unpushed"),
            (plural(feed.ahead, "unpushed commit"), "unpushed"),
            (f" in {feed.name}", "text"),
            ("  ·  show them", "link"),
        )

        layout.actions[number] = Action("unpushed", feed.path)

    for feed in feeds:
        if feed.error:
            add(
                ("Could not read ", "dim"),
                (feed.name, "text"),
                (f": {feed.error}", "dim"),
            )

    if not events:
        add()

        if loading:
            add(("Loading…", "dim"))
        else:
            add((f"Nothing was committed in the last {plural(days, 'day')}.", "dim"))

        return layout

    width = min(max(len(event.repo_name) for event in events), MAX_NAME_WIDTH)

    # File paths start at the subject column (marker, time, repo name), with
    # a tree guide (├ / └) in the two columns just before it.
    indent = " " * (2 + CLOCK_WIDTH + 2 + width)

    today = now.date()
    current_day: date | None = None

    for event in events:
        moment = datetime.fromtimestamp(event.time)

        if moment.date() != current_day:
            current_day = moment.date()
            add()
            add((day_label(current_day, today).upper(), "day"))

        name = short_name(event.repo_name, width)

        # Right-aligned so the colons line up (" 9:30 am" over "12:57 pm").
        clock = clock_text(moment).rjust(CLOCK_WIDTH)

        if event.tag is not None:
            add(
                ("  ", ""),
                (clock, "time"),
                ("  ", ""),
                (name, "repo"),
                ("  ", ""),
                (f"⚑ Tagged {event.tag.name}", "tag"),
            )

            continue

        commit = event.commit

        if commit is None:
            continue

        key = (event.repo_path, commit.sha)
        is_open = key in expanded
        marker = ("▾ " if is_open else "▸ ") if commit.files else "  "

        pieces = [
            (marker, "marker"),
            (clock, "time"),
            ("  ", ""),
            (name, "repo"),
            ("  ", ""),
        ]

        if not commit.pushed:
            pieces.append(("↑ ", "unpushed"))

        subject = clip_text(commit.subject, MAX_SUBJECT_WIDTH)
        pieces.append((subject, "subject"))

        if not event.mine:
            pieces.append((f"  ·  {commit.author}", "author"))

        if commit.files:
            pieces.append((f"   {stats_text(commit)}", "dim"))

        number = add(*pieces)

        if subject != commit.subject:
            layout.hints[number] = commit.subject

        if commit.files:
            layout.actions[number] = Action("toggle", event.repo_path, commit.sha)

        if not is_open:
            continue

        files = commit.files if key in show_all else commit.files[:FILES_SHOWN]
        hidden = len(commit.files) - len(files)

        # The last line of the group closes the tree guide and gets room below.
        last = len(files) - 1 if hidden == 0 else -1

        for index, file in enumerate(files):
            is_last = index == last
            renamed = [(f"{file.orig_path} → ", "dim")] if file.orig_path else []

            number = add(
                (indent, ""),
                ("└ " if is_last else "├ ", "guide"),
                *renamed,
                *path_pieces(file.path),
                ("  ", ""),
                *stats_pieces(file.added, file.deleted),
                line_tag="group_end" if is_last else "",
            )

            layout.actions[number] = Action(
                "file", event.repo_path, commit.sha, file.path
            )

        if hidden > 0:
            number = add(
                (indent, ""),
                ("└ ", "guide"),
                (f"… {plural(hidden, 'more file')}", "link"),
                line_tag="group_end",
            )

            layout.actions[number] = Action("more", event.repo_path, commit.sha)

    return layout


def activity_key(status: RepoStatus, generation: int, days: int, today: date) -> object:
    """What a repo's cached activity depends on: when it changes, it's fetched again.

    HEAD and the ahead count change with commits, pushes and pulls; generation
    with every operation (tags included); the day moves the time window.
    """
    return (status.head, status.ahead, status.upstream, generation, days, today)


@dataclass
class CachedActivity:
    key: object
    activity: RepoActivity | None
    error: str | None = None


class ActivityCache:
    """Each repo's last fetched activity, and the fetches in flight."""

    def __init__(self) -> None:
        self.entries: dict[str, CachedActivity] = {}

        # Key being fetched for each repo.
        self.pending: dict[str, object] = {}

    def start(self, keys: dict[str, object]) -> list[str]:
        """Repos to fetch now: their key changed and isn't being fetched already.

        Repos missing from keys are forgotten. The returned ones count as pending.
        """
        for table in (self.entries, self.pending):
            for path in [path for path in table if path not in keys]:
                del table[path]

        stale: list[str] = []

        for path, key in keys.items():
            entry = self.entries.get(path)

            if (entry is None or entry.key != key) and self.pending.get(path) != key:
                self.pending[path] = key
                stale.append(path)

        return stale

    def store(
        self,
        path: str,
        key: object,
        activity: RepoActivity | None,
        error: str | None = None,
    ) -> None:
        """Keep a fetch result. A newer fetch of the same repo may still be pending."""
        self.entries[path] = CachedActivity(key, activity, error)

        if self.pending.get(path) == key:
            del self.pending[path]

    def get(self, path: str) -> CachedActivity | None:
        return self.entries.get(path)

    def loading(self) -> bool:
        return bool(self.pending)

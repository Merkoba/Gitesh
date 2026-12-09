"""The recent activity overview: merging, day labels, layout and the cache (gitesh/activity.py)."""

from __future__ import annotations

from datetime import date, datetime

from gitesh.activity import (
    FILES_SHOWN,
    MAX_SUBJECT_WIDTH,
    Action,
    ActivityCache,
    RepoFeed,
    activity_key,
    activity_lines,
    clip_text,
    day_label,
    merge_events,
    summary_text,
)
from gitesh.git import ActivityCommit, ActivityFile, RecentTag, RepoActivity, RepoStatus

NOW = datetime(2026, 12, 7, 18, 0)


def stamp(day: int, hour: int) -> int:
    """Unix time of a local time in December 2026."""
    return int(datetime(2026, 12, day, hour, 0).timestamp())


def commit(
    sha: str, time: int, files: int = 1, email: str = "me@x", pushed: bool = True
) -> ActivityCommit:
    return ActivityCommit(
        sha=sha,
        short=sha[:3],
        subject=f"Commit {sha}",
        author="Someone" if email != "me@x" else "Me",
        email=email,
        time=time,
        files=[ActivityFile(f"file{index}.py", 2, 1) for index in range(files)],
        pushed=pushed,
    )


def feed(
    path: str,
    commits: list[ActivityCommit],
    tags: list[RecentTag] | None = None,
    ahead: int = 0,
) -> RepoFeed:
    return RepoFeed(
        path, path.upper(), RepoActivity(commits, tags or [], "me@x"), ahead
    )


def text_of(parts: list[tuple[str, str]]) -> list[str]:
    return "".join(text for text, _tag in parts).split("\n")


def test_merge_events_newest_first_and_limit() -> None:
    feeds = [
        feed("a", [commit("a1", stamp(7, 10)), commit("a2", stamp(5, 10))]),
        feed(
            "b",
            [commit("b1", stamp(6, 10), email="other@x")],
            [RecentTag("v1", stamp(4, 9))],
        ),
    ]

    events, truncated = merge_events(feeds, 10)
    assert not truncated

    assert [event.commit.sha if event.commit else "tag" for event in events] == [
        "a1",
        "b1",
        "a2",
        "tag",
    ]

    assert [event.mine for event in events[:3]] == [True, False, True]

    # Over the limit: the oldest commits go, and tags older than the kept ones too.
    events, truncated = merge_events(feeds, 2)
    assert truncated
    assert [event.commit.sha for event in events if event.commit] == ["a1", "b1"]
    assert all(event.tag is None for event in events)


def test_merge_events_tag_above_its_commit() -> None:
    """A lightweight tag has its commit's time: on a tie it was made after, so it goes above."""
    feeds = [feed("a", [commit("a1", stamp(7, 10))], [RecentTag("v1", stamp(7, 10))])]
    events, _truncated = merge_events(feeds, 10)
    assert [event.tag is not None for event in events] == [True, False]


def test_merge_events_skips_loading_repos() -> None:
    feeds = [RepoFeed("a", "A", None), feed("b", [commit("b1", 5)])]
    events, _truncated = merge_events(feeds, 10)
    assert [event.repo_path for event in events] == ["b"]


def test_day_label() -> None:
    today = date(2026, 12, 7)
    assert day_label(today, today) == "Today"
    assert day_label(date(2026, 12, 6), today) == "Yesterday"
    assert day_label(date(2026, 12, 3), today) == "Thursday, December 3"

    assert (
        day_label(date(2025, 12, 31), date(2026, 1, 2))
        == "Wednesday, December 31, 2025"
    )


def test_summary_text() -> None:
    events, truncated = merge_events(
        [feed("a", [commit("a1", 1, files=2)]), feed("b", [commit("b1", 2)])], 10
    )

    assert (
        summary_text(events, 7, truncated)
        == "Last 7 days  ·  2 commits in 2 repos  ·  +6 -3"
    )

    assert summary_text([], 1, False) == "Last day  ·  no commits"


def test_activity_lines_groups_days_and_actions() -> None:
    feeds = [
        feed(
            "a",
            [commit("a1", stamp(7, 14), pushed=False), commit("a2", stamp(6, 9))],
            ahead=1,
        ),
        feed(
            "b",
            [commit("b1", stamp(7, 11), email="other@x")],
            [RecentTag("v2", stamp(6, 12))],
        ),
    ]

    layout = activity_lines(feeds, 7, NOW, set(), set())
    lines = text_of(layout.parts)
    assert lines[0].startswith("Last 7 days")
    assert lines[2] == "↑ 1 unpushed commit in A  ·  show them"
    assert layout.actions[3] == Action("unpushed", "a")

    assert lines[3:7] == [
        "",
        "TODAY",
        "▸  2:00 pm  A  ↑ Commit a1   +2 -1  ·  1 file",
        "▸ 11:00 am  B  Commit b1  ·  Someone   +2 -1  ·  1 file",
    ]

    assert lines[7:11] == [
        "",
        "YESTERDAY",
        "  12:00 pm  B  ⚑ Tagged v2",
        "▸  9:00 am  A  Commit a2   +2 -1  ·  1 file",
    ]

    assert layout.actions[6] == Action("toggle", "a", "a1")
    assert 10 not in layout.actions


def test_activity_lines_opened_commit_lists_files() -> None:
    feeds = [feed("a", [commit("a1", stamp(7, 14), files=FILES_SHOWN + 5)])]
    layout = activity_lines(feeds, 7, NOW, {("a", "a1")}, set())
    lines = text_of(layout.parts)
    start = lines.index("▾  2:00 pm  A  Commit a1   +50 -25  ·  25 files")
    indent = " " * 13
    assert lines[start + 1] == f"{indent}├ file0.py  +2 -1"
    assert layout.actions[start + 2] == Action("file", "a", "a1", "file0.py")
    assert lines[start + FILES_SHOWN] == f"{indent}├ file{FILES_SHOWN - 1}.py  +2 -1"

    # The "… more" line closes the tree guide.
    assert lines[start + 1 + FILES_SHOWN] == f"{indent}└ … 5 more files"
    assert layout.actions[start + 2 + FILES_SHOWN] == Action("more", "a", "a1")

    # "… more" lists them all.
    layout = activity_lines(feeds, 7, NOW, {("a", "a1")}, {("a", "a1")})

    assert (
        sum(action.kind == "file" for action in layout.actions.values())
        == FILES_SHOWN + 5
    )


def test_activity_lines_opened_group_tags() -> None:
    files = [ActivityFile("gitesh/git.py", 3, 0), ActivityFile("README.md", 1, 2)]
    opened = commit("a1", stamp(7, 14))
    opened.files = files
    feeds = [feed("a", [opened])]
    parts = activity_lines(feeds, 7, NOW, {("a", "a1")}, set()).parts
    lines = text_of(parts)
    start = lines.index("▾  2:00 pm  A  Commit a1   +4 -2  ·  2 files")
    assert lines[start + 1].endswith("├ gitesh/git.py  +3 -0")
    assert lines[start + 2].endswith("└ README.md  +1 -2")

    # The folder part is dim, the counts colored, and the last file closes the group.
    assert ("gitesh/", "path_dir") in parts
    assert ("git.py", "path") in parts
    assert ("+3", "stat_added") in parts
    assert ("-0", "stat_deleted") in parts
    assert ("README.md", "path group_end") in parts
    assert ("\n", "group_end") in parts

    # Nothing is added above the opened commit's line, so it doesn't move or grow.
    assert ("▾ ", "marker") in parts

    # A closed commit has no group tags.
    closed = activity_lines(feeds, 7, NOW, set(), set()).parts
    assert not any("group" in tag for _text, tag in closed)


def test_activity_lines_same_input_same_layout() -> None:
    # The view skips rebuilding (and keeps hover and clicks) when the layout is equal.
    feeds = [feed("a", [commit("a1", stamp(7, 14), files=3)])]
    first = activity_lines(feeds, 7, NOW, {("a", "a1")}, set())
    second = activity_lines(feeds, 7, NOW, {("a", "a1")}, set())
    assert first.parts == second.parts
    assert first.actions == second.actions
    assert activity_lines(feeds, 7, NOW, set(), set()).parts != first.parts


def test_activity_lines_empty_states() -> None:
    assert (
        text_of(activity_lines([], 7, NOW, set(), set(), loading=True).parts)[2]
        == "Loading…"
    )

    lines = text_of(activity_lines([feed("a", [])], 3, NOW, set(), set()).parts)
    assert lines[2] == "Nothing was committed in the last 3 days."

    broken = RepoFeed("a", "A", None, error="bad repo")
    assert "Could not read A: bad repo" in text_of(
        activity_lines([broken], 7, NOW, set(), set()).parts
    )


def test_activity_cache() -> None:
    cache = ActivityCache()
    assert cache.start({"a": 1, "b": 1}) == ["a", "b"]

    # Already being fetched: not again.
    assert cache.start({"a": 1, "b": 1}) == []
    assert cache.loading()

    cache.store("a", 1, RepoActivity())
    cache.store("b", 1, None, "failed")
    assert not cache.loading()
    assert cache.start({"a": 1, "b": 1}) == []
    assert cache.start({"a": 2}) == ["a"]

    # Removed repos are forgotten.
    assert cache.get("b") is None


def test_activity_key_changes() -> None:
    today = date(2026, 12, 7)
    status = RepoStatus(head="abc", ahead=1)
    key = activity_key(status, 0, 7, today)
    assert key == activity_key(RepoStatus(head="abc", ahead=1), 0, 7, today)
    assert key != activity_key(RepoStatus(head="def", ahead=1), 0, 7, today)
    assert key != activity_key(status, 1, 7, today)
    assert key != activity_key(status, 0, 7, date(2026, 12, 8))


def test_clip_text() -> None:
    assert clip_text("short", 10) == "short"
    assert clip_text("exactly10!", 10) == "exactly10!"
    assert clip_text("a long subject here", 10) == "a long su…"
    assert clip_text("a long  subject", 9) == "a long…"


def test_activity_lines_clips_long_subjects_with_hint() -> None:
    long = commit("a1", stamp(7, 14))
    long.subject = "x" * (MAX_SUBJECT_WIDTH + 20)
    short = commit("a2", stamp(7, 10))
    layout = activity_lines([feed("a", [long, short])], 7, NOW, set(), set())
    lines = text_of(layout.parts)
    clipped = "x" * (MAX_SUBJECT_WIDTH - 1) + "…"
    number = next(index for index, line in enumerate(lines, 1) if clipped in line)
    assert long.subject not in "\n".join(lines)
    assert layout.hints == {number: long.subject}

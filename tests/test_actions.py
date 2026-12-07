"""RepoActions logic that doesn't need a window (gitesh/actions.py), with a fake App."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import pytest

from gitesh import actions as actions_module
from gitesh import git
from gitesh.actions import RepoActions
from gitesh.git import CommittedFile, RepoStatus, UnpushedCommit

if TYPE_CHECKING:
    from gitesh.app import App


class SyncRunner:
    """Runs the work right away, or keeps it for later when hold is set."""

    def __init__(self) -> None:
        self.hold = False
        self.held: list[Callable[[], None]] = []

    def run(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def call() -> None:
            result = work()

            if on_done is not None:
                on_done(result)

        if self.hold:
            self.held.append(call)
        else:
            call()


@dataclass
class FakeEntry:
    name: str = "r"


@dataclass
class FakeState:
    status: RepoStatus
    entry: FakeEntry = field(default_factory=FakeEntry)


@dataclass
class FakeApp:
    runner: SyncRunner = field(default_factory=SyncRunner)
    repos: dict[str, FakeState] = field(default_factory=dict)
    root: None = None


COMMITS = [UnpushedCommit("a" * 40, "aaa", "One", "now", [CommittedFile("a.py", "M")])]


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace git.unpushed_commits, recording each call's repo."""
    calls: list[str] = []

    def fake(repo: str, _has_upstream: bool, _limit: int = 300) -> list[UnpushedCommit]:
        calls.append(repo)
        return COMMITS

    monkeypatch.setattr(git, "unpushed_commits", fake)
    return calls


def make_actions(app: FakeApp) -> RepoActions:
    return RepoActions(cast("App", app))


def test_push_hint_is_cached(git_calls: list[str]) -> None:
    app = FakeApp()
    app.repos["/r"] = FakeState(RepoStatus(upstream="origin/main", ahead=1, head="h1"))
    actions = make_actions(app)
    texts: list[str] = []

    # Hovering again and again runs git once.
    for _ in range(3):
        actions.push_hint("/r", texts.append)

    assert git_calls == ["/r"]
    assert texts == ["1 commit touching 1 file:\na.py"] * 3

    # A new commit (HEAD and ahead change) builds it again.
    app.repos["/r"].status = RepoStatus(upstream="origin/main", ahead=2, head="h2")
    actions.push_hint("/r", texts.append)
    assert git_calls == ["/r", "/r"]


def test_push_hint_nothing_to_push(git_calls: list[str]) -> None:
    app = FakeApp()
    app.repos["/r"] = FakeState(RepoStatus(upstream="origin/main", ahead=0, head="h1"))
    texts: list[str] = []
    make_actions(app).push_hint("/r", texts.append)
    assert (git_calls, texts) == ([], [""])


def test_push_hint_one_request_at_a_time(git_calls: list[str]) -> None:
    app = FakeApp()
    app.runner.hold = True
    app.repos["/r"] = FakeState(RepoStatus(upstream="origin/main", ahead=1, head="h1"))
    actions = make_actions(app)
    texts: list[str] = []

    # Re-entering the button while git still runs doesn't start another call.
    actions.push_hint("/r", texts.append)
    actions.push_hint("/r", texts.append)
    assert len(app.runner.held) == 1

    app.runner.held[0]()
    assert git_calls == ["/r"]
    assert texts == ["1 commit touching 1 file:\na.py"]


@pytest.mark.parametrize(
    ("after_undo", "left", "shown"),
    [(False, [], 1), (False, COMMITS, 1), (True, COMMITS, 1), (True, [], 0)],
)
def test_unpushed_list_reopens_while_commits_remain(
    monkeypatch: pytest.MonkeyPatch,
    after_undo: bool,
    left: list[UnpushedCommit],
    shown: int,
) -> None:
    # Opened from the menu it always shows (even empty); after an undo only if
    # there's still something to undo.
    dialogs: list[list[UnpushedCommit]] = []
    monkeypatch.setattr(git, "unpushed_commits", lambda *_args: left)

    monkeypatch.setattr(
        actions_module,
        "show_unpushed",
        lambda _root, _name, commits, *_rest: dialogs.append(commits),
    )

    app = FakeApp()
    app.repos["/r"] = FakeState(RepoStatus(upstream="origin/main", ahead=1))
    make_actions(app).show_unpushed("/r", after_undo=after_undo)
    assert len(dialogs) == shown

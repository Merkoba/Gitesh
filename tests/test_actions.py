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


@dataclass
class FakeToasts:
    shown: list[tuple[str, str]] = field(default_factory=list)

    def show(self, text: str, kind: str) -> None:
        self.shown.append((text, kind))


@dataclass
class FakeSettings:
    notify_on_push: bool = False


@dataclass
class TagApp(FakeApp):
    """A FakeApp whose run_repo_task runs right away and records the busy texts."""

    toasts: FakeToasts = field(default_factory=FakeToasts)
    settings: FakeSettings = field(default_factory=FakeSettings)
    busy_texts: list[str] = field(default_factory=list)

    def run_repo_task(
        self,
        _path: str,
        busy_text: str,
        work: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        *_rest: Any,
    ) -> None:
        self.busy_texts.append(busy_text)
        result = work()

        if on_done is not None:
            on_done(result)


@pytest.fixture
def tag_git(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the git calls of create_tag, recording them.

    Names with spaces are invalid and "v-taken" already exists.
    """
    calls: list[str] = []

    def record(name: str, result: Any = None) -> Callable[..., Any]:
        def fake(*args: Any) -> Any:
            calls.append(" ".join([name, *[str(arg) for arg in args[1:]]]))
            return result

        return fake

    monkeypatch.setattr(git, "commit_count", record("commit_count", 42))
    monkeypatch.setattr(git, "preferred_remote", record("preferred_remote", "origin"))
    monkeypatch.setattr(git, "unpushed_count", record("unpushed_count", 1))
    monkeypatch.setattr(git, "push", record("push"))
    monkeypatch.setattr(git, "create_and_push_tag", record("create_and_push_tag"))
    monkeypatch.setattr(git, "valid_tag_name", lambda _repo, name: " " not in name)

    monkeypatch.setattr(
        git, "tag_exists", lambda _repo, name, _remote: name == "v-taken"
    )

    return calls


def make_tag_app() -> TagApp:
    app = TagApp()
    app.repos["/r"] = FakeState(RepoStatus(upstream="origin/main", ahead=1))
    return app


def test_create_tag_with_typed_name(tag_git: list[str]) -> None:
    app = make_tag_app()
    make_actions(app).create_tag("/r", "v1.0")

    # The commit count is never asked for when a name was typed.
    assert tag_git == [
        "preferred_remote",
        "unpushed_count True",
        "push True",
        "create_and_push_tag v1.0 origin",
    ]

    assert app.busy_texts == ["Tagging v1.0…"]
    assert app.toasts.shown == [("Tagged r as v1.0 and pushed it", "success")]


def test_create_tag_empty_name_uses_commit_count(tag_git: list[str]) -> None:
    app = make_tag_app()
    make_actions(app).create_tag("/r", "")
    assert tag_git[0] == "commit_count"
    assert tag_git[-1] == "create_and_push_tag 42 origin"
    assert app.busy_texts == ["Tagging…"]


@pytest.mark.parametrize("name", ["bad name", "v-taken"])
def test_create_tag_refused_pushes_nothing(tag_git: list[str], name: str) -> None:
    app = make_tag_app()
    make_actions(app).create_tag("/r", name)
    assert not [call for call in tag_git if call.startswith(("push", "create"))]
    assert [kind for _text, kind in app.toasts.shown] == ["warning"]

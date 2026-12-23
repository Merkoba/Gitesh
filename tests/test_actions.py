"""RepoActions logic that doesn't need a window (gitesh/actions.py), with a fake App."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from gitesh import actions as actions_module
from gitesh import git, github
from gitesh.actions import RepoActions, push_outcome
from gitesh.branches import BranchChoice
from gitesh.git import CommittedFile, FileChange, RepoStatus, UnpushedCommit
from gitesh.github import ReleaseRequest
from gitesh.release import ReleaseSetup
from gitesh.widgets.merge_dialog import MergeChoice

if TYPE_CHECKING:
    from gitesh.app import App


class SyncRunner:
    """Runs the work right away. A failure goes to on_error, like in the real runner."""

    def run(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        try:
            result = work()
        except Exception as exc:
            if on_error is None:
                raise

            on_error(exc)
            return

        if on_done is not None:
            on_done(result)


@dataclass
class FakeEntry:
    name: str = "r"


@dataclass
class FakeState:
    status: RepoStatus
    entry: FakeEntry = field(default_factory=FakeEntry)
    busy: bool = False


@dataclass
class FakeApp:
    runner: SyncRunner = field(default_factory=SyncRunner)
    repos: dict[str, FakeState] = field(default_factory=dict)
    root: None = None


COMMITS = [UnpushedCommit("a" * 40, "aaa", "One", "now", [CommittedFile("a.py", "M")])]


def make_actions(app: FakeApp) -> RepoActions:
    return RepoActions(cast("App", app))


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

    def show(self, text: str, kind: str, **_options: Any) -> None:
        self.shown.append((text, kind))


@dataclass
class FakeSettings:
    notify_on_push: bool = False
    push_on_commit: bool = False
    confirm_push: bool = False
    merge_squash: bool = False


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


@dataclass
class FakeCard:
    cleared: int = 0
    flashed: int = 0

    def clear_message(self) -> None:
        self.cleared += 1

    def flash_message(self) -> None:
        self.flashed += 1


@dataclass
class FakeHistory:
    added: list[tuple[str, str]] = field(default_factory=list)

    def add(self, path: str, message: str) -> None:
        self.added.append((path, message))


@dataclass
class CommitState(FakeState):
    card: FakeCard = field(default_factory=FakeCard)


@dataclass
class CommitApp(TagApp):
    """A TagApp that can commit: a card to clear and a message history."""

    commit_history: FakeHistory = field(default_factory=FakeHistory)


def make_commit_app(push_on_commit: bool = False) -> CommitApp:
    """A CommitApp with one repo "/r" that has a modified file."""
    app = CommitApp(settings=FakeSettings(push_on_commit=push_on_commit))
    app.repos["/r"] = CommitState(RepoStatus(files=[git.FileChange("a.py", "M")]))
    return app


def record_pushes(
    monkeypatch: pytest.MonkeyPatch, actions: RepoActions
) -> list[tuple[str, bool]]:
    """Replace actions.push, recording (path, confirm) for each call."""
    calls: list[tuple[str, bool]] = []

    def fake_push(path: str, confirm: bool = True) -> None:
        calls.append((path, confirm))

    monkeypatch.setattr(actions, "push", fake_push)
    return calls


@pytest.mark.parametrize(
    ("push", "push_on_commit", "pushed"),
    [
        (False, False, []),
        (True, False, [("/r", False)]),
        (False, True, [("/r", False)]),
    ],
)
def test_commit_pushes_after_when_asked(
    monkeypatch: pytest.MonkeyPatch,
    push: bool,
    push_on_commit: bool,
    pushed: list[tuple[str, bool]],
) -> None:
    # Ctrl+Enter (push=True) and push_on_commit both push right after, without asking.
    monkeypatch.setattr(git, "commit_all", lambda *_args: None)
    app = make_commit_app(push_on_commit)
    actions = make_actions(app)
    calls = record_pushes(monkeypatch, actions)
    actions.commit("/r", " Fix ", push=push)
    assert calls == pushed
    assert app.commit_history.added == [("/r", "Fix")]


def test_commit_without_message_never_pushes(monkeypatch: pytest.MonkeyPatch) -> None:
    app = make_commit_app()
    actions = make_actions(app)
    calls = record_pushes(monkeypatch, actions)
    actions.commit("/r", "  ", push=True)
    assert calls == []
    assert cast("CommitState", app.repos["/r"]).card.flashed == 1


SETUP = ReleaseSetup("github.com/o/r", "origin", None, "")


@pytest.mark.parametrize(
    ("local", "remote", "expected"),
    [
        # A new tag: unpushed commits first, then the tag on HEAD.
        (
            False,
            False,
            ["unpushed_count True", "push True", "create_and_push_tag v1 origin"],
        ),
        # A tag that only exists here is pushed as it is (wherever it points).
        (True, False, ["push_tag v1 origin"]),
        # Already on GitHub: nothing to push.
        (False, True, []),
    ],
)
def test_publish_release_tag_steps(
    tag_git: list[str],
    monkeypatch: pytest.MonkeyPatch,
    local: bool,
    remote: bool,
    expected: list[str],
) -> None:
    releases: list[str] = []

    def push_tag(_repo: str, name: str, remote_name: str) -> None:
        tag_git.append(f"push_tag {name} {remote_name}")

    def create_release(*_args: Any) -> str:
        releases.append("create")
        return "https://u"

    def edit_release(*_args: Any) -> str:
        releases.append("edit")
        return "https://u"

    monkeypatch.setattr(git, "local_tag_exists", lambda *_args: local)
    monkeypatch.setattr(git, "remote_tag_exists", lambda *_args: remote)
    monkeypatch.setattr(git, "push_tag", push_tag)
    monkeypatch.setattr(github, "create_release", create_release)
    monkeypatch.setattr(github, "edit_release", edit_release)
    app = make_tag_app()
    make_actions(app).publish_release("/r", SETUP, ReleaseRequest("v1"), edit=False)
    assert tag_git == expected
    assert releases == ["create"]
    assert app.busy_texts == ["Releasing v1…"]
    assert app.toasts.shown == [("Released v1 of r", "success")]


def test_publish_release_refused_while_busy(tag_git: list[str]) -> None:
    app = make_tag_app()
    app.repos["/r"].busy = True
    make_actions(app).publish_release("/r", SETUP, ReleaseRequest("v1"), edit=False)
    assert tag_git == []
    assert app.busy_texts == []
    assert app.toasts.shown == [("r is busy. Release v1 not made.", "warning")]


def test_publish_release_edits_existing(
    tag_git: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    edited: list[ReleaseRequest] = []

    def edit_release(_repo: str, _slug: str, request: ReleaseRequest) -> str:
        edited.append(request)
        return ""

    monkeypatch.setattr(git, "remote_tag_exists", lambda *_args: True)
    monkeypatch.setattr(github, "edit_release", edit_release)
    app = make_tag_app()
    request = ReleaseRequest("v1", draft=True)
    make_actions(app).publish_release("/r", SETUP, request, edit=True)
    assert edited == [request]
    assert tag_git == []
    assert app.toasts.shown == [("Updated the release v1 of r (draft)", "success")]


def branch_repo(tmp_path: Path) -> str:
    """A repository on main with a feature branch holding one commit found nowhere else."""

    def run(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    run("init", "-q", "-b", "main")
    run("commit", "-q", "--allow-empty", "-m", "First")
    run("switch", "-q", "-c", "feature")
    run("commit", "-q", "--allow-empty", "-m", "Only here")
    run("switch", "-q", "main")
    return str(tmp_path)


@pytest.mark.parametrize(
    ("typed", "deleted"), [(None, False), ("featur", False), ("feature", True)]
)
def test_delete_branch_with_lost_commits_needs_the_typed_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, typed: str | None, deleted: bool
) -> None:
    path = branch_repo(tmp_path)
    monkeypatch.setattr(actions_module, "ask_confirm_input", lambda _root, _spec: typed)

    # The plain confirm must not be used when commits would be lost.
    monkeypatch.setattr(
        actions_module,
        "ask_confirm",
        lambda _root, _spec: pytest.fail("plain confirm used"),
    )

    app = TagApp()
    app.repos[path] = FakeState(RepoStatus(branch="main"))
    make_actions(app).delete_branch(path, "feature")
    assert (git.branch_sha(path, "feature") is None) == deleted
    assert app.busy_texts == (["Deleting branch…"] if deleted else [])


def test_file_menu_items_reflect_disk_and_busy_state(tmp_path: Path) -> None:
    sub = tmp_path / "src"
    sub.mkdir()
    existing = sub / "app.py"
    existing.write_text("x = 1\n")
    repo = str(tmp_path)
    app = FakeApp()
    app.repos[repo] = FakeState(RepoStatus(branch="main"))
    actions = make_actions(app)

    items = {
        item.label: item
        for item in actions.file_menu_items(repo, FileChange("src/app.py", "M"))
        if not item.separator
    }

    assert items["Open in editor"].enabled is True
    assert items["Open containing folder"].enabled is True
    assert items["Copy relative path"].enabled is True
    assert items["Copy full path"].enabled is True
    assert items["Discard…"].enabled is True
    assert items["Discard…"].danger is True

    # A deleted file can't be opened in the editor, and a busy repo disables Discard.
    app.repos[repo].busy = True

    deleted_items = {
        item.label: item
        for item in actions.file_menu_items(repo, FileChange("src/gone.py", "D"))
        if not item.separator
    }

    assert deleted_items["Open in editor"].enabled is False
    assert deleted_items["Open containing folder"].enabled is True
    assert deleted_items["Discard…"].enabled is False


def merge_repo(tmp_path: Path) -> str:
    """branch_repo() checked out on feature (which adds a file), with an identity for merge commits."""
    path = branch_repo(tmp_path)
    (tmp_path / "b.txt").write_text("feature\n")

    for args in (
        ["config", "user.name", "T"],
        ["config", "user.email", "t@t"],
        ["switch", "-q", "feature"],
        ["add", "b.txt"],
        ["commit", "-q", "-m", "Add b"],
    ):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    return path


@pytest.mark.parametrize(
    ("choice", "toast"),
    [
        (None, None),
        (MergeChoice(push=False), "r: merged feature into main"),
        (MergeChoice(False, "All of it"), "r: squashed feature into main"),
    ],
)
def test_merge_branch_asks_with_the_preview(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    choice: MergeChoice | None,
    toast: str | None,
) -> None:
    path = merge_repo(tmp_path)
    asked: list[tuple[str, str, int, bool]] = []

    def ask_merge(
        _root: None, _name: str, preview: git.MergePreview, squash: bool
    ) -> MergeChoice | None:
        asked.append((preview.source, preview.target, preview.count, squash))
        return choice

    monkeypatch.setattr(actions_module, "ask_merge", ask_merge)
    app = TagApp(settings=FakeSettings(merge_squash=True))
    app.repos[path] = FakeState(RepoStatus(branch="feature"))
    make_actions(app).merge_branch(path)

    # The merge_squash setting only says how the dialog's toggle starts.
    assert asked == [("feature", "main", 2, True)]
    merged = choice is not None
    assert (git.current_branch(path) == "main") == merged
    assert app.toasts.shown == ([(toast, "success")] if toast else [])

    assert app.busy_texts == (
        ["Checking the merge…", "Merging…"] if merged else ["Checking the merge…"]
    )

    if choice is not None and choice.squash_message is not None:
        commit = git.last_commit(path)
        assert commit is not None
        assert commit.subject == "All of it"


def test_merge_branch_from_the_picker_merges_another_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # On main, the picker's Merge… on feature: main never leaves the checkout.
    path = branch_repo(tmp_path)

    for key, value in (("user.name", "T"), ("user.email", "t@t")):
        subprocess.run(["git", "config", key, value], cwd=tmp_path, check=True)

    monkeypatch.setattr(
        actions_module, "ask_merge", lambda *_args: MergeChoice(push=False)
    )

    app = TagApp()
    app.repos[path] = FakeState(RepoStatus(branch="main"))
    actions = make_actions(app)
    choice = BranchChoice("merge", "feature")
    actions.run_branch_choice(path, choice, git.list_branches(path))
    assert git.current_branch(path) == "main"
    assert git.branch_sha(path, "main") == git.branch_sha(path, "feature")
    assert app.toasts.shown == [("r: merged feature into main", "success")]


@pytest.mark.parametrize(
    ("status", "warning"),
    [
        (
            RepoStatus(branch="feature", files=[FileChange("a.py", "M")]),
            "r: commit or discard the changes before merging",
        ),
        (
            RepoStatus(branch="(detached)"),
            "r: check out a branch before merging (HEAD is detached)",
        ),
    ],
)
def test_merge_branch_refused_before_looking(
    monkeypatch: pytest.MonkeyPatch, status: RepoStatus, warning: str
) -> None:
    monkeypatch.setattr(
        git, "merge_preview", lambda *_args: pytest.fail("preview loaded")
    )

    app = TagApp()
    app.repos["/r"] = FakeState(status)
    make_actions(app).merge_branch("/r")
    assert app.toasts.shown == [(warning, "warning")]


def test_merge_branch_with_nothing_to_merge_or_on_main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = merge_repo(tmp_path)

    monkeypatch.setattr(
        actions_module, "ask_merge", lambda *_args: pytest.fail("dialog shown")
    )

    # On the main branch: the preview's refusal is a notification, not an error dialog.
    subprocess.run(["git", "switch", "-q", "main"], cwd=tmp_path, check=True)
    app = TagApp()
    app.repos[path] = FakeState(RepoStatus(branch="main"))
    make_actions(app).merge_branch(path)
    assert app.toasts.shown[0][1] == "warning"
    assert "main is the main branch" in app.toasts.shown[0][0]

    # A branch main already has.
    subprocess.run(["git", "switch", "-q", "-c", "same"], cwd=tmp_path, check=True)
    app = TagApp()
    app.repos[path] = FakeState(RepoStatus(branch="same"))
    make_actions(app).merge_branch(path)
    assert app.toasts.shown == [("r: main already has every commit of same", "info")]


def test_push_outcome_only_says_pushed_when_something_was() -> None:
    assert push_outcome("Hue", "main", 2, True) == ("Hue: 2 commits pushed", "success")
    assert push_outcome("Hue", "new", 0, False) == ("Hue: Branch published", "success")

    # The bug: an up to date branch was reported as "Branch pushed".
    message, kind = push_outcome("Hue", "main", 0, True)
    assert message == "Hue: Nothing to push on main, it was already up to date"
    assert kind == "info"


def test_push_outcome_names_a_branch_that_is_not_checked_out() -> None:
    pushed = push_outcome("Hue", "ui", 1, True, current=False)
    assert pushed == ("Hue: 1 commit pushed on ui", "success")
    published = push_outcome("Hue", "ui", 0, False, current=False)
    assert published == ("Hue: ui published", "success")


@pytest.mark.parametrize("confirmed", [True, False])
def test_push_branch_from_the_picker_keeps_the_checkout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    confirmed: bool,
) -> None:
    path = branch_repo(tmp_path)
    remote = tmp_path_factory.mktemp("remote")
    add_remote = ["git", "remote", "add", "origin", str(remote)]
    subprocess.run(["git", "init", "-q", "--bare"], cwd=remote, check=True)
    subprocess.run(add_remote, cwd=path, check=True)
    asked: list[str] = []

    def confirm(_root: object, spec: Any) -> bool:
        asked.append(spec.detail)
        return confirmed

    monkeypatch.setattr(actions_module, "ask_confirm", confirm)
    app = TagApp()
    app.settings.confirm_push = True
    app.repos[path] = FakeState(RepoStatus(branch="main"))
    branches = {branch.name: branch for branch in git.list_branches(path).branches}
    choice = BranchChoice("push", "feature", branches["feature"])
    make_actions(app).run_branch_choice(path, choice, git.BranchList())
    assert len(asked) == 1
    assert "feature has no upstream yet" in asked[0]
    assert git.current_branch(path) == "main"
    pushed = git.run_git(str(remote), ["branch", "--list", "feature"])

    if confirmed:
        assert "feature" in pushed
        assert app.toasts.shown == [("r: 2 commits pushed on feature", "success")]
    else:
        assert pushed == ""
        assert app.toasts.shown == []


@pytest.mark.parametrize(
    ("typed", "kind", "changed"),
    [
        (None, None, False),
        ("{old}", None, False),
        ("bad url", "warning", False),
        ("{new}", "success", True),
        ("{missing}", "warning", True),
    ],
)
def test_change_remote_url(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    typed: str | None,
    kind: str | None,
    changed: bool,
) -> None:
    # Canceling, the same URL and an unusable one change nothing. A URL that can't
    # be fetched is still set, with a warning instead of the success toast.
    path = branch_repo(tmp_path)
    urls = {name: str(tmp_path / f"{name}.git") for name in ("old", "new", "missing")}

    for name in ("old", "new"):
        subprocess.run(["git", "init", "-q", "--bare", urls[name]], check=True)

    subprocess.run(
        ["git", "remote", "add", "origin", urls["old"]], cwd=path, check=True
    )

    answer = None if typed is None else typed.format(**urls)

    monkeypatch.setattr(
        actions_module, "ask_confirm_input", lambda _root, _spec: answer
    )

    app = TagApp()
    app.repos[path] = FakeState(RepoStatus(branch="main"))
    make_actions(app).change_remote_url(path)
    assert git.remote_info(path).url == (answer if changed else urls["old"])
    assert [shown[1] for shown in app.toasts.shown] == ([kind] if kind else [])
    assert app.busy_texts == (["Updating remote…"] if changed else [])

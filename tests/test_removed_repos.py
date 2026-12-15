"""The list of removed repositories that the Add repo wizard offers again."""

from __future__ import annotations

from pathlib import Path

from gitesh.config import RepoEntry
from gitesh.removed_repos import (
    MAX_REMOVED,
    RemovedRepos,
    custom_name,
    display_name,
    short_path,
)


def test_update_remembers_removed_repos_newest_first(tmp_path: Path) -> None:
    store = RemovedRepos(tmp_path / "state" / "removed.json")
    one = RepoEntry("one", "/r/one")
    two = RepoEntry("Second", "/r/two")
    three = RepoEntry("three", "/r/three")
    store.update([one, two, three], [two, three])
    store.update([two, three], [three])

    # Default names are stored empty, so a re-added repo keeps following its folder name.
    assert store.entries == [RepoEntry("Second", "/r/two"), RepoEntry("", "/r/one")]

    assert RemovedRepos(store.path).entries == store.entries


def test_update_drops_repos_added_back(tmp_path: Path) -> None:
    store = RemovedRepos(tmp_path / "removed.json")
    one = RepoEntry("one", "/r/one")
    two = RepoEntry("two", "/r/two")
    store.update([one, two], [])
    store.update([], [one])
    assert [entry.path for entry in store.entries] == ["/r/two"]

    # Removing it again moves it to the top instead of listing it twice.
    store.update([one], [])
    store.update([two], [])
    assert [entry.path for entry in store.entries] == ["/r/two", "/r/one"]


def test_update_without_changes_writes_nothing(tmp_path: Path) -> None:
    store = RemovedRepos(tmp_path / "removed.json")
    one = RepoEntry("one", "/r/one")
    store.update([one], [one])
    assert store.entries == []
    assert not store.path.exists()


def test_update_caps_the_list(tmp_path: Path) -> None:
    store = RemovedRepos(tmp_path / "removed.json")

    for index in range(MAX_REMOVED + 5):
        store.update([RepoEntry(str(index), f"/r/{index}")], [])

    assert len(store.entries) == MAX_REMOVED
    assert store.entries[0].path == f"/r/{MAX_REMOVED + 4}"


def test_forget(tmp_path: Path) -> None:
    store = RemovedRepos(tmp_path / "removed.json")
    store.update([RepoEntry("one", "/r/one"), RepoEntry("two", "/r/two")], [])
    store.forget("/r/one")
    store.forget("/r/unknown")
    assert [entry.path for entry in RemovedRepos(store.path).entries] == ["/r/two"]


def test_available_hides_registered_and_missing_folders(tmp_path: Path) -> None:
    here = tmp_path / "here"
    listed = tmp_path / "listed"
    here.mkdir()
    listed.mkdir()
    store = RemovedRepos(tmp_path / "removed.json")
    gone = RepoEntry("gone", str(tmp_path / "gone"))
    store.update([RepoEntry("here", str(here)), RepoEntry("l", str(listed)), gone], [])
    assert store.available([str(listed)]) == [RepoEntry("", str(here))]

    # A missing folder is hidden, not forgotten.
    assert len(store.entries) == 3


def test_bad_files_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "removed.json"
    path.write_text('{"a": 1}')
    assert RemovedRepos(path).entries == []
    path.write_text('[1, {"path": 5}, {"name": 3, "path": "/a"}, {"path": "/ok"}]')
    assert RemovedRepos(path).entries == [RepoEntry("", "/ok")]
    path.write_text("not json")
    assert RemovedRepos(path).entries == []


def test_names() -> None:
    assert custom_name(RepoEntry("app", "/r/app")) == ""
    assert custom_name(RepoEntry("My app", "/r/app")) == "My app"
    assert display_name(RepoEntry("", "/r/app")) == "app"
    assert display_name(RepoEntry("My app", "/r/app")) == "My app"


def test_short_path() -> None:
    assert short_path("/home/me/code/app", "/home/me") == "~/code/app"
    assert short_path("/home/me", "/home/me") == "~"
    assert short_path("/home/meow/app", "/home/me") == "/home/meow/app"
    assert short_path("C:\\Users\\me\\app", "C:\\Users\\me") == "~\\app"
    assert short_path("/srv/app", "/home/me") == "/srv/app"

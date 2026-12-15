"""Make release: version files, tag naming, notes from commits, tag states (gitesh/release.py)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from gitesh import github, release
from gitesh.github import ReleaseInfo
from gitesh.release import CommitNotes, TagCheck, VersionSource

SLUG = "github.com/o/r"


@pytest.mark.parametrize(
    ("name", "text", "version"),
    [
        ("package.json", json.dumps({"name": "x", "version": "23.0.0"}), "23.0.0"),
        ("pyproject.toml", '[project]\nname = "x"\nversion = "1.2.3"\n', "1.2.3"),
        ("pyproject.toml", '[tool.poetry]\nversion = "0.4.0"\n', "0.4.0"),
        (
            "Cargo.toml",
            '[package]\nname = "x"\nversion = "0.1.0-beta.2"\n',
            "0.1.0-beta.2",
        ),
        ("Cargo.toml", '[workspace.package]\nversion = "3.0.0"\n', "3.0.0"),
        ("composer.json", json.dumps({"version": "v2.1.0"}), "v2.1.0"),
        ("pubspec.yaml", "name: app\nversion: 1.0.0+5 # build\n", "1.0.0+5"),
        ("setup.cfg", "[metadata]\nname = x\nversion = 4.5\n", "4.5"),
        ("setup.py", 'setup(name="x", version="0.9.1")\n', "0.9.1"),
        ("mix.exs", 'def project do\n  [app: :x, version: "1.4.0"]\n', "1.4.0"),
        ("build.gradle.kts", 'group = "x"\nversion = "2.2.0"\n', "2.2.0"),
        ("build.gradle", "version '5.0.1'\n", "5.0.1"),
        (
            "pom.xml",
            '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><version>9</version></parent>'
            "<version>1.1.0</version></project>",
            "1.1.0",
        ),
        (
            "CMakeLists.txt",
            "cmake_minimum_required(VERSION 3.28)\n"
            "# project(old VERSION 0.1.0)\n"
            "project(matute VERSION 1.3.0 LANGUAGES C CXX)\n",
            "1.3.0",
        ),
        (
            "CMakeLists.txt",
            'PROJECT(\n  app\n  VERSION "2.0.1"\n  DESCRIPTION "x"\n)\n',
            "2.0.1",
        ),
        (
            "meson.build",
            "project(\n  'app', 'c',\n  meson_version: '>=1.0',\n  version : '0.8.2',\n)\n",
            "0.8.2",
        ),
        ("configure.ac", "dnl x\nAC_INIT([GNU Hello], [2.12], [bug@x.org])\n", "2.12"),
        ("configure.ac", "AC_INIT(hello, 1.0.4)\n", "1.0.4"),
        ("VERSION", "7.0.0\n", "7.0.0"),
    ],
)
def test_detect_version_files(
    tmp_path: Path, name: str, text: str, version: str
) -> None:
    (tmp_path / name).write_text(text)
    assert release.detect_version(str(tmp_path)) == VersionSource(name, version)


def test_detect_version_skips_unusable_files(tmp_path: Path) -> None:
    # Dynamic, broken and non-version values fall through to the next file.
    (tmp_path / "package.json").write_text("{ broken")
    (tmp_path / "pyproject.toml").write_text('[project]\ndynamic = ["version"]\n')
    (tmp_path / "Cargo.toml").write_text("[package]\nversion.workspace = true\n")
    (tmp_path / "composer.json").write_text(json.dumps({"version": "dev-main"}))
    (tmp_path / "VERSION").write_text("2.0\n")
    assert release.detect_version(str(tmp_path)) == VersionSource("VERSION", "2.0")


@pytest.mark.parametrize(
    ("name", "text"),
    [
        # A variable, no VERSION at all, a lowercase keyword (not CMake's).
        ("CMakeLists.txt", "project(app VERSION ${APP_VERSION})\n"),
        ("CMakeLists.txt", "project(app LANGUAGES C)\nset(VERSION 1.0)\n"),
        ("CMakeLists.txt", "project(app version 1.0)\n"),
        # Only meson_version, or a version from a command.
        ("meson.build", "project('app', meson_version: '>=1.0')\n"),
        ("meson.build", "project('app', version: run_command('v').stdout())\n"),
        ("configure.ac", "AC_INIT([app], m4_esyscmd([build-aux/git-version-gen]))\n"),
    ],
)
def test_detect_version_build_files_without_version(
    tmp_path: Path, name: str, text: str
) -> None:
    (tmp_path / name).write_text(text)
    assert release.detect_version(str(tmp_path)) is None


def test_detect_version_with_byte_order_mark(tmp_path: Path) -> None:
    text = json.dumps({"version": "3.1.0"})
    (tmp_path / "package.json").write_text(text, encoding="utf-8-sig")
    expected = VersionSource("package.json", "3.1.0")
    assert release.detect_version(str(tmp_path)) == expected


def test_detect_version_package_json_first(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(json.dumps({"version": "1.0.0"}))
    (tmp_path / "Cargo.toml").write_text('[package]\nversion = "2.0.0"\n')
    expected = VersionSource("package.json", "1.0.0")
    assert release.detect_version(str(tmp_path)) == expected


def test_detect_version_python_modules(tmp_path: Path) -> None:
    assert release.detect_version(str(tmp_path)) is None
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "__init__.py").write_text('__version__ = "0.0.1"\n')
    package = tmp_path / "src" / "app"
    package.mkdir(parents=True)
    (package / "info.py").write_text('APP = "x"\nVERSION: str = "1.3.0"\n')
    source = release.detect_version(str(tmp_path))
    assert source == VersionSource(str(Path("src/app/info.py")), "1.3.0")


@pytest.mark.parametrize(
    ("version", "prefix", "tag"),
    [
        ("23.0.0", "v", "v23.0.0"),
        ("v23.0.0", "v", "v23.0.0"),
        ("V2", "v", "V2"),
        ("1.0", "", "1.0"),
        ("1.0", "release-", "release-1.0"),
    ],
)
def test_tag_for_version(version: str, prefix: str, tag: str) -> None:
    assert release.tag_for_version(version, prefix) == tag


@pytest.mark.parametrize(
    "subject",
    [
        "Mods",
        "Fixes",
        "fix",
        "More changes",
        "Fix typo",
        "Update README",
        "Bump version to 1.2.3",
        "v1.2.3",
        "wip",
        "Small fixes and cleanup",
        "Merge branch 'dev' into main",
        "Merge branches 'dev' and 'fixes'",
        "Merge remote-tracking branch 'origin/main'",
        "Merge tag 'v1.2.0' into dev",
        "Merge pull request #12 from someone/dark-mode",
        'Revert "Add dark mode"',
        'Reapply "Add dark mode"',
        "revert: add dark mode",
        "fixup! Add dark mode",
        "squash! Add dark mode",
        "chore: bump deps",
        "Theme mod",
        "History fix",
        "Preset mods 2",
    ],
)
def test_filler_messages_are_skipped(subject: str) -> None:
    assert not release.is_meaningful(subject)


@pytest.mark.parametrize(
    "subject",
    [
        "Add dark mode",
        # Hand-written subjects that only start like a merge or a revert.
        "Merge branch support: preview, merge, and squash",
        "Merge pull requests from the branch picker",
        "Revert to the old layout on small screens",
        "Fix crash when the repo has no commits",
        "feat(ui): release dialog",
        "Faster startup",
        "Support Windows paths",
        "Reload animation",
        "Support Python 3",
        "Añadir modo oscuro",
        "Исправлен вылет при запуске",
    ],
)
def test_telling_messages_are_kept(subject: str) -> None:
    assert release.is_meaningful(subject)


def test_notes_from_subjects() -> None:
    subjects = [
        "add dark mode.",
        "Mods",
        "Add dark mode",
        "Fixes",
        "Panel spaces css mod 2",
        "Panel spaces css mod",
        "Update panel spaces css",
        "Support Python 3",
        "Fix crash on empty repos",
        "Save the work tree",
    ]

    text, used = release.notes_from_subjects(subjects, ["Save the work tree"])

    assert text == (
        "- Add dark mode\n- Panel spaces css mod\n- Support Python 3\n"
        "- Fix crash on empty repos"
    )

    assert used == 4
    assert release.notes_from_subjects([], []) == ("", 0)


@pytest.mark.parametrize(
    ("subject", "line"),
    [
        ("panel css mod 2", "- Panel css mod"),
        ("Panel css fix #45", "- Panel css fix #45"),
        ("Support Python 3.", "- Support Python 3"),
    ],
)
def test_note_line(subject: str, line: str) -> None:
    assert release.note_line(subject) == line


@pytest.mark.parametrize(
    ("tag", "pattern"),
    [("v23.0.0", "v*"), ("release-2", "release-*"), ("1200", None), ("", None)],
)
def test_tag_pattern(tag: str, pattern: str | None) -> None:
    assert release.tag_pattern(tag) == pattern


def info(draft: bool = False) -> ReleaseInfo:
    return ReleaseInfo("https://x", "Name", "Body", draft, False)


@pytest.mark.parametrize(
    ("check", "kind", "words"),
    [
        (TagCheck("a b", valid=False), "danger", "not a valid"),
        (
            TagCheck("v1", True, remote=True, release=info(draft=True)),
            "warning",
            "(draft): it will be edited",
        ),
        (
            TagCheck("v1", True, local=True, tag_at_head=False, tag_short="abc1234"),
            "warning",
            "older commit (abc1234), it will be pushed",
        ),
        (
            TagCheck("v1", True, local=True, remote=True, tag_at_head=False),
            "warning",
            "another commit",
        ),
        (TagCheck("v1", True, local=True, tag_at_head=True), "ok", "it will be pushed"),
        (
            TagCheck("v1", True, local=True, remote=True, tag_at_head=True),
            "ok",
            "Tag exists on GitHub",
        ),
        (TagCheck("v1", True, remote=True), "ok", "Tag exists on GitHub"),
        (TagCheck("v1", True), "ok", "New tag"),
    ],
)
def test_describe_check(check: TagCheck, kind: str, words: str) -> None:
    text, got_kind = release.describe_check(check)
    assert got_kind == kind
    assert words in text


def git_run(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def commit(repo: Path, message: str) -> None:
    git_run(repo, "commit", "-q", "--allow-empty", "-m", message)


def fake_releases(
    monkeypatch: pytest.MonkeyPatch, releases: list[tuple[str, str]]
) -> None:
    """Answer gh release list with these (tag, name) pairs."""
    monkeypatch.setattr(github, "release_list", lambda *_args: releases)


def test_commit_notes_without_github_releases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Releases are v-tags; the Tag button adds commit-count tags in between and on HEAD.
    fake_releases(monkeypatch, [])
    git_run(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "First commit of the project")
    git_run(tmp_path, "tag", "v1.0.0")
    commit(tmp_path, "Add the release dialog")
    git_run(tmp_path, "tag", "2")
    commit(tmp_path, "Mods")
    commit(tmp_path, "Read versions from Cargo files")
    git_run(tmp_path, "tag", "4")
    notes = release.commit_notes(str(tmp_path), SLUG, "v1.1.0", [])
    assert notes.since == "v1.0.0"
    assert notes.text == "- Read versions from Cargo files\n- Add the release dialog"
    assert (notes.used, notes.total) == (2, 3)

    # Once the release tag exists (on HEAD, next to "4"), the range ends there.
    git_run(tmp_path, "tag", "v1.1.0")
    assert release.commit_notes(str(tmp_path), SLUG, "v1.1.0", []).since == "v1.0.0"

    # Without tags like the release's, any earlier tag is the start.
    assert release.commit_notes(str(tmp_path), SLUG, "9", []).since == "2"


def test_commit_notes_since_last_github_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Old releases used v-tags, newer ones are named "v21.x" but made on count tags.
    git_run(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "First commit of the project")
    git_run(tmp_path, "tag", "v7.8")
    commit(tmp_path, "Add the old player")
    git_run(tmp_path, "tag", "1121")
    commit(tmp_path, "Add the track list")
    git_run(tmp_path, "tag", "1122")
    commit(tmp_path, "Add shuffle mode")
    git_run(tmp_path, "tag", "1123")
    commit(tmp_path, "Fix crash on empty playlists")
    fake_releases(monkeypatch, [("1122", "v21.2"), ("1121", "v21.1"), ("v7.8", "v7.8")])
    notes = release.commit_notes(str(tmp_path), SLUG, "v22.0.0", [])

    # "1123" is a plain tag, not a release: the list starts at v21.2.
    assert notes.since == "1122"
    assert notes.since_label() == "v21.2 (tag 1122)"
    assert notes.text == "- Fix crash on empty playlists\n- Add shuffle mode"

    # gh failing (offline, signed out) falls back to the local tags.
    def offline(*_args: object) -> list[tuple[str, str]]:
        raise github.GhError(["release", "list"], "offline", 1)

    monkeypatch.setattr(github, "release_list", offline)
    assert release.commit_notes(str(tmp_path), SLUG, "v22.0.0", []).since == "v7.8"


@pytest.mark.parametrize(
    ("tag", "glob"),
    [("v1.0", "v1.0"), ("a*b", "a\\*b"), ("x?[1]", "x\\?\\[1]")],
)
def test_glob_escape(tag: str, glob: str) -> None:
    assert release.glob_escape(tag) == glob


def test_since_label() -> None:
    assert CommitNotes("", None, 0, 0).since_label() == ""
    assert CommitNotes("", "v1", 0, 0, "v1").since_label() == "v1"
    assert CommitNotes("", "1122", 0, 0, "v21.2").since_label() == "v21.2 (tag 1122)"

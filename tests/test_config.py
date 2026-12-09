"""Settings parsing and the line-based edits of the settings text (gitesh/config.py)."""

from __future__ import annotations

import shlex
import tomllib
from pathlib import Path

import pytest

from gitesh.config import (
    DEFAULT_SETTINGS_TEXT,
    SETTING_TYPES,
    SettingsError,
    Settings,
    add_repo_text,
    guess_projects_folder,
    normalize_path,
    parse_settings,
    remove_repo_text,
    restore_defaults_text,
)


def test_default_text_matches_dataclass() -> None:
    assert parse_settings(DEFAULT_SETTINGS_TEXT) == Settings()


def test_unknown_key_suggests_close_match() -> None:
    with pytest.raises(SettingsError, match='Did you mean "push_on_commit"'):
        parse_settings("push_on_comit = true")


def test_default_text_lists_every_setting() -> None:
    # The default text doubles as the settings reference, so no setting may be missing.
    assert set(tomllib.loads(DEFAULT_SETTINGS_TEXT)) == set(SETTING_TYPES)


def test_stale_key_points_to_reference() -> None:
    with pytest.raises(SettingsError, match=r"renamed or removed.*Reference"):
        parse_settings("totally_gone_setting = 5")


def test_stale_key_in_repo_block_is_rejected() -> None:
    with pytest.raises(SettingsError, match='Unknown setting "branch" in repo #1'):
        parse_settings("[[repo]]\npath = '/tmp/x'\nbranch = 'main'")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("poll_interval = 0.1", "at least"),
        ("push_on_commit = 1", "true or false"),
        ("context_lines = true", "whole number"),
        ('default_view = "split"', "default_view"),
        ('editor = "  "', "editor"),
        ('message_command = "claude -p \'unclosed"', "message_command"),
        ("[[repo]]\nname = 'x'", "path"),
        ("editor = ", "TOML syntax error"),
    ],
)
def test_invalid_values(text: str, message: str) -> None:
    with pytest.raises(SettingsError, match=message):
        parse_settings(text)


def test_int_poll_interval_becomes_float() -> None:
    settings = parse_settings("poll_interval = 3")
    assert settings.poll_interval == pytest.approx(3.0)
    assert isinstance(settings.poll_interval, float)


def test_message_command_examples_parse_with_apostrophes() -> None:
    """The commented message_command examples work when uncommented, apostrophes included."""
    prefix = "#   message_command = "

    examples = [
        line.removeprefix("#   ")
        for line in DEFAULT_SETTINGS_TEXT.splitlines()
        if line.startswith(prefix)
    ]

    assert examples
    assert any("'t " in line for line in examples)

    for line in examples:
        command = parse_settings(line).message_command
        args = shlex.split(command)
        assert args[0] == "claude"
        assert args[-1].endswith("Output only the message.")


def test_repos_get_default_names_and_reject_duplicates() -> None:
    settings = parse_settings('[[repo]]\npath = "/tmp/some/proj"\n')
    assert settings.repos[0].name == "proj"
    assert settings.repos[0].path == normalize_path("/tmp/some/proj")

    with pytest.raises(SettingsError, match="twice"):
        parse_settings('[[repo]]\npath = "/a"\n\n[[repo]]\npath = "/a/"\n')


def test_add_and_remove_repo_text_keep_comments() -> None:
    text = add_repo_text(DEFAULT_SETTINGS_TEXT, "Mine", "/tmp/mine")
    text = add_repo_text(text, "", "/tmp/other")
    names = [repo.name for repo in parse_settings(text).repos]
    assert names == ["Mine", "other"]

    removed = remove_repo_text(text, "/tmp/mine")
    assert [repo.name for repo in parse_settings(removed).repos] == ["other"]
    assert "# Gitesh settings" in removed
    assert "\n\n\n" not in removed

    with pytest.raises(SettingsError):
        remove_repo_text(removed, "/tmp/mine")


def test_restore_defaults_keeps_repos() -> None:
    text = add_repo_text("editor = 'vim'\n", "Mine", "/tmp/mine")
    restored = restore_defaults_text(text)
    settings = parse_settings(restored)
    assert settings.editor == Settings().editor
    assert [repo.name for repo in settings.repos] == ["Mine"]


def test_guess_projects_folder_picks_the_most_common_parent(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    other = tmp_path / "other"
    projects.mkdir()
    other.mkdir()

    paths = [
        str(projects / "app"),
        str(other / "tool"),
        str(projects / "lib"),
    ]

    assert guess_projects_folder(paths) == str(projects)


def test_guess_projects_folder_prefers_the_latest_repo_on_ties(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    paths = [str(first / "a"), str(second / "b")]
    assert guess_projects_folder(paths) == str(second)


def test_guess_projects_folder_skips_missing_folders(tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    kept.mkdir()
    gone = tmp_path / "gone"
    paths = [str(kept / "a"), str(gone / "b"), str(gone / "c")]
    assert guess_projects_folder(paths) == str(kept)
    assert guess_projects_folder([str(gone / "b")]) is None
    assert guess_projects_folder([]) is None

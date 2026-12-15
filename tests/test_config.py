"""Settings parsing and the line-based edits of the settings text (gitesh/config.py)."""

from __future__ import annotations

import shlex
import tomllib
from pathlib import Path

import pytest

from gitesh import config
from gitesh.config import (
    DEFAULT_SETTINGS_TEXT,
    SETTING_TYPES,
    STARTER_SETTINGS_TEXT,
    SettingsError,
    Settings,
    add_repo_text,
    guess_projects_folder,
    insert_settings_text,
    move_repo_text,
    normalize_path,
    parse_settings,
    remove_repo_text,
    restore_defaults_text,
    top_level_keys,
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


def test_remove_repo_text_takes_the_attached_comment() -> None:
    text = (
        "# Registered repositories.\n\n"
        "# Work\n"
        '[[repo]]\npath = "/tmp/one"\n\n'
        "# Loose note\n\n"
        "# Fun\n"
        "# (weekends)\n"
        '[[repo]]\npath = "/tmp/two"\n'
    )

    assert remove_repo_text(text, "/tmp/two") == (
        '# Registered repositories.\n\n# Work\n[[repo]]\npath = "/tmp/one"\n\n# Loose note\n'
    )

    assert remove_repo_text(text, "/tmp/one") == (
        "# Registered repositories.\n\n"
        "# Loose note\n\n"
        "# Fun\n"
        "# (weekends)\n"
        '[[repo]]\npath = "/tmp/two"\n'
    )


def repo_names(text: str) -> list[str]:
    return [repo.name for repo in parse_settings(text).repos]


def test_move_repo_text_reorders_and_clamps() -> None:
    text = STARTER_SETTINGS_TEXT

    for name in ("a", "b", "c"):
        text = add_repo_text(text, "", f"/tmp/{name}")

    assert repo_names(move_repo_text(text, "/tmp/c", -1)) == ["a", "c", "b"]
    assert repo_names(move_repo_text(text, "/tmp/a", 1)) == ["b", "a", "c"]
    assert repo_names(move_repo_text(text, "/tmp/c", -99)) == ["c", "a", "b"]
    assert repo_names(move_repo_text(text, "/tmp/a", 99)) == ["b", "c", "a"]

    # Already at the edge: nothing to rewrite.
    assert move_repo_text(text, "/tmp/a", -1) == text
    assert move_repo_text(text, "/tmp/c", 5) == text

    with pytest.raises(SettingsError):
        move_repo_text(text, "/tmp/missing", 1)


def test_move_repo_text_carries_attached_comments() -> None:
    # No final newline: the last block must not glue to the next line when it moves up.
    text = (
        "editor = 'vim'\n\n"
        "# Registered repositories.\n\n"
        "# Work\n"
        "# (the main one)\n"
        '[[repo]]\nname = "One"\npath = "/tmp/one"\n\n'
        "# Loose note\n\n"
        "# Fun\n"
        '[[repo]]\npath = "/tmp/two"'
    )

    moved = move_repo_text(text, "/tmp/two", -1)

    # Comments right above a [[repo]] line go with it, the ones set apart by a blank line stay.
    assert moved == (
        "editor = 'vim'\n\n"
        "# Registered repositories.\n\n"
        "# Fun\n"
        '[[repo]]\npath = "/tmp/two"\n\n'
        "# Loose note\n\n"
        "# Work\n"
        "# (the main one)\n"
        '[[repo]]\nname = "One"\npath = "/tmp/one"\n'
    )

    assert parse_settings(moved).editor == "vim"
    assert repo_names(moved) == ["two", "One"]
    assert move_repo_text(moved, "/tmp/two", 1).rstrip("\n") == text


def test_move_repo_text_leaves_a_trailing_comment_of_the_block_above() -> None:
    # A comment between two blocks with no blank lines is taken as describing the one below.
    text = '[[repo]]\npath = "/tmp/a"\n# About b\n[[repo]]\npath = "/tmp/b"\n'
    moved = move_repo_text(text, "/tmp/b", -1)
    assert moved == '# About b\n[[repo]]\npath = "/tmp/b"\n[[repo]]\npath = "/tmp/a"\n'
    assert repo_names(moved) == ["b", "a"]


def test_restore_defaults_keeps_repos() -> None:
    text = add_repo_text("editor = 'vim'\n", "Mine", "/tmp/mine")
    restored = restore_defaults_text(text)
    settings = parse_settings(restored)
    assert settings.editor == Settings().editor
    assert [repo.name for repo in settings.repos] == ["Mine"]
    assert restored.startswith(STARTER_SETTINGS_TEXT)


def test_new_settings_file_starts_almost_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "gitesh")
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "gitesh" / "settings.toml")
    text = config.read_settings_text()
    assert text == STARTER_SETTINGS_TEXT
    assert top_level_keys(text) == set()
    assert parse_settings(text) == Settings()


def test_setting_below_a_repo_explains_where_it_goes() -> None:
    # Pasted at the end of the file, a setting becomes part of the last [[repo]].
    text = (
        add_repo_text(STARTER_SETTINGS_TEXT, "Mine", "/tmp/mine")
        + "wrap_sound = false\n"
    )

    with pytest.raises(SettingsError, match="above the \\[\\[repo\\]\\] blocks"):
        parse_settings(text)


def test_insert_goes_above_the_repo_heading_in_the_starter_text() -> None:
    text = add_repo_text(STARTER_SETTINGS_TEXT, "Mine", "/tmp/mine")
    inserted, line = insert_settings_text(text, "\nwrap_sound = false\n")
    lines = inserted.splitlines()
    assert lines[line - 1] == "wrap_sound = false"
    assert lines[line - 3] == "# Your settings go here, above the [[repo]] blocks."
    assert lines[line + 1].startswith("# Registered repositories")
    settings = parse_settings(inserted)
    assert not settings.wrap_sound
    assert [repo.name for repo in settings.repos] == ["Mine"]


def test_insert_goes_after_the_last_setting() -> None:
    text = add_repo_text("# Mine\nui_font_size = 14\n", "", "/tmp/mine")
    inserted, line = insert_settings_text(text, "# Sound\nwrap_sound = false")

    assert inserted.splitlines()[line - 2 : line + 1] == [
        "",
        "# Sound",
        "wrap_sound = false",
    ]

    assert inserted.startswith("# Mine\nui_font_size = 14\n\n# Sound\n")
    assert parse_settings(inserted).ui_font_size == 14


def test_insert_without_repos_or_anything_else() -> None:
    assert insert_settings_text("", "wrap_sound = false\n") == (
        "wrap_sound = false\n",
        1,
    )

    inserted, line = insert_settings_text("ui_font_size = 14\n", "wrap_sound = false")
    assert inserted == "ui_font_size = 14\n\nwrap_sound = false\n"
    assert line == 3


def test_top_level_keys_ignore_repos_and_broken_text() -> None:
    text = add_repo_text("wrap_sound = false\n", "", "/tmp/mine")
    assert top_level_keys(text) == {"wrap_sound"}
    assert top_level_keys('message_command = """unclosed') == set()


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

"""Settings system: a commented TOML file that the user edits as plain text.

The file is never rewritten from parsed data, so comments and formatting
survive. Programmatic edits (adding/removing [[repo]] blocks) are done as
line-based text edits, then validated by parsing the result.
"""

from __future__ import annotations

import difflib
import json
import os
import shlex
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gitesh.system import config_dir, write_text_atomic

CONFIG_DIR = config_dir()
SETTINGS_PATH = CONFIG_DIR / "settings.toml"
REPO_HEADER = "[[repo]]"
VIEW_MODES = ("full", "changes")

# Every setting with its comments and default value: the Reference tab of the
# settings window. New settings are documented here (see AGENTS.md).
DEFAULT_SETTINGS_TEXT = """\
# Gitesh settings reference
# -------------------------
# Every available setting with its default value. Copy the lines you want to
# change into Settings (or select them and press "Copy to settings").
# The file is TOML. Lines starting with # are comments.

# Command used to open files (the "Open" button).
# Available placeholders:
#   {file}     absolute path of the file
#   {relfile}  path of the file relative to its repository
#   {line}     line number (first visible change, or the top of the view)
#   {repo}     absolute path of the repository
# If no placeholder is used, the file path is appended at the end.
# Examples:
#   editor = "code"
#   editor = "code -g {file}:{line}"
#   editor = "subl {file}:{line}"
#   editor = "kitty -e nvim +{line} {file}"
editor = "code -g {file}:{line}"

# Command used to open a terminal in a repository (⋯ → Open terminal).
# Empty = pick an installed terminal automatically ($TERMINAL on Linux,
# Terminal on macOS, Windows Terminal / cmd on Windows).
# Runs inside the repository folder; {repo} is replaced with its path if used.
# Examples:
#   terminal = "kitty"
#   terminal = "alacritty --working-directory {repo}"
#   terminal = "wezterm start --cwd {repo}"
terminal = ""

# Push automatically after each commit
push_on_commit = false

# Ask for confirmation before pushing (the Push button and the ⋯ menu).
# Automatic pushes from push_on_commit never ask.
confirm_push = false

# Ask for confirmation before creating and pushing a tag (the Tag button).
# The dialog lets you name the tag; when off, the total commit count is used
confirm_tag = true

# Start the merge dialog (⋯ → Merge branch…) with "Squash into one commit" on:
# the branch's changes land on the main branch as a single new commit.
merge_squash = false

# Prefix added to the detected version to name a release's tag (⋯ → Make release…).
# With "v", version 23.0.0 becomes the tag v23.0.0. Versions that already start
# with a "v" are used as they are. An empty string means no prefix.
release_tag_prefix = "v"

# Show a desktop notification when a push or a tag finishes (succeeds or fails)
# while the window is unfocused. Uses notify-send (libnotify) on Linux,
# the notification center on macOS. Not available on Windows.
notify_on_push = true

# Message offered by Up in the commit box when a repo has no history yet.
# An empty string means nothing is offered and an empty commit box is refused.
default_commit_message = "Mods"

# Command that writes a commit message (the ✨ button next to the commit box,
# or Ctrl+Space in the box).
# It runs inside the repository and gets the changes on stdin: recent commit
# messages, the changed files and the diff. What it prints fills the box,
# joined into one line. Nothing is committed until you press Commit.
# An empty string hides the button.
# It's split into arguments like a shell command, so quote the prompt. Wrapping
# the setting in '''...''' and the prompt in "..." lets the prompt use apostrophes.
# Examples:
#   message_command = '''claude -p "Write a one-line git commit message for these changes, in the style of the recent messages. Don't add a body. Output only the message."'''
#   message_command = '''claude -p --model haiku "Write a one-line git commit message for these changes. Output only the message."'''
# claude -p runs your Claude Code hooks like any session, so a hook that shows
# notifications flashes one on every click. --settings turns them off for it:
#   message_command = '''claude -p --model haiku --settings '{"disableAllHooks": true}' "Write a one-line git commit message for these changes. Output only the message."'''
message_command = ""

# Extra instructions added after the changes sent to message_command, on stdin.
# Applies whatever prompt the command has. An empty string adds nothing.
message_instructions = "Don't add a Co-Authored-By line or any other trailer."

# Typing "/" first in the commit box filters the repo's changed files instead
# ("/card" lists the paths with "card" in them). "//" commits a message that
# starts with "/". When off, the box is only for messages.
file_filter = true

# Seconds between automatic checks for changes in the registered repos
poll_interval = 2.0

# Keep checking while the window is unfocused or minimized
poll_when_unfocused = false

# View used when opening a file:
#   "full"     the whole file, with additions and deletions colored
#   "changes"  only the changed parts
default_view = "full"

# Open Markdown files (README.md, ...) rendered, in the Preview mode, instead of default_view
markdown_preview = false

# Context lines shown around each change in the "changes" view
context_lines = 3

# Files bigger than this (in KB) are not rendered
max_file_kb = 2048

# Color code in the diff view by language (picked from the file name).
# Very large files are shown without colors so they still open quickly.
syntax_highlighting = true

# Days of commits shown in the "Recent activity" overview
# (the diff pane shows it when no file is selected)
activity_days = 7

# Font of the diff view. An empty family means automatic.
diff_font_family = ""
diff_font_size = 13

# Font of the rest of the interface. An empty family means automatic.
ui_font_family = ""
ui_font_size = 12

# Seconds the pointer must rest on a button before its tooltip shows
tooltip_delay = 1.0

# Play a soft sound when Prev/Next wraps around the changed files of a repo
# (from the last file back to the first, or the reverse).
# Uses pw-play, paplay or aplay on Linux (whichever is installed).
wrap_sound = true

# How many discards are remembered (per session) so they can be undone
discard_history = 20

# Registered repositories, one [[repo]] block each.
# "name" is optional: when missing, the last folder of the path is used.
# Keep these blocks at the end of the file.
#
# [[repo]]
# name = "Projekt"
# path = "/some/path"
"""

# A new settings file: only what the user changes goes in, the rest keeps its
# default. Settings must stay above the [[repo]] blocks: in TOML, a key below a
# [[repo]] line belongs to that repo.
STARTER_SETTINGS_TEXT = """\
# Gitesh settings
# ---------------
# Only the settings you change go here: anything missing keeps its default.
# Open the Reference tab for every setting with its comments and default value,
# and copy what you need here. Lines starting with # are comments (TOML).

# Your settings go here, above the [[repo]] blocks.


# Registered repositories, one [[repo]] block each. Keep them at the end.
"""


class SettingsError(Exception):
    """Raised when the settings text is invalid."""


@dataclass
class RepoEntry:
    """A registered repository."""

    name: str
    path: str


@dataclass
class Settings:
    """Parsed settings. The defaults here must match DEFAULT_SETTINGS_TEXT."""

    editor: str = "code -g {file}:{line}"
    terminal: str = ""
    push_on_commit: bool = False
    confirm_push: bool = False
    confirm_tag: bool = True
    merge_squash: bool = False
    release_tag_prefix: str = "v"
    notify_on_push: bool = True
    default_commit_message: str = "Mods"
    message_command: str = ""
    message_instructions: str = "Don't add a Co-Authored-By line or any other trailer."
    file_filter: bool = True
    poll_interval: float = 2.0
    poll_when_unfocused: bool = False
    default_view: str = "full"
    markdown_preview: bool = False
    context_lines: int = 3
    max_file_kb: int = 2048
    syntax_highlighting: bool = True
    activity_days: int = 7
    diff_font_family: str = ""
    diff_font_size: int = 13
    ui_font_family: str = ""
    ui_font_size: int = 12
    tooltip_delay: float = 1.0
    wrap_sound: bool = True
    discard_history: int = 20
    repos: list[RepoEntry] = field(default_factory=list)


# Expected types of each top-level setting, used for validation.
SETTING_TYPES: dict[str, tuple[type, ...]] = {
    "editor": (str,),
    "terminal": (str,),
    "push_on_commit": (bool,),
    "confirm_push": (bool,),
    "confirm_tag": (bool,),
    "merge_squash": (bool,),
    "release_tag_prefix": (str,),
    "notify_on_push": (bool,),
    "default_commit_message": (str,),
    "message_command": (str,),
    "message_instructions": (str,),
    "file_filter": (bool,),
    "poll_interval": (int, float),
    "poll_when_unfocused": (bool,),
    "default_view": (str,),
    "markdown_preview": (bool,),
    "context_lines": (int,),
    "max_file_kb": (int,),
    "syntax_highlighting": (bool,),
    "activity_days": (int,),
    "diff_font_family": (str,),
    "diff_font_size": (int,),
    "ui_font_family": (str,),
    "ui_font_size": (int,),
    "tooltip_delay": (int, float),
    "wrap_sound": (bool,),
    "discard_history": (int,),
}

# Keys allowed inside a [[repo]] block.
REPO_KEYS = ("name", "path")

# Minimum allowed values for numeric settings.
SETTING_MINIMUMS: dict[str, float] = {
    "poll_interval": 0.5,
    "context_lines": 0,
    "max_file_kb": 1,
    "activity_days": 1,
    "diff_font_size": 6,
    "ui_font_size": 6,
    "tooltip_delay": 0,
    "discard_history": 1,
}


def type_names(types: tuple[type, ...]) -> str:
    """Human description of the expected types, for error messages."""

    names = {
        bool: "true or false",
        int: "a whole number",
        float: "a number",
        str: "a quoted string",
    }

    if float in types:
        return "a number"

    return " or ".join(names[item] for item in types)


def normalize_path(path: str) -> str:
    """Expand ~ and make the path absolute, without resolving symlinks."""
    return os.path.normpath(Path(path.strip()).expanduser().absolute())


def default_repo_name(path: str) -> str:
    """Name used when a repo has no explicit name: the last folder of the path."""
    return Path(path).name or path


def guess_projects_folder(repo_paths: list[str]) -> str | None:
    """Guess where the user keeps their projects, to start the Add repo folder picker there.

    That's the existing folder holding the most registered repos (e.g. ~/projects
    for ~/projects/app and ~/projects/lib). On a tie, the folder of the most
    recently added repo (later in the list) wins. None when there's no repo.
    """
    parents = [str(Path(path).parent) for path in repo_paths]
    counts = Counter(parents)
    best: str | None = None

    for parent in reversed(parents):
        if best is not None and counts[parent] <= counts[best]:
            continue

        if Path(parent).is_dir():
            best = parent

    return best


def toml_string(value: str) -> str:
    """Quote a value as a TOML basic string (JSON escapes are valid TOML)."""
    return json.dumps(value, ensure_ascii=False)


def check_known_keys(keys: list[str], known: list[str], where: str) -> None:
    """Reject keys that aren't settings: typos, or stale settings that an update
    renamed or removed. Suggests the closest known key, or the reference."""
    for key in keys:
        if key in known:
            continue

        close = difflib.get_close_matches(key, known, n=1)

        if close:
            hint = f'. Did you mean "{close[0]}"?'
        else:
            hint = (
                ". It may have been renamed or removed in an update: "
                "see Reference for every available setting."
            )

        raise SettingsError(f'Unknown setting "{key}"{where}{hint}')


def check_value(key: str, value: Any) -> None:
    """Validate the type and range of a single top-level setting."""
    types = SETTING_TYPES[key]
    is_bool = isinstance(value, bool)

    if (is_bool and bool not in types) or not isinstance(value, types):
        raise SettingsError(f'"{key}" must be {type_names(types)}')

    minimum = SETTING_MINIMUMS.get(key)

    if minimum is not None and isinstance(value, (int, float)) and value < minimum:
        raise SettingsError(f'"{key}" must be at least {minimum:g}')


def parse_settings(text: str) -> Settings:
    """Parse and validate the settings text. Raises SettingsError."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"TOML syntax error: {exc}") from exc

    check_known_keys(list(data), [*SETTING_TYPES, "repo"], "")
    settings = Settings()

    for key in SETTING_TYPES:
        if key in data:
            check_value(key, data[key])
            setattr(settings, key, data[key])

    settings.poll_interval = float(settings.poll_interval)
    settings.tooltip_delay = float(settings.tooltip_delay)

    if settings.default_view not in VIEW_MODES:
        raise SettingsError('"default_view" must be "full" or "changes"')

    if not settings.editor.strip():
        raise SettingsError('"editor" can\'t be empty')

    # Caught here rather than at the first click: an unclosed quote can't be split into arguments.
    try:
        shlex.split(settings.message_command)
    except ValueError as exc:
        raise SettingsError(
            f'"message_command" can\'t be split into arguments: {exc}. '
            "An apostrophe inside '...' ends the quote: put the prompt in \"...\" instead."
        ) from exc

    settings.repos = parse_repos(data.get("repo", []))
    return settings


def parse_repos(raw: Any) -> list[RepoEntry]:
    """Validate the [[repo]] array of tables."""
    if not isinstance(raw, list):
        raise SettingsError("Repositories must be written as [[repo]] blocks")

    repos: list[RepoEntry] = []
    seen: set[str] = set()

    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise SettingsError(f"Repo #{index} is not a table")

        for key in item:
            if key in SETTING_TYPES:
                raise SettingsError(
                    f'"{key}" is inside repo #{index}: settings must go above '
                    "the [[repo]] blocks (in TOML, a line below [[repo]] belongs to that repo)."
                )

        check_known_keys(list(item), list(REPO_KEYS), f" in repo #{index}")

        path = item.get("path")
        name = item.get("name", "")

        if not isinstance(path, str) or not path.strip():
            raise SettingsError(f'Repo #{index} needs a "path" string')

        if not isinstance(name, str):
            raise SettingsError(f'The "name" of repo #{index} must be a string')

        full = normalize_path(path)

        if full in seen:
            raise SettingsError(f"Repo path listed twice: {path}")

        seen.add(full)
        repos.append(RepoEntry(name=name.strip() or default_repo_name(full), path=full))

    return repos


def ensure_settings_file() -> None:
    """Create the settings file (almost empty: see STARTER_SETTINGS_TEXT) when it doesn't exist."""
    if not SETTINGS_PATH.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(STARTER_SETTINGS_TEXT, encoding="utf-8")


def read_settings_text() -> str:
    """Return the raw settings text, creating the file if needed."""
    ensure_settings_file()
    return SETTINGS_PATH.read_text(encoding="utf-8")


def save_settings_text(text: str) -> Settings:
    """Validate and write the settings text atomically. Raises SettingsError."""
    settings = parse_settings(text)
    write_text_atomic(SETTINGS_PATH, text)
    return settings


def load_settings() -> tuple[Settings, str | None]:
    """Load the settings. On errors return the defaults plus the error message."""
    try:
        return parse_settings(read_settings_text()), None
    except SettingsError as exc:
        return Settings(), str(exc)
    except OSError as exc:
        return Settings(), f"Could not read {SETTINGS_PATH}: {exc}"


def find_repo_blocks(lines: list[str]) -> list[tuple[int, int]]:
    """Return [start, end) line ranges of every [[repo]] block.

    A block ends where the next table header starts. Trailing blank lines and
    comments are left out, since they usually belong to whatever comes next.
    """
    blocks: list[tuple[int, int]] = []
    start: int | None = None

    for index, line in enumerate(lines):
        stripped = line.strip()

        if not stripped.startswith("["):
            continue

        if start is not None:
            blocks.append((start, index))
            start = None

        if stripped.startswith(REPO_HEADER):
            start = index

    if start is not None:
        blocks.append((start, len(lines)))

    trimmed: list[tuple[int, int]] = []

    for begin, block_end in blocks:
        end = block_end

        while end > begin + 1 and (
            not lines[end - 1].strip() or lines[end - 1].strip().startswith("#")
        ):
            end -= 1

        trimmed.append((begin, end))

    return trimmed


def block_path(lines: list[str], begin: int, end: int) -> str | None:
    """Parse a single [[repo]] block and return its normalized path."""
    try:
        data = tomllib.loads("".join(lines[begin:end]))
    except tomllib.TOMLDecodeError:
        return None

    repos = data.get("repo")

    if not isinstance(repos, list) or not repos or not isinstance(repos[0], dict):
        return None

    path = repos[0].get("path")
    return normalize_path(path) if isinstance(path, str) else None


def add_repo_text(text: str, name: str, path: str) -> str:
    """Append a [[repo]] block to the end of the settings text."""
    block = f"{REPO_HEADER}\n"

    if name.strip():
        block += f"name = {toml_string(name.strip())}\n"

    block += f"path = {toml_string(path)}\n"
    return text.rstrip("\n") + "\n\n" + block


def with_leading_comments(
    lines: list[str], blocks: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Extend [[repo]] block ranges upwards over the comments attached to them.

    A comment is attached when it sits right above the [[repo]] line with no
    blank line in between: it describes that repo, so it moves with it. Comments
    separated by a blank line (like the heading above the repo list) are not.
    """
    extended: list[tuple[int, int]] = []
    floor = 0

    for begin, end in blocks:
        start = begin

        while start > floor and lines[start - 1].strip().startswith("#"):
            start -= 1

        extended.append((start, end))
        floor = end

    return extended


def remove_repo_text(text: str, path: str) -> str:
    """Remove the [[repo]] block whose path matches. Raises SettingsError.

    The comment lines written right above its [[repo]] line go with it
    (see with_leading_comments()).
    """
    lines = text.splitlines(keepends=True)
    target = normalize_path(path)
    blocks = find_repo_blocks(lines)
    ranges = zip(blocks, with_leading_comments(lines, blocks), strict=True)

    for (header, end), (begin, _end) in ranges:
        if block_path(lines, header, end) != target:
            continue

        del lines[begin:end]

        # Avoid leaving two blank lines where the block used to be.
        if (
            0 < begin < len(lines)
            and not lines[begin].strip()
            and not lines[begin - 1].strip()
        ):
            del lines[begin]

        return "".join(lines).rstrip("\n") + "\n"

    raise SettingsError(f"No [[repo]] block with path {path}")


def move_repo_text(text: str, path: str, offset: int) -> str:
    """Move the [[repo]] block whose path matches by offset places among the repos.

    Negative offsets move it up, and the result is clamped to the first / last
    place (so a huge offset means "to the top / bottom"). The blocks trade places,
    each taking along the comment lines written right above its [[repo]] line
    (see with_leading_comments()). Other lines between them stay where they are.
    Raises SettingsError when no block has that path.
    """
    lines = text.splitlines(keepends=True)
    blocks = with_leading_comments(lines, find_repo_blocks(lines))
    target = normalize_path(path)

    index = next(
        (
            number
            for number, (begin, end) in enumerate(blocks)
            if block_path(lines, begin, end) == target
        ),
        None,
    )

    if index is None:
        raise SettingsError(f"No [[repo]] block with path {path}")

    position = max(0, min(len(blocks) - 1, index + offset))

    if position == index:
        return text

    # A last block without a final newline would glue to the next line once moved.
    contents = ["".join(lines[begin:end]).rstrip("\n") + "\n" for begin, end in blocks]

    contents.insert(position, contents.pop(index))

    # Fill the slots from the bottom up, so the line numbers above stay valid.
    slots = zip(reversed(blocks), reversed(contents), strict=True)

    for (begin, end), content in slots:
        lines[begin:end] = [content]

    return "".join(lines)


def restore_defaults_text(current: str) -> str:
    """The starter settings text (every setting at its default), keeping the [[repo]] blocks."""
    lines = current.splitlines(keepends=True)

    blocks = [
        "".join(lines[begin:end]).rstrip("\n") + "\n"
        for begin, end in find_repo_blocks(lines)
    ]

    text = STARTER_SETTINGS_TEXT

    for block in blocks:
        text = text.rstrip("\n") + "\n\n" + block

    return text


def insert_settings_text(text: str, snippet: str) -> tuple[str, int]:
    """Add lines copied from the reference to the settings text, above the repos.

    A setting below a [[repo]] line would belong to that repo, so the lines go
    right after the last setting written before the first [[repo]] block. With
    no settings yet, they go above the comments heading the repos (or the end
    of the file), so the starter text's comments stay on top.
    Returns the new text and the line (1-based) where the lines start.
    """
    snippet = snippet.strip("\n") + "\n"
    lines = text.splitlines(keepends=True)
    blocks = find_repo_blocks(lines)
    first_repo = blocks[0][0] if blocks else len(lines)

    # The last line that isn't blank or a comment: the end of the last setting.
    content = [
        index
        for index in range(first_repo)
        if lines[index].strip() and not lines[index].strip().startswith("#")
    ]

    if content:
        index = content[-1] + 1
    else:
        index = first_repo

        # Blank lines between the heading comments and the first [[repo]].
        while index > 0 and not lines[index - 1].strip():
            index -= 1

        while index > 0 and lines[index - 1].strip().startswith("#"):
            index -= 1

    before = "".join(lines[:index]).rstrip("\n")
    after = "".join(lines[index:]).lstrip("\n")
    head = before + "\n\n" if before else ""
    tail = "\n" + after if after else ""
    return head + snippet + tail, head.count("\n") + 1


def top_level_keys(text: str) -> set[str]:
    """Settings set in a TOML text (repos left out). Empty when it doesn't parse,
    like a half-written edit or a partial selection of the reference."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return set()

    return {key for key in data if key != "repo"}

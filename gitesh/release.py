"""Make release: version detection, tag checks and release notes, without Tk.

The pure parts (reading version files, naming the tag, picking commit messages
worth a release note, describing a tag's state) are tested in tests/test_release.py.
prepare(), check_tag() and commit_notes() are blocking (git and gh) and run in
background threads.
"""

from __future__ import annotations

import configparser
import json
import re
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gitesh import git, github
from gitesh.github import ReleaseInfo

# Most commits read when filling the description from the commit messages.
NOTES_COMMIT_LIMIT = 300

# Something that looks like a version: 23, 1.2.3, v2.0.0-beta.1, 1.0+build.5.
VERSION_PATTERN = re.compile(r"^[vV]?\d+(\.\d+)*([-+][0-9A-Za-z.+-]+)?$")

# `__version__ = "1.2.3"` or `VERSION = "1.2.3"` (optionally annotated) in Python modules.
PYTHON_VERSION_PATTERN = re.compile(
    r"^(?:__version__|VERSION)\s*(?::\s*\w+\s*)?=\s*[\"']([^\"']+)[\"']", re.MULTILINE
)

# Python modules that usually hold the version, one or two folders down (pkg/ or src/pkg/).
PYTHON_VERSION_FILES = (
    "__init__.py",
    "info.py",
    "version.py",
    "_version.py",
    "__about__.py",
)

# Words that say nothing about what changed. A commit message made only of these
# (plus numbers and versions) is left out of the release notes.
FILLER_WORDS = frozenset(
    """
    a an the and or of to in on at for with from by it its this that these those is
    are was be some more few other another again also just quick small minor big
    mod mods modded modding fix fixes fixed fixing fixup hotfix bugfix bugfixes bug bugs
    change changes changed update updates updated updating upgrade upgrades
    tweak tweaks tweaked cleanup clean cleaned cleaning refactor refactored refactoring
    format formatted formatting lint linting style styles typo typos misc various
    stuff things thing wip work working progress improvement improvements improve
    improved edit edits edited save saved temp tmp test tests testing commit commits
    code file files readme docs doc documentation comment comments init initial first
    final done ok okay bump bumped version versions release released chore build ci
    deps dependencies dependency merge merged revert reverted try trying attempt
    stuffs adjust adjusted adjustments polish polished cleanups optimize optimized
    """.split()
)

# Commits that never belong in release notes, by the messages git and the forges
# write on their own: "Merge branch 'dev'", "Merge pull request #12 from...",
# 'Revert "Add dark mode"', "fixup! ...". The quote or "#" after the words is what
# tells them from a hand-written subject that only starts the same way, like
# "Merge branch support" or "Revert to the old layout", which are kept.
GENERATED_SUBJECT_PATTERN = re.compile(
    r"""
    merge\s+(branch|branches|tag|commit|remote-tracking\s+branch)\s+['"]
    | merge\s+(pull|merge)\s+request\s+[#!]
    | (revert|reapply)\s+['"]
    | revert:
    | (fixup|squash|amend)!
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True)
class VersionSource:
    """A version found in a project file (path relative to the repo root)."""

    file: str
    version: str


@dataclass(frozen=True)
class ReleaseSetup:
    """What the dialog starts from: the GitHub repo, the remote and the detected version."""

    slug: str
    remote: str
    source: VersionSource | None
    suggested_tag: str


@dataclass(frozen=True)
class TagCheck:
    """State of a tag for a release. tag_at_head is None when the tag isn't local."""

    tag: str
    valid: bool
    local: bool = False
    remote: bool = False
    tag_at_head: bool | None = None
    tag_short: str = ""
    release: ReleaseInfo | None = None


@dataclass(frozen=True)
class CommitNotes:
    """Release notes made from commit messages. since is the previous release's
    tag (None: all history) and since_name that release's name, if it has one."""

    text: str
    since: str | None
    used: int
    total: int
    since_name: str = ""

    def since_label(self) -> str:
        """The previous release for the status line: "v21.2 (tag 1122)" when its name isn't the tag."""
        if self.since is None:
            return ""

        if self.since_name and self.since_name != self.since:
            return f"{self.since_name} (tag {self.since})"

        return self.since


class ReleaseError(Exception):
    """A release can't be made for this repository (not on GitHub, no gh...)."""


# ----- Version detection -----


def looks_like_version(value: object) -> bool:
    return isinstance(value, str) and bool(VERSION_PATTERN.match(value.strip()))


def clean_version(value: object) -> str | None:
    """The value as a version string, or None when it doesn't look like one."""
    return (
        value.strip() if isinstance(value, str) and looks_like_version(value) else None
    )


def dig(data: Any, *keys: str) -> object:
    """data[k1][k2]... or None when any level is missing or not a table."""
    for key in keys:
        if not isinstance(data, dict):
            return None

        data = data.get(key)

    return data


def json_version(text: str) -> str | None:
    """ "version" of a JSON manifest (package.json, composer.json, deno.json, manifest.json...)."""
    data = json.loads(text)
    return clean_version(data.get("version")) if isinstance(data, dict) else None


def pyproject_version(text: str) -> str | None:
    """[project] version, else Poetry's [tool.poetry] version. Dynamic versions are skipped."""
    data = tomllib.loads(text)
    project = clean_version(dig(data, "project", "version"))
    return project or clean_version(dig(data, "tool", "poetry", "version"))


def cargo_version(text: str) -> str | None:
    """[package] version, else [workspace.package] version (`version.workspace = true` is a table, skipped)."""
    data = tomllib.loads(text)
    package = clean_version(dig(data, "package", "version"))
    return package or clean_version(dig(data, "workspace", "package", "version"))


def setup_cfg_version(text: str) -> str | None:
    """[metadata] version of setup.cfg ("attr:" / "file:" references are skipped)."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    return clean_version(parser.get("metadata", "version", fallback=None))


def regex_version(pattern: str) -> Callable[[str], str | None]:
    """A reader that takes the first group of a multi-line regex."""
    compiled = re.compile(pattern, re.MULTILINE)

    def read(text: str) -> str | None:
        match = compiled.search(text)
        return clean_version(match.group(1)) if match else None

    return read


def call_version(command: str, version_pattern: str) -> Callable[[str], str | None]:
    """A reader for build files whose version is an argument of a call at the
    start of a line: CMake's `project(x VERSION 1.2.3)`, Meson's
    `project('x', version: '1.2.3')`. The first call is used, and a version that
    isn't written out (a variable, a command's output) gives None.

    The arguments end at the first ")", so a version after a parenthesis (in a
    description, say) isn't seen: good enough for real project() calls, which
    keep it near the start.
    """
    call = re.compile(rf"^\s*{command}\s*\(([^)]*)\)", re.MULTILINE | re.IGNORECASE)
    version = re.compile(version_pattern)

    def read(text: str) -> str | None:
        match = call.search(text)
        found = version.search(match.group(1)) if match else None
        return clean_version(found.group(1)) if found else None

    return read


def pom_version(text: str) -> str | None:
    """The project's own <version> in a Maven pom.xml (not the parent's)."""
    root = ET.fromstring(text)
    namespace = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    return clean_version(root.findtext(f"{namespace}version"))


def plain_version(text: str) -> str | None:
    """A VERSION file: the version alone on the first line."""
    lines = text.strip().splitlines()
    return clean_version(lines[0]) if lines else None


# Files checked in order: the first one with a usable version wins.
VERSION_READERS: list[tuple[str, Callable[[str], str | None]]] = [
    ("package.json", json_version),
    ("pyproject.toml", pyproject_version),
    ("Cargo.toml", cargo_version),
    ("composer.json", json_version),
    ("deno.json", json_version),
    ("jsr.json", json_version),
    ("pubspec.yaml", regex_version(r"^version:\s*[\"']?([^\s\"'#]+)")),
    ("setup.cfg", setup_cfg_version),
    ("setup.py", regex_version(r"\bversion\s*=\s*[\"']([^\"']+)[\"']")),
    ("mix.exs", regex_version(r"\bversion:\s*\"([^\"]+)\"")),
    ("build.gradle.kts", regex_version(r"^version\s*=\s*\"([^\"]+)\"")),
    ("build.gradle", regex_version(r"^version\s*=?\s*[\"']([^\"']+)[\"']")),
    ("pom.xml", pom_version),
    # Command names are case-insensitive in CMake, its VERSION keyword isn't.
    ("CMakeLists.txt", call_version("project", r'\bVERSION\s+"?([^\s"]+)')),
    # \b skips meson_version: "_" is a word character.
    ("meson.build", call_version("project", r"\bversion\s*:\s*['\"]([^'\"]+)['\"]")),
    # AC_INIT([name], [version], ...): the second argument, brackets optional.
    (
        "configure.ac",
        regex_version(r"^\s*AC_INIT\(\s*\[?[^],]*\]?\s*,\s*\[?\s*([^]\s,)]+)"),
    ),
    ("manifest.json", json_version),
    ("VERSION", plain_version),
    ("version.txt", plain_version),
]


def read_text(path: Path) -> str | None:
    try:
        # utf-8-sig: some editors on Windows start JSON files with a byte order mark.
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def python_module_version(repo: Path) -> VersionSource | None:
    """__version__ / VERSION in a package's __init__.py, info.py, version.py... (pkg/ or src/pkg/)."""
    folders = [repo, repo / "src"]

    for folder in folders:
        try:
            packages = sorted(item for item in folder.iterdir() if item.is_dir())
        except OSError:
            continue

        for package in packages:
            if package.name.startswith((".", "_")) or package.name in ("tests", "test"):
                continue

            for name in PYTHON_VERSION_FILES:
                text = read_text(package / name)
                match = PYTHON_VERSION_PATTERN.search(text) if text else None
                version = clean_version(match.group(1)) if match else None

                if version:
                    return VersionSource(
                        str((package / name).relative_to(repo)), version
                    )

    return None


def detect_version(repo: str) -> VersionSource | None:
    """The project's version from its manifest files, or None when none has one.

    Broken files are skipped: a version can still come from the next one.
    """
    root = Path(repo)

    for name, reader in VERSION_READERS:
        text = read_text(root / name)

        if text is None:
            continue

        try:
            version = reader(text)
        except (ValueError, tomllib.TOMLDecodeError, configparser.Error, ET.ParseError):
            continue

        if version:
            return VersionSource(name, version)

    return python_module_version(root)


def tag_for_version(version: str, prefix: str) -> str:
    """The tag for a version: the prefix (release_tag_prefix) added, unless the
    version already starts with a "v" (v23.0.0 stays v23.0.0)."""
    if version[:1] in ("v", "V") and version[1:2].isdigit():
        return version

    return prefix + version


# ----- Release notes from commit messages -----


def message_words(subject: str) -> list[str]:
    """Lowercase words of a commit subject (letters of any language, digits and inner . _ - ').

    Punctuation at the end of a word is dropped, so "mode." and "mode" are the same word.
    """
    words = re.findall(r"[^\W_][\w.'-]*", subject.lower())
    return [word.rstrip("._'-") for word in words]


def telling_words(subject: str, fillers: frozenset[str] = FILLER_WORDS) -> list[str]:
    """The words of a subject that carry meaning: not filler, not a number or
    version, more than one letter."""
    return [
        word
        for word in message_words(subject)
        if word not in fillers
        and not looks_like_version(word)
        and sum(char.isalpha() for char in word) > 1
    ]


def is_meaningful(subject: str, fillers: frozenset[str] = FILLER_WORDS) -> bool:
    """Whether a commit subject says something worth a release note.

    Left out: the messages git writes for merges, reverts and fixups, and
    messages with fewer than two telling words: "Mods", "Fix typo", "Theme mod",
    "Bump version to 1.2.3". "Reload animation", "Fix crash on empty repos" or
    "Merge branch support" are kept.
    """

    if GENERATED_SUBJECT_PATTERN.match(subject.strip()):
        return False

    return len(telling_words(subject, fillers)) >= 2


def note_line(subject: str) -> str:
    """A subject as a Markdown list item: capitalized, without a trailing period,
    and without a counter after a filler word ("Panel css mod 2" -> "Panel css mod")."""
    text = subject.strip().rstrip(".")

    # A bare number only: "#45" is an issue reference, which GitHub links.
    counter = re.search(r"\s+\d+$", text)

    if counter is not None:
        before = message_words(text[: counter.start()])

        if before and before[-1] in FILLER_WORDS:
            text = text[: counter.start()]

    return f"- {text[:1].upper()}{text[1:]}"


def notes_from_subjects(
    subjects: list[str], extra_fillers: list[str] | None = None
) -> tuple[str, int]:
    """Markdown list of the meaningful subjects (in the given order) and how many were used.

    Repeats are dropped: subjects with the same telling words ("Preset mods",
    "Preset mods 2", "Update preset mods") give one line, the first one.
    extra_fillers are whole messages to skip too (the default_commit_message setting).
    """
    skipped = {
        message.strip().lower() for message in extra_fillers or [] if message.strip()
    }

    seen: set[tuple[str, ...]] = set()
    lines: list[str] = []

    for subject in subjects:
        if subject.strip().lower() in skipped or not is_meaningful(subject):
            continue

        key = tuple(sorted(set(telling_words(subject))))

        if key in seen:
            continue

        seen.add(key)
        lines.append(note_line(subject))

    return "\n".join(lines), len(lines)


# ----- Tag state -----


def describe_check(check: TagCheck) -> tuple[str, str]:
    """Status line under the dialog's tag input: (text, kind), kind being "ok", "warning" or "danger"."""
    if not check.valid:
        return f"{check.tag} is not a valid tag name", "danger"

    if check.release is not None:
        state = " (draft)" if check.release.draft else ""
        return f"{check.tag} already has a release{state}: it will be edited", "warning"

    if check.local and check.tag_at_head is False:
        older = f"an older commit ({check.tag_short})"
        where = older if check.tag_short else "another commit"
        pushed = "" if check.remote else ", it will be pushed"
        return f"Tag exists on {where}{pushed}", "warning"

    if check.local and not check.remote:
        return "Tag exists here but not on GitHub: it will be pushed", "ok"

    if check.remote:
        return "Tag exists on GitHub: the release will use it", "ok"

    return "New tag: it will be created on the current commit and pushed", "ok"


# ----- Blocking work (background threads) -----


def prepare(repo: str, prefix: str) -> ReleaseSetup:
    """Find the GitHub repo and the version. Raises ReleaseError when a release can't be made."""
    if not github.gh_available():
        raise ReleaseError(github.INSTALL_HINT)

    remote = git.preferred_remote(repo)
    url = git.run_git(repo, ["remote", "get-url", remote]).strip()
    page = git.web_url(url)
    slug = github.github_slug(page) if page else None

    if slug is None:
        raise ReleaseError(f"The remote {remote} isn't a GitHub repository:\n{url}")

    source = detect_version(repo)
    suggested = tag_for_version(source.version, prefix) if source else ""
    return ReleaseSetup(slug, remote, source, suggested)


def check_tag(repo: str, setup: ReleaseSetup, tag: str) -> TagCheck:
    """Where a tag exists (here, on GitHub), where it points and whether it has a release."""
    if not git.valid_tag_name(repo, tag):
        return TagCheck(tag, valid=False)

    local = git.local_tag_exists(repo, tag)
    at_head: bool | None = None
    short = ""

    if local:
        commit = git.tag_commit(repo, tag)
        at_head = commit == git.run_git(repo, ["rev-parse", "HEAD"]).strip()
        short = commit[:7]

    remote = git.remote_tag_exists(repo, tag, setup.remote)

    # Asked even without a remote tag: a draft release can exist before its tag does.
    release = github.view_release(repo, setup.slug, tag)

    return TagCheck(tag, True, local, remote, at_head, short, release)


def tag_pattern(tag: str) -> str | None:
    """Glob for tags shaped like this one: its letters before the first digit
    ("v23.0.0" -> "v*", "release-2" -> "release-*"). None when it starts with a digit."""
    match = re.match(r"\D+", tag)
    return f"{match.group(0)}*" if match else None


def glob_escape(tag: str) -> str:
    """A tag name as a literal git glob (for describe --match)."""
    return re.sub(r"([*?\[\\])", r"\\\1", tag)


def previous_release_tag(
    repo: str, base: str, tag: str, release_tags: list[str]
) -> str | None:
    """The tag the previous release was made from: the closest one before base.

    Starting from base's parent skips other tags on the same commit (a commit
    count tag made by the Tag button right before releasing). The tags of the
    GitHub releases (release_tags) come first: release names and tag names can
    differ (a release "v21.2" on the tag "1122"). Without them (gh offline, a
    repo with no releases yet), tags shaped like the release's are preferred,
    so count tags in between don't cut the range short; any tag will do when
    none is.
    """
    parent = f"{base}^"
    exclude = tag or None
    released = [glob_escape(name) for name in release_tags if name != tag]

    if released:
        since = git.previous_tag(repo, parent, exclude, released)

        if since:
            return since

    pattern = tag_pattern(tag)

    if pattern:
        since = git.previous_tag(repo, parent, exclude, [pattern])

        if since:
            return since

    return git.previous_tag(repo, parent, exclude)


def commit_notes(
    repo: str, slug: str, tag: str, extra_fillers: list[str]
) -> CommitNotes:
    """Notes from the commits since the previous release's tag, up to the
    release's tag (or HEAD while the tag doesn't exist here yet).

    The releases are asked to GitHub; if that fails the notes are still made,
    from the local tags alone.
    """
    try:
        releases = github.release_list(repo, slug)
    except github.GhError:
        releases = []

    names = dict(releases)
    base = tag if tag and git.local_tag_exists(repo, tag) else "HEAD"
    since = previous_release_tag(repo, base, tag, [name for name, _ in releases])
    rev_range = f"{since}..{base}" if since else base
    subjects = git.commit_subjects(repo, rev_range, NOTES_COMMIT_LIMIT)
    text, used = notes_from_subjects(subjects, extra_fillers)
    since_name = names.get(since, "") if since else ""
    return CommitNotes(text, since, used, len(subjects), since_name)

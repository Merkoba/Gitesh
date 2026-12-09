"""GitHub releases through the gh command line tool (GitHub CLI).

gh does the authentication (its own login, a token or the keyring), so Gitesh
never handles GitHub credentials. Every call here is blocking and meant to run
in a background thread, like git.py. Nothing in this module touches Tk.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass

from gitesh.system import NO_WINDOW_FLAGS

# Seconds before a GitHub request is abandoned.
GH_TIMEOUT = 120

# Shown when the gh binary can't be found.
INSTALL_HINT = (
    "Releases are made with the GitHub CLI (gh), which isn't installed.\n"
    "Install it from https://cli.github.com and sign in with `gh auth login`."
)


class GhError(Exception):
    """A gh command failed. Holds the arguments and gh's output."""

    def __init__(self, args: list[str], output: str, code: int) -> None:
        super().__init__(output.strip() or f"gh exited with code {code}")
        self.gh_args = args
        self.output = output.strip()
        self.code = code

    def command(self) -> str:
        """The failed command, for error messages."""
        return "gh " + " ".join(self.gh_args)


@dataclass(frozen=True)
class ReleaseRequest:
    """What the release dialog asks for. An empty name means the tag is the title."""

    tag: str
    name: str = ""
    notes: str = ""
    generate_notes: bool = False
    draft: bool = False
    prerelease: bool = False

    def title(self) -> str:
        return self.name.strip() or self.tag


@dataclass(frozen=True)
class ReleaseInfo:
    """An existing release on GitHub."""

    url: str
    name: str
    body: str
    draft: bool
    prerelease: bool


def gh_available() -> bool:
    return shutil.which("gh") is not None


def github_slug(web_url: str) -> str | None:
    """HOST/OWNER/REPO for gh's --repo flag, from a repo's web page. None if it isn't on GitHub.

    GitHub Enterprise hosts count too when their name contains "github"
    (github.mycompany.com), since gh can be logged in to those. A host without
    a dot is an SSH alias from ~/.ssh/config (git@github-work:owner/repo, for
    a second account), which stands for github.com.
    """
    scheme, _, rest = web_url.partition("://")

    if scheme not in ("http", "https"):
        return None

    parts = rest.strip("/").split("/")

    if len(parts) != 3 or "github" not in parts[0].lower() or not all(parts):
        return None

    host = parts[0] if "." in parts[0] else "github.com"
    return "/".join([host, *parts[1:]])


def gh_env() -> dict[str, str]:
    """Environment for gh: never prompt, no colors, spinners or update notices."""
    env = dict(os.environ)
    env["GH_PROMPT_DISABLED"] = "1"
    env["GH_NO_UPDATE_NOTIFIER"] = "1"
    env["GH_SPINNER_DISABLED"] = "1"
    env["NO_COLOR"] = "1"
    env["CLICOLOR"] = "0"
    return env


def run_gh(repo: str, args: list[str], stdin_text: str | None = None) -> str:
    """Run gh inside repo and return stdout as text. Raises GhError on failure."""
    program = shutil.which("gh")

    if program is None:
        raise GhError(args, INSTALL_HINT, -1)

    try:
        proc = subprocess.run(
            [program, *args],
            cwd=repo,
            input=(stdin_text or "").encode(),
            capture_output=True,
            env=gh_env(),
            timeout=GH_TIMEOUT,
            check=False,
            creationflags=NO_WINDOW_FLAGS,
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise GhError(args, f"Timed out after {GH_TIMEOUT} seconds", -1) from exc
    except OSError as exc:
        raise GhError(args, str(exc), -1) from exc

    stdout = proc.stdout.decode("utf-8", errors="replace")

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")
        raise GhError(args, f"{stderr}\n{stdout}", proc.returncode)

    return stdout


def parse_release_json(raw: str) -> ReleaseInfo:
    """Parse `gh release view --json url,name,body,isDraft,isPrerelease`."""
    data = json.loads(raw)

    return ReleaseInfo(
        url=str(data.get("url") or ""),
        name=str(data.get("name") or ""),
        body=str(data.get("body") or ""),
        draft=bool(data.get("isDraft")),
        prerelease=bool(data.get("isPrerelease")),
    )


def view_release(repo: str, slug: str, tag: str) -> ReleaseInfo | None:
    """The release of a tag, or None when the tag has no release."""
    fields = "url,name,body,isDraft,isPrerelease"

    try:
        raw = run_gh(repo, ["release", "view", tag, "--repo", slug, "--json", fields])
    except GhError as exc:
        if "release not found" in exc.output.lower():
            return None

        raise

    return parse_release_json(raw)


def parse_release_list(raw: str) -> list[tuple[str, str]]:
    """Parse `gh release list --json tagName,name`: (tag, name) pairs, newest first."""
    data = json.loads(raw or "[]")

    return [
        (str(item.get("tagName") or ""), str(item.get("name") or ""))
        for item in data
        if isinstance(item, dict) and item.get("tagName")
    ]


def release_list(repo: str, slug: str, limit: int = 100) -> list[tuple[str, str]]:
    """The published releases of a repo as (tag, name) pairs, newest first. Drafts are left out."""

    raw = run_gh(
        repo,
        [
            "release",
            "list",
            "--repo",
            slug,
            "--limit",
            str(limit),
            "--exclude-drafts",
            "--json",
            "tagName,name",
        ],
    )

    return parse_release_list(raw)


def create_args(slug: str, request: ReleaseRequest) -> list[str]:
    """Arguments of `gh release create`. The notes go through stdin (--notes-file -).

    --verify-tag makes gh fail instead of creating a missing tag on the default
    branch: the tag is created and pushed by Gitesh first, on the commit expected.
    """

    args = [
        "release",
        "create",
        request.tag,
        "--repo",
        slug,
        "--verify-tag",
        "--title",
        request.title(),
        "--notes-file",
        "-",
    ]

    if request.generate_notes:
        args.append("--generate-notes")

    if request.draft:
        args.append("--draft")

    if request.prerelease:
        args.append("--prerelease")

    return args


def edit_args(slug: str, request: ReleaseRequest) -> list[str]:
    """Arguments of `gh release edit`: title, notes (stdin) and both flags, set either way."""
    return [
        "release",
        "edit",
        request.tag,
        "--repo",
        slug,
        "--title",
        request.title(),
        "--notes-file",
        "-",
        f"--draft={str(request.draft).lower()}",
        f"--prerelease={str(request.prerelease).lower()}",
    ]


def join_notes(written: str, generated: str) -> str:
    """The notes typed in the dialog, followed by GitHub's generated ones."""
    parts = [part.strip() for part in (written, generated) if part.strip()]
    return "\n\n".join(parts)


def generated_notes(repo: str, slug: str, tag: str) -> str:
    """Notes GitHub generates for a tag (gh release edit has no --generate-notes)."""
    host, _, path = slug.partition("/")

    return run_gh(
        repo,
        [
            "api",
            "--hostname",
            host,
            "--method",
            "POST",
            f"repos/{path}/releases/generate-notes",
            "-f",
            f"tag_name={tag}",
            "--jq",
            ".body",
        ],
    ).strip()


def last_url(output: str) -> str:
    """gh prints the release's URL as its last line."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def create_release(repo: str, slug: str, request: ReleaseRequest) -> str:
    """Create a release for an existing remote tag. Returns its URL."""
    return last_url(run_gh(repo, create_args(slug, request), request.notes))


def edit_release(repo: str, slug: str, request: ReleaseRequest) -> str:
    """Replace the title, notes and flags of an existing release. Returns its URL."""
    notes = request.notes

    if request.generate_notes:
        notes = join_notes(notes, generated_notes(repo, slug, request.tag))

    return last_url(run_gh(repo, edit_args(slug, request), notes))

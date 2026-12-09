"""gh command building and output parsing (gitesh/github.py). gh itself is never run."""

from __future__ import annotations

import json

import pytest

from gitesh import github
from gitesh.github import ReleaseRequest


@pytest.mark.parametrize(
    ("page", "slug"),
    [
        ("https://github.com/merkoba/gitesh", "github.com/merkoba/gitesh"),
        ("https://github.mycompany.com/team/app", "github.mycompany.com/team/app"),
        ("https://gitlab.com/user/repo", None),
        ("https://github.com/user", None),
        ("https://github.com/group/sub/repo", None),
        ("file:///home/repo", None),
        # An SSH alias for a second account (git@github-work:team/app) is github.com.
        ("https://github-work/team/app", "github.com/team/app"),
    ],
)
def test_github_slug(page: str, slug: str | None) -> None:
    assert github.github_slug(page) == slug


def test_create_args() -> None:
    plain = github.create_args("github.com/o/r", ReleaseRequest("v1.0.0"))

    assert plain == [
        "release",
        "create",
        "v1.0.0",
        "--repo",
        "github.com/o/r",
        "--verify-tag",
        "--title",
        "v1.0.0",
        "--notes-file",
        "-",
    ]

    request = ReleaseRequest(
        "v2", name=" Big one ", generate_notes=True, draft=True, prerelease=True
    )

    args = github.create_args("github.com/o/r", request)
    assert args[args.index("--title") + 1] == "Big one"
    assert args[-3:] == ["--generate-notes", "--draft", "--prerelease"]


def test_edit_args_set_both_flags() -> None:
    args = github.edit_args("github.com/o/r", ReleaseRequest("v2", draft=True))
    assert args[:3] == ["release", "edit", "v2"]
    assert args[-2:] == ["--draft=true", "--prerelease=false"]


def test_parse_release_json() -> None:
    raw = json.dumps(
        {
            "url": "https://github.com/o/r/releases/tag/v1",
            "name": "One",
            "body": None,
            "isDraft": True,
            "isPrerelease": False,
        }
    )

    info = github.parse_release_json(raw)
    assert info.url == "https://github.com/o/r/releases/tag/v1"
    assert (info.name, info.body) == ("One", "")
    assert (info.draft, info.prerelease) == (True, False)


def test_parse_release_list() -> None:
    raw = json.dumps(
        [
            {"tagName": "1122", "name": "v21.2"},
            {"tagName": "v7.8", "name": ""},
            {"tagName": "", "name": "broken"},
        ]
    )

    assert github.parse_release_list(raw) == [("1122", "v21.2"), ("v7.8", "")]
    assert github.parse_release_list("") == []


def test_join_notes_and_last_url() -> None:
    assert github.join_notes(" Mine \n", "\nGenerated") == "Mine\n\nGenerated"
    assert github.join_notes("", "Generated") == "Generated"
    url = "https://x/releases/tag/v1"
    assert github.last_url(f"Warning\n{url}\n\n") == url
    assert github.last_url("") == ""


def test_missing_gh_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)

    with pytest.raises(github.GhError, match="isn't installed"):
        github.run_gh(".", ["--version"])

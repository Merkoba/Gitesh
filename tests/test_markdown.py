"""Markdown previews: rendering into tagged parts, links, images and loading from a repo."""

from __future__ import annotations

from pathlib import Path

from gitesh import git
from gitesh.markdown import (
    MarkdownLayout,
    find_readme,
    heading_slug,
    is_markdown_path,
    link_target,
    load_markdown_doc,
    own_repo_path,
    markdown_doc,
    render_markdown,
    repo_relative,
)
from tests.test_git import run
from tests.test_images import png


def tags_of(layout: MarkdownLayout, text: str) -> tuple[str, ...]:
    """Tags of the first part with exactly this text."""
    return next(tags for part, tags in layout.parts if part == text)


def test_is_markdown_path() -> None:
    assert is_markdown_path("README.md")
    assert is_markdown_path("docs/Guide.MARKDOWN")
    assert not is_markdown_path("main.py")
    assert not is_markdown_path("md")


def test_inline_styles() -> None:
    layout = render_markdown("Some *em* **b** ***both*** `code` ~~old~~\n")
    assert layout.text() == "Some em b both code old\n"
    assert tags_of(layout, "em") == ("italic",)
    assert tags_of(layout, "b") == ("bold",)
    assert tags_of(layout, "both") == ("bold_italic",)
    assert tags_of(layout, "code") == ("code", "code_bg")
    assert tags_of(layout, "old") == ("strike",)


def test_paragraphs_are_separated_by_a_gap() -> None:
    layout = render_markdown("one\ntwo\n\nthree\n")
    assert layout.text() == "one two\n\nthree\n"
    assert ("\n", ("gap",)) in layout.parts


def test_headings_have_anchors_like_github() -> None:
    layout = render_markdown("# Hello, World!\n\n## Hello, World!\n")
    assert tags_of(layout, "Hello, World!") == ("anchor_0", "h1")
    assert layout.anchors == {"hello-world": 0, "hello-world-1": 1}
    assert heading_slug(" Set up `nix` (dev) ") == "set-up-nix-dev"


def test_tight_list_has_hanging_markers() -> None:
    layout = render_markdown("Intro\n\n- one\n- two\n  1. nested\n- [x] done\n")
    assert layout.text() == "Intro\n\n•\tone\n•\ttwo\n1.\tnested\n•\t☑ done\n"
    assert tags_of(layout, "one") == ("hang_1",)
    assert tags_of(layout, "nested") == ("hang_2",)
    assert tags_of(layout, "1.") == ("hang_2", "bullet")
    assert tags_of(layout, "☑ ") == ("hang_1", "bullet")
    assert layout.depth == 2


def test_loose_list_and_later_paragraphs_of_an_item() -> None:
    layout = render_markdown("3. one\n\n   more\n\n4. two\n")
    assert layout.text() == "3.\tone\n\nmore\n\n4.\ttwo\n"
    assert tags_of(layout, "one") == ("hang_1",)
    assert tags_of(layout, "more") == ("margin_1",)


def test_wrapped_lines_of_an_item_follow_the_content_margin() -> None:
    layout = render_markdown("- one\\\n  two\n")
    assert tags_of(layout, "one") == ("hang_1",)
    assert tags_of(layout, "two") == ("margin_1",)


def test_quote() -> None:
    layout = render_markdown("> said\n")
    assert tags_of(layout, "said") == ("margin_1", "quote")


def test_code_block_is_highlighted() -> None:
    layout = render_markdown("```python\ndef f():\n    pass\n```\n")
    assert layout.text() == " def f():\n     pass\n"
    assert tags_of(layout, "def") == ("code_block", "syn_keyword")
    assert all("code_block" in tags for _, tags in layout.parts)


def test_code_block_with_unknown_language_is_plain() -> None:
    layout = render_markdown("```nolanguage\nx = 1\n```\n")
    assert layout.parts == [(" ", ("code_block",)), ("x = 1\n", ("code_block",))]


def test_table_is_aligned() -> None:
    layout = render_markdown("| a | bb |\n|:-:|--:|\n| ccc | d |\n")
    assert layout.text() == " a   │  bb\n─────┼────\nccc  │   d\n"
    assert tags_of(layout, " a   │  bb\n") == ("table_head",)


def test_links_and_images() -> None:
    layout = render_markdown("[site](https://x.org) ![logo](img/logo.png)\n")
    assert layout.links == ["https://x.org", "img/logo.png"]
    assert tags_of(layout, "site") == ("link", "link_0")
    assert tags_of(layout, "[logo]") == ("image", "img_0", "link", "link_1")
    assert layout.images == ["img/logo.png"]


def test_image_inside_a_link_follows_the_link() -> None:
    layout = render_markdown("[![CI](badge.svg)](https://ci)\n")
    assert layout.links == ["https://ci"]
    assert tags_of(layout, "[CI]") == ("image", "img_0", "link", "link_0")


def test_html_block_keeps_text_links_and_images() -> None:
    source = (
        '<p align="center"><img src="logo.png" alt="Logo" width="128"></p>\n'
        '<h1 align="center">Name &amp; <a href="https://x">more</a></h1>\n'
        "\n<!-- hidden -->\n"
    )

    layout = render_markdown(source)
    assert layout.text() == "[Logo]\nName & more\n"
    assert tags_of(layout, "[Logo]")[:3] == ("center", "image", "img_0")
    assert tags_of(layout, "Name & ") == ("center", "h1")
    assert tags_of(layout, "more") == ("center", "h1", "link", "link_1")
    assert layout.image_widths == {0: 128}


def test_inline_html() -> None:
    layout = render_markdown("a<br>b <b>bold</b> c\n")
    assert layout.text() == "a\nb bold c\n"
    assert tags_of(layout, "bold") == ("bold",)


def test_unclosed_html_tags_stay_in_their_block() -> None:
    layout = render_markdown("<div><b>open\n\nafter\n")
    assert tags_of(layout, "after") == ()


def test_hr() -> None:
    layout = render_markdown("a\n\n---\n\nb\n")
    assert ("\n", ("hr",)) in layout.parts


def test_source_and_preview_lines() -> None:
    layout = render_markdown("# T\n\npara\n\n- a\n- b\n")
    assert layout.blocks == [(1, 1), (3, 3), (5, 5), (6, 6)]
    assert layout.source_line(4) == 3
    assert layout.source_line(6) == 6
    assert MarkdownLayout().source_line(3) == 1


def test_repo_relative() -> None:
    assert repo_relative("img/a.png", "docs/README.md") == "docs/img/a.png"
    assert repo_relative("../a.png?raw=1", "docs/README.md") == "a.png"
    assert repo_relative("/a.md#top", "docs/README.md") == "a.md"
    assert repo_relative("./b.md", "README.md") == "b.md"
    assert repo_relative("../../etc/passwd", "docs/README.md") is None
    assert repo_relative("https://x.org/a.png", "README.md") is None
    assert repo_relative("//cdn/a.png", "README.md") is None
    assert repo_relative("#top", "README.md") is None


def test_link_target(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("x")
    repo = str(tmp_path)
    anchor = link_target("#Usage", repo, "README.md")
    assert anchor is not None
    assert (anchor.kind, anchor.value) == ("anchor", "usage")
    url = link_target("https://x.org", repo, "README.md")
    assert url is not None
    assert (url.kind, url.value) == ("open", "https://x.org")
    file = link_target("docs/guide.md#nix", repo, "README.md")
    assert file is not None
    assert file.value == str(tmp_path / "docs" / "guide.md")
    assert link_target("missing.md", repo, "README.md") is None
    assert link_target("", repo, "README.md") is None


def test_markdown_doc_notices() -> None:
    assert markdown_doc(None, 1000).notice == "This file doesn't exist in this version."
    assert markdown_doc("  \n", 1000).notice == "This file is empty."
    assert "too large" in (markdown_doc("x" * 2000, 1000).notice or "")
    assert markdown_doc("# Hi\n", 1000).markdown is not None


def test_load_markdown_doc_with_pictures(tmp_path: Path) -> None:
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "a.png").write_bytes(png(4, 2))

    (tmp_path / "README.md").write_text(
        "# Old\n\n![a](img/a.png) ![b](https://x/b.png)\n"
    )

    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-q", "-m", "First")
    (tmp_path / "README.md").write_text("# New\n\n![missing](img/none.png)\n")
    repo = str(tmp_path)

    working = load_markdown_doc(repo, "README.md", None, 100_000).markdown
    assert working is not None
    assert working.text().startswith("New\n")
    assert working.pictures == {}

    entry = git.file_history(repo, "README.md")[0]
    committed = load_markdown_doc(repo, "README.md", entry, 100_000).markdown
    assert committed is not None
    assert committed.text().startswith("Old\n")
    assert list(committed.pictures) == [0]
    assert committed.pictures[0].width == 4
    assert len(committed.pictures[0].frames) == 1


def test_load_markdown_doc_missing_file(tmp_path: Path) -> None:
    doc = load_markdown_doc(str(tmp_path), "README.md", None, 100_000)
    assert doc.notice == "This file doesn't exist in this version."


def test_find_readme(tmp_path: Path) -> None:
    assert find_readme(str(tmp_path)) is None
    (tmp_path / "readme.txt").write_text("x")
    (tmp_path / "README").mkdir()
    assert find_readme(str(tmp_path)) is None
    (tmp_path / "Readme.markdown").write_text("x")
    assert find_readme(str(tmp_path)) == "Readme.markdown"
    (tmp_path / "readme.md").write_text("x")
    assert find_readme(str(tmp_path)) == "readme.md"
    assert find_readme(str(tmp_path / "missing")) is None


def test_own_repo_path() -> None:
    page = "https://github.com/Me/Proj"
    raw = "https://raw.githubusercontent.com/me/proj"
    assert own_repo_path(f"{raw}/main/img/a.png", page) == "img/a.png"
    assert own_repo_path(f"{raw}/refs/heads/dev/img/a.png", page) == "img/a.png"
    assert own_repo_path(f"{raw}/main/my%20pic.png", page) == "my pic.png"
    blob = "https://github.com/me/proj/blob/main/a.png?raw=true"
    assert own_repo_path(blob, page) == "a.png"
    assert own_repo_path("https://github.com/me/proj/raw/v1/a.png", page) == "a.png"
    assert own_repo_path(f"{raw}/main/../../x.png", page) is None
    assert own_repo_path(f"{raw}/main", page) is None
    other = "https://raw.githubusercontent.com/other/proj/main/a.png"
    assert own_repo_path(other, page) is None
    assert own_repo_path("https://github.com/me/proj/tree/main/a.png", page) is None
    assert own_repo_path("https://example.com/me/proj/main/a.png", page) is None
    gitlab = "https://gitlab.com/me/proj"
    assert own_repo_path(f"{raw}/main/a.png", gitlab) is None


def test_load_markdown_doc_reads_own_github_images(tmp_path: Path) -> None:
    run(tmp_path, "init", "-q", "-b", "main")
    run(tmp_path, "remote", "add", "origin", "git@github.com:me/proj.git")
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "a.png").write_bytes(png(3, 3))

    (tmp_path / "README.md").write_text(
        "![a](https://raw.githubusercontent.com/me/proj/main/img/a.png)\n"
        "![b](https://raw.githubusercontent.com/other/proj/main/img/a.png)\n"
    )

    layout = load_markdown_doc(str(tmp_path), "README.md", None, 100_000).markdown
    assert layout is not None
    assert list(layout.pictures) == [0]

"""Markdown previews, Tk-free: turns Markdown text into tagged text runs.

markdown-it-py parses the text (CommonMark plus tables and strikethrough).
render_markdown() walks its tokens and produces a MarkdownLayout: (text,
tags) parts ready for one Text.insert() call, the link targets, the heading
anchors, the images and a map between preview lines and source lines. The
widget (widgets/markdown_view.py) configures the tags and handles clicks.

Raw HTML (common at the top of READMEs: a centered logo and title) is
reduced to its text, links, images, line breaks and bold / italic / heading
tags; comments are hidden.

Tags used in the parts:
- One font tag at most per run: h1..h6, bold, italic, bold_italic, code,
  code_block, table, table_head (no tag = the body font).
- Line tags, on every run of a block: margin_<depth> (indented content) or
  hang_<depth> (a list item's first line, its marker hanging in the margin,
  followed by a tab that lands on the content margin), and quote.
- Others: code_bg, strike, link + link_<index> (target in layout.links),
  anchor_<index> (heading), bullet, center (centered HTML blocks), gap
  (blank line between blocks), hr (a line the widget draws a rule on), and
  image + img_<index> on an image's "[alt]" placeholder (source in
  layout.images), which the widget replaces with the picture when there is one.

load_markdown_doc() builds the DiffDoc of a preview in the load thread, with
the pictures of local images decoded. GitHub raw-file URLs of the repo itself
(own_repo_path()) count as local: the file is read from disk, never
downloaded. Other remote images keep their placeholder.
"""

from __future__ import annotations

import bisect
import html
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token

from gitesh import git
from gitesh.diff import DiffDoc, too_large_notice
from gitesh.git import HistoryEntry
from gitesh.images import ImageVersion, decode_image, is_image_path
from gitesh.syntax import MAX_HIGHLIGHT_CHARS, lex_lines, lexer_for_language

MARKDOWN_SUFFIXES = (".md", ".markdown", ".mdown", ".mkd", ".mkdn", ".mdx")

# Text and tags of one run, as Text.insert() takes them.
Part = tuple[str, tuple[str, ...]]

# List markers by nesting depth (repeating past the last one).
BULLETS = ("•", "◦", "▪")

# "- [ ] task" and "- [x] done" items of GitHub task lists.
TASK_RE = re.compile(r"^\[([ xX])\]\s+")

# Raw HTML split into comments, tags and text; a tag's name; its attributes.
HTML_PIECE_RE = re.compile(r"<!--.*?-->|<[^>]*>|[^<]+", re.DOTALL)
HTML_TAG_RE = re.compile(r"^<\s*(/?)\s*([a-zA-Z][a-zA-Z0-9]*)")
HTML_ATTR_RE = re.compile(r"""([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")

# HTML tags that end a line when they close (or open, for <br>).
HTML_LINE_TAGS = frozenset(
    {"br", "p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr"}
)

# Local images decoded for a preview, at most, and their largest size.
MAX_PICTURES = 30
MAX_PICTURE_BYTES = 10 * 1024 * 1024

# Links with a scheme ("https:", "mailto:") open as they are, relative ones are files.
# Two letters at least, so a Windows drive ("C:") is a path.
URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]+:")

# Characters GitHub drops when turning a heading into an anchor.
SLUG_DROP_RE = re.compile(r"[^\w\- ]")

# Gap between table columns, and the line under the header row.
TABLE_GAP = "  │  "
TABLE_RULE_GAP = "──┼──"


def is_markdown_path(path: str) -> bool:
    """Whether a file is Markdown, by its extension."""
    return path.lower().endswith(MARKDOWN_SUFFIXES)


def find_readme(repo: str) -> str | None:
    """The README of a repo (a Markdown file named README at its root), or None.

    README.md wins over other spellings and extensions ("readme.markdown").
    """
    try:
        names = [entry.name for entry in Path(repo).iterdir() if entry.is_file()]
    except OSError:
        return None

    candidates = [
        name
        for name in names
        if is_markdown_path(name) and name.lower().split(".")[0] == "readme"
    ]

    # README.md first, then by name so the pick doesn't depend on the folder's order.
    candidates.sort(
        key=lambda name: (name != "README.md", name.lower() != "readme.md", name)
    )

    return candidates[0] if candidates else None


@dataclass
class MarkdownLayout:
    """A rendered preview. See the module docstring for the tags in parts.

    links[i] is the target of the runs tagged link_<i>. anchors maps a
    heading's slug ("#install") to the index i of its anchor_<i> tag.
    blocks are (preview line, source line) pairs, both 1-based, in order.
    depth is the deepest margin / hang level used. images[i] is the source
    of the placeholder tagged img_<i>, pictures[i] its decoded picture and
    image_widths[i] the width an HTML <img width="..."> asks for.
    """

    parts: list[Part] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    anchors: dict[str, int] = field(default_factory=dict)
    blocks: list[tuple[int, int]] = field(default_factory=list)
    depth: int = 0
    images: list[str] = field(default_factory=list)
    pictures: dict[int, ImageVersion] = field(default_factory=dict)
    image_widths: dict[int, int] = field(default_factory=dict)

    def text(self) -> str:
        """The plain text of the preview (for tests)."""
        return "".join(text for text, _ in self.parts)

    def source_line(self, preview_line: int) -> int:
        """Source line of the block shown at a preview line (1 when there is none)."""
        index = bisect.bisect_right(self.blocks, (preview_line, 10**9)) - 1
        return self.blocks[index][1] if index >= 0 else 1


@dataclass
class ListState:
    """An open list: tight lists have no blank lines between their items."""

    tight: bool
    ordered: bool


def heading_slug(text: str) -> str:
    """GitHub's anchor for a heading: lowercase, punctuation dropped, spaces as hyphens."""
    return SLUG_DROP_RE.sub("", text.strip().lower()).replace(" ", "-")


def plain_inline(token: Token) -> str:
    """The text of an inline token without its formatting (table cells, headings' slugs)."""
    pieces: list[str] = []

    for child in token.children or []:
        if child.type in ("text", "code_inline", "image"):
            pieces.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            pieces.append(" ")

    return "".join(pieces)


def html_attrs(tag: str) -> dict[str, str]:
    """The attributes of an HTML tag, names lowercased and entities decoded."""
    return {
        match.group(1).lower(): html.unescape(
            next((value for value in match.groups()[1:] if value is not None), "")
        )
        for match in HTML_ATTR_RE.finditer(tag)
    }


def cell_align(token: Token) -> str:
    """Alignment of a table cell from its style attribute: left, center or right."""
    style = str(token.attrs.get("style", ""))

    for align in ("center", "right"):
        if f"text-align:{align}" in style:
            return align

    return "left"


def pad_cell(text: str, width: int, align: str) -> str:
    """Pad a table cell to a column width."""
    if align == "right":
        return text.rjust(width)

    if align == "center":
        return text.center(width)

    return text.ljust(width)


def code_parts(code: str, language: str) -> list[Part]:
    """A code block's lines, with syntax tags when the language is known."""
    lines = code.removesuffix("\n").split("\n")
    lexer = lexer_for_language(language)
    spans = None

    if lexer is not None and len(code) <= MAX_HIGHLIGHT_CHARS:
        # Pygments is third-party code: a lexer failure only costs the colors.
        try:
            spans = lex_lines(lexer, lines)
        except Exception:
            spans = None

    parts: list[Part] = []

    for index, line in enumerate(lines):
        # A space of padding inside the block's background.
        parts.append((" ", ()))
        column = 0

        for start, end, kind in spans[index] if spans else []:
            if start > column:
                parts.append((line[column:start], ()))

            parts.append((line[start:end], (f"syn_{kind}",)))
            column = end

        parts.append((line[column:] + "\n", ()))

    return parts


@dataclass
class LinkTarget:
    """Where a clicked link goes: kind is "anchor" (value = a heading's slug) or "open" (a URL or file)."""

    kind: str
    value: str


def link_target(href: str, repo: str, file_path: str) -> LinkTarget | None:
    """Resolve a link of a Markdown file shown from a repo.

    "#section" jumps to a heading, URLs open in the browser, and relative
    paths are resolved from the file's folder (or the repo root for "/docs")
    and opened when they exist. None when there's nothing to open.
    """
    href = href.strip()

    if not href:
        return None

    if href.startswith("#"):
        return LinkTarget("anchor", href[1:].lower())

    if URL_RE.match(href):
        return LinkTarget("open", href)

    relative = repo_relative(href, file_path)

    if relative is None:
        return None

    target = Path(repo) / relative
    return LinkTarget("open", str(target)) if target.exists() else None


def repo_relative(href: str, file_path: str) -> str | None:
    """The repo path a relative link or image points to, from the file at file_path.

    "/docs/a.md" starts at the repo root. None for URLs, empty links and
    paths that leave the repo (links are untrusted text).
    """
    # Query and fragment don't name a file ("docs/setup.md#nix").
    href = href.strip().split("#")[0].split("?")[0]

    if not href or URL_RE.match(href) or href.startswith("//"):
        return None

    base = [] if href.startswith("/") else list(PurePosixPath(file_path).parent.parts)

    for part in href.strip("/").split("/"):
        if part in ("", "."):
            continue

        if part == "..":
            if not base:
                return None

            base.pop()
        else:
            base.append(part)

    return "/".join(base) or None


class Renderer:
    """Walks markdown-it's tokens once, filling a MarkdownLayout."""

    def __init__(self) -> None:
        self.layout = MarkdownLayout()
        self.line = 1
        self.lists: list[ListState] = []
        self.items = 0
        self.quotes = 0

        # Marker of a list item that opened, written by the item's first block.
        self.bullet: str | None = None

        # Set when a top-level list opens: a blank line goes before it even if it's tight.
        self.force_gap = False

        # Tags every run of the current block gets (margins, quote).
        self.line_tags: tuple[str, ...] = ()

        # Inline state of the current block.
        self.heading = ""
        self.strong = 0
        self.em = 0
        self.strike = 0
        self.link_tags: list[tuple[str, ...]] = []

        # Number of the next item of each open ordered list.
        self.numbers: list[int] = []

        self.slugs: dict[str, int] = {}

    # ----- Output -----

    def emit(self, text: str, tags: tuple[str, ...] = ()) -> None:
        """Add a run with the block's line tags.

        After a line break, the lines of a list item's block follow its content
        margin (hang_ becomes margin_): only the first line has the marker.
        """
        if not text:
            return

        self.layout.parts.append((text, self.line_tags + tags))
        breaks = text.count("\n")
        self.line += breaks

        if breaks:
            self.line_tags = tuple(
                tag.replace("hang_", "margin_") for tag in self.line_tags
            )

    def start_block(self, token: Token) -> None:
        """Separate a new block from the previous one and set its margins (writes a pending list marker)."""
        tight = bool(self.lists) and self.lists[-1].tight

        if self.layout.parts and (self.force_gap or not tight):
            self.line_tags = ()
            self.emit("\n", ("gap",))

        self.force_gap = False
        depth = self.items + self.quotes
        self.layout.depth = max(self.layout.depth, depth)
        tags: list[str] = []

        if self.bullet is not None:
            tags.append(f"hang_{depth}")
        elif depth:
            tags.append(f"margin_{depth}")

        if self.quotes:
            tags.append("quote")

        self.line_tags = tuple(tags)

        if token.map is not None:
            self.layout.blocks.append((self.line, token.map[0] + 1))

        if self.bullet is not None:
            self.emit(self.bullet, ("bullet",))
            self.emit("\t")
            self.bullet = None

    def end_block(self) -> None:
        self.emit("\n")

    # ----- Inline content -----

    def font_tag(self) -> tuple[str, ...]:
        """The font tag for text at the current inline state."""
        if self.heading:
            return (self.heading,)

        if self.strong and self.em:
            return ("bold_italic",)

        if self.strong:
            return ("bold",)

        if self.em:
            return ("italic",)

        return ()

    def style_tags(self) -> tuple[str, ...]:
        """Tags besides the font: strikethrough and the innermost link."""
        tags = ("strike",) if self.strike else ()
        return tags + (self.link_tags[-1] if self.link_tags else ())

    def add_link(self, target: str) -> tuple[str, ...]:
        """Register a link target and return the tags of its runs."""
        self.layout.links.append(target)
        return ("link", f"link_{len(self.layout.links) - 1}")

    def add_image(self, src: str, alt: str, width: str = "") -> None:
        """An image's "[alt]" placeholder (the widget shows the picture there when it has one).

        width: an HTML width attribute, used when it's in pixels ("128" or "128px").
        """
        label = alt or PurePosixPath(src).name or "image"
        index = len(self.layout.images)
        self.layout.images.append(src)
        tag = f"img_{index}"
        pixels = width.strip().removesuffix("px")

        if pixels.isdigit() and int(pixels) > 0:
            self.layout.image_widths[index] = int(pixels)

        # An image inside a link (a badge) follows the link, else it opens the image.
        link = self.link_tags[-1] if self.link_tags else self.add_link(src)

        self.emit(f"[{label}]", ("image", tag, *link))

    def html_tag(self, piece: str) -> bool:
        """Apply an HTML tag (images, links, emphasis, headings); True when it ends a line."""
        match = HTML_TAG_RE.match(piece)

        if match is None:
            return False

        closing = match.group(1) == "/"
        name = match.group(2).lower()
        step = -1 if closing else 1

        if name == "img" and not closing:
            attrs = html_attrs(piece)

            self.add_image(
                attrs.get("src", ""), attrs.get("alt", ""), attrs.get("width", "")
            )
        elif name == "a" and closing:
            if self.link_tags:
                self.link_tags.pop()
        elif name == "a":
            self.link_tags.append(self.add_link(html_attrs(piece).get("href", "")))
        elif name in ("b", "strong"):
            self.strong = max(self.strong + step, 0)
        elif name in ("i", "em"):
            self.em = max(self.em + step, 0)
        elif name in ("s", "del", "strike"):
            self.strike = max(self.strike + step, 0)
        elif name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.heading = "" if closing else name

        return name in HTML_LINE_TAGS and (closing or name == "br")

    def render_inline(self, token: Token, task: bool = False) -> None:
        """Write the runs of an inline token (a paragraph's or a heading's text).

        task: the first block of a list item, where "[ ] " / "[x] " become checkboxes.
        """

        for index, child in enumerate(token.children or []):
            kind = child.type
            content = child.content

            if kind == "text":
                if task and index == 0:
                    match = TASK_RE.match(content)

                    if match is not None:
                        box = "☐ " if match.group(1) == " " else "☑ "
                        self.emit(box, ("bullet",))
                        content = content[match.end() :]

                self.emit(content, self.font_tag() + self.style_tags())
            elif kind == "softbreak":
                self.emit(" ", self.font_tag())
            elif kind == "hardbreak":
                self.emit("\n")
            elif kind == "code_inline":
                font = (self.heading,) if self.heading else ("code",)
                self.emit(content, (*font, "code_bg", *self.style_tags()))
            elif kind == "strong_open":
                self.strong += 1
            elif kind == "strong_close":
                self.strong -= 1
            elif kind == "em_open":
                self.em += 1
            elif kind == "em_close":
                self.em -= 1
            elif kind == "s_open":
                self.strike += 1
            elif kind == "s_close":
                self.strike -= 1
            elif kind == "link_open":
                self.link_tags.append(self.add_link(str(child.attrs.get("href", ""))))
            elif kind == "link_close" and self.link_tags:
                self.link_tags.pop()
            elif kind == "image":
                self.add_image(str(child.attrs.get("src", "")), content)
            elif kind == "html_inline" and self.html_tag(content):
                self.emit("\n")

    # ----- Blocks -----

    def render(self, tokens: list[Token]) -> MarkdownLayout:
        index = 0

        while index < len(tokens):
            index = self.render_token(tokens, index)

        return self.layout

    def render_token(self, tokens: list[Token], index: int) -> int:
        """Render the token at index (and the tokens it consumes); returns the next index."""
        token = tokens[index]
        kind = token.type

        if kind == "paragraph_open":
            task = self.bullet is not None
            self.start_block(token)
            self.render_inline(tokens[index + 1], task=task)
            self.end_block()
            return index + 3

        if kind == "heading_open":
            self.render_heading(token, tokens[index + 1])
            return index + 3

        if kind in ("bullet_list_open", "ordered_list_open"):
            close = self.find_close(tokens, index)

            # Tight lists (no blank lines between items) mark their paragraphs hidden.
            tight = any(
                inner.type == "paragraph_open" and inner.hidden
                for inner in tokens[index:close]
                if inner.level == token.level + 2
            )

            if self.items == 0:
                self.force_gap = True

            ordered = kind == "ordered_list_open"
            self.lists.append(ListState(tight, ordered))
            self.numbers.append(int(token.attrs.get("start", 1)))
        elif kind in ("bullet_list_close", "ordered_list_close"):
            self.lists.pop()
            self.numbers.pop()
        elif kind == "list_item_open":
            self.items += 1
            current = self.lists[-1] if self.lists else ListState(True, False)

            if current.ordered:
                self.bullet = f"{self.numbers[-1]}."
                self.numbers[-1] += 1
            else:
                depth = sum(1 for state in self.lists if not state.ordered)
                self.bullet = BULLETS[(depth - 1) % len(BULLETS)]
        elif kind == "list_item_close":
            # An empty item still shows its marker.
            if self.bullet is not None:
                self.start_block(token)
                self.end_block()

            self.items -= 1
        elif kind == "blockquote_open":
            self.quotes += 1
        elif kind == "blockquote_close":
            self.quotes -= 1
        elif kind in ("fence", "code_block"):
            self.render_code(token)
        elif kind == "hr":
            self.start_block(token)
            self.emit("\n", ("hr",))
        elif kind == "html_block":
            self.render_html(token)
        elif kind == "table_open":
            close = self.find_close(tokens, index)
            self.render_table(token, tokens[index:close])
            return close + 1

        return index + 1

    def find_close(self, tokens: list[Token], index: int) -> int:
        """Index of the token closing the one at index (same level, nesting -1)."""
        level = tokens[index].level

        for close in range(index + 1, len(tokens)):
            if tokens[close].level == level and tokens[close].nesting == -1:
                return close

        return len(tokens) - 1

    def render_heading(self, token: Token, inline: Token) -> None:
        """A heading in its size, tagged as the target of "#slug" links."""
        self.start_block(token)
        slug = heading_slug(plain_inline(inline))
        count = self.slugs.get(slug, 0)
        self.slugs[slug] = count + 1

        # Repeated headings get -1, -2, ... like on GitHub.
        if count:
            slug = f"{slug}-{count}"

        anchor = len(self.layout.anchors)
        self.layout.anchors[slug] = anchor
        self.heading = token.tag
        tags = self.line_tags
        self.line_tags = (*tags, f"anchor_{anchor}")
        self.render_inline(inline)
        self.line_tags = tags
        self.heading = ""
        self.end_block()

    def render_code(self, token: Token) -> None:
        """A fenced or indented code block, highlighted when its language is known."""
        self.start_block(token)
        language = token.info.strip().split(" ")[0] if token.type == "fence" else ""

        for text, tags in code_parts(token.content, language):
            self.emit(text, ("code_block", *tags))

    def render_html(self, token: Token) -> None:
        """A raw HTML block as text, links and images (see html_tag()); comments are hidden."""
        pieces = [
            piece
            for piece in HTML_PIECE_RE.findall(token.content)
            if not piece.startswith("<!--")
        ]

        visible = any(
            (not piece.startswith("<") and piece.strip())
            or piece.lower().startswith("<img")
            for piece in pieces
        )

        if not visible:
            return

        self.start_block(token)

        # <p align="center"> and the like: the whole block is centered.
        if 'align="center"' in token.content.lower():
            self.line_tags += ("center",)

        saved = (self.heading, self.strong, self.em, self.strike, len(self.link_tags))
        line_start = True

        for piece in pieces:
            if piece.startswith("<"):
                if self.html_tag(piece) and not line_start:
                    self.emit("\n")
                    line_start = True
                elif piece.lower().startswith("<img"):
                    line_start = False

                continue

            text = re.sub(r"\s+", " ", html.unescape(piece))
            text = text.lstrip() if line_start else text

            if text:
                self.emit(text, self.font_tag() + self.style_tags())
                line_start = False

        if not line_start:
            self.end_block()

        # Unclosed tags don't leak into the next blocks.
        self.heading, self.strong, self.em, self.strike, links = saved
        del self.link_tags[links:]

    def render_table(self, token: Token, tokens: list[Token]) -> None:
        """A table as aligned monospace text, the header row in bold."""
        rows: list[list[str]] = []
        aligns: list[str] = []
        header_rows = 0
        in_head = False

        for inner in tokens:
            if inner.type == "thead_open":
                in_head = True
            elif inner.type == "thead_close":
                in_head = False
            elif inner.type == "tr_open":
                rows.append([])
                header_rows += 1 if in_head else 0
            elif inner.type in ("th_open", "td_open") and rows:
                if len(rows[-1]) >= len(aligns):
                    aligns.append(cell_align(inner))
            elif inner.type == "inline" and rows:
                rows[-1].append(plain_inline(inner).strip())

        if not rows:
            return

        columns = max(len(row) for row in rows)
        aligns += ["left"] * (columns - len(aligns))

        widths = [
            max((len(row[column]) for row in rows if column < len(row)), default=0)
            for column in range(columns)
        ]

        self.start_block(token)

        for number, row in enumerate(rows):
            cells = [
                pad_cell(row[column] if column < len(row) else "", width, align)
                for column, (width, align) in enumerate(
                    zip(widths, aligns, strict=True)
                )
            ]

            head = number < header_rows

            self.emit(
                TABLE_GAP.join(cells).rstrip() + "\n",
                ("table_head",) if head else ("table",),
            )

            if head and number == header_rows - 1:
                rule = TABLE_RULE_GAP.join("─" * width for width in widths)
                self.emit(rule + "\n", ("table", "bullet"))


def render_markdown(text: str) -> MarkdownLayout:
    """Render Markdown text into a MarkdownLayout."""
    parser = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    return Renderer().render(parser.parse(text))


def markdown_doc(text: str | None, max_bytes: int) -> DiffDoc:
    """The document of a preview: the rendered text, or a notice when there's none."""
    if text is None:
        return DiffDoc(notice="This file doesn't exist in this version.")

    if len(text) > max_bytes:
        return DiffDoc(notice=too_large_notice(len(text)))

    if not text.strip():
        return DiffDoc(notice="This file is empty.")

    return DiffDoc(markdown=render_markdown(text))


def load_markdown_doc(
    repo: str, path: str, entry: HistoryEntry | None, max_bytes: int
) -> DiffDoc:
    """Preview of a Markdown file: the working copy (entry None) or its version at a commit.

    Local images are read from the same version (the working tree or the commit).
    """
    if entry is not None:
        doc = markdown_doc(git.show_file(repo, entry.commit, entry.path), max_bytes)
        path = entry.path
    else:
        full_path = Path(repo) / path

        try:
            size = full_path.stat().st_size

            if size > max_bytes:
                return DiffDoc(notice=too_large_notice(size))

            text: str | None = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = None

        doc = markdown_doc(text, max_bytes)

    if doc.markdown is not None:
        commit = entry.commit if entry is not None else None
        load_pictures(doc.markdown, repo, path, commit)

    return doc


def own_repo_path(src: str, repo_page: str) -> str | None:
    """The repo path of a GitHub raw-file URL that points into this repo, or None.

    repo_page is the repo's web page (git.remote_web_url()). Handles
    raw.githubusercontent.com/<owner>/<repo>/<ref>/<path> and
    github.com/<owner>/<repo>/(raw|blob)/<ref>/<path>, with the ref as one
    segment or spelled out (refs/heads/<branch>). A branch name with a slash
    reads as part of the path, so that file isn't found.
    """
    page = urlsplit(repo_page)

    if page.netloc.lower() != "github.com":
        return None

    own = page.path.strip("/").lower().removesuffix(".git")
    url = urlsplit(src.strip())

    if url.scheme not in ("http", "https"):
        return None

    host = url.netloc.lower()
    parts = [unquote(part) for part in url.path.split("/") if part]

    if host == "raw.githubusercontent.com" and len(parts) >= 4:
        slug, rest = parts[:2], parts[2:]
    elif host in ("github.com", "www.github.com") and len(parts) >= 5:
        if parts[2] not in ("raw", "blob"):
            return None

        slug, rest = parts[:2], parts[3:]
    else:
        return None

    if "/".join(slug).lower() != own:
        return None

    # Skip the ref: "main", or "refs/heads/main" spelled out.
    if len(rest) > 3 and rest[0] == "refs" and rest[1] in ("heads", "tags"):
        rest = rest[3:]
    else:
        rest = rest[1:]

    # Through repo_relative() so ".." can't leave the repo.
    return repo_relative("/" + "/".join(rest), "") if rest else None


def repo_page_for(repo: str, images: list[str]) -> str | None:
    """The repo's web page when some image is a URL (for own_repo_path()), else None (no git call)."""
    if not any(URL_RE.match(src.strip()) for src in images):
        return None

    try:
        return git.remote_web_url(repo)
    except git.GitError:
        return None


def load_pictures(
    layout: MarkdownLayout, repo: str, path: str, commit: str | None
) -> None:
    """Decode the local images of a preview into layout.pictures (first frame only).

    commit None reads them from the working tree. GitHub URLs of the repo's
    own files are read the same way (same version as the Markdown file).
    Missing, too large and undecodable images keep their placeholder.
    """
    images = layout.images[:MAX_PICTURES]
    page = repo_page_for(repo, images)

    for index, src in enumerate(images):
        relative = repo_relative(src, path)

        if relative is None and page is not None:
            relative = own_repo_path(src, page)

        if relative is None or not is_image_path(relative):
            continue

        if commit is not None:
            data = git.show_file_bytes(repo, commit, relative)
        else:
            try:
                file = Path(repo) / relative

                data = (
                    file.read_bytes()
                    if file.stat().st_size <= MAX_PICTURE_BYTES
                    else None
                )
            except OSError:
                data = None

        if data is None or len(data) > MAX_PICTURE_BYTES:
            continue

        version = decode_image(data, "")

        if version.error is None and version.frames:
            version.frames = version.frames[:1]
            version.durations = version.durations[:1]
            layout.pictures[index] = version

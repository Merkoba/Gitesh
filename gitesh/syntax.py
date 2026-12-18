"""Syntax highlighting for the diff view, using Pygments lexers.

A diff mixes two versions of a file, so each version is lexed on its own:
the new one (context + added lines) and the old one (context + deleted
lines). Context and added lines take their colors from the new version,
deleted lines from the old one. Hunk separators ("changes" view) split the
text into pieces that are lexed separately, since the lines between them
are unknown.

Pygments token types are reduced to a few kinds (TOKEN_KINDS), each with a
color in theme.SYNTAX_COLORS. Runs in the background thread that builds the
document, never on the Tk thread.
"""

from __future__ import annotations

import functools
from collections.abc import Callable

from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
from pygments.token import Comment, Keyword, Literal, Name, Operator
from pygments.util import ClassNotFound

from gitesh.diff import DiffLine, Span

# Token kinds, also the suffix of the text tags in the diff pane ("syn_keyword", ...).
TOKEN_KINDS = ("keyword", "constant", "type", "function", "string", "number", "comment")

# Lexing is much slower than rendering. Above this many characters (both versions
# together) the file is shown without colors, so big files still open quickly.
MAX_HIGHLIGHT_CHARS = 600_000

# Tk slows down quadratically with the number of tag ranges on a single line: a
# minified file (or an SVG with all its paths on one line) can freeze the app for
# minutes. Lines longer than this are still lexed (later lines need the lexer's
# state) but stay uncolored.
MAX_HIGHLIGHT_LINE_CHARS = 1000

# Pygments token type -> kind. The most specific match wins (see token_kind).
KINDS_BY_TOKEN: dict[object, str] = {
    Keyword: "keyword",
    Keyword.Constant: "constant",
    Keyword.Type: "type",
    Operator.Word: "keyword",
    Name.Builtin: "function",
    Name.Builtin.Pseudo: "constant",
    Name.Function: "function",
    Name.Decorator: "function",
    Name.Class: "type",
    Name.Exception: "type",
    Name.Constant: "constant",
    Name.Entity: "constant",
    Name.Tag: "keyword",
    Name.Attribute: "type",
    Literal.String: "string",
    Literal.Number: "number",
    Comment: "comment",
    Comment.Preproc: "keyword",
    Comment.PreprocFile: "string",
}


@functools.cache
def token_kind(token_type: object) -> str | None:
    """Kind of a Pygments token type, looking at its parents (String.Double -> String)."""
    current: object = token_type

    while current is not None:
        kind = KINDS_BY_TOKEN.get(current)

        if kind is not None:
            return kind

        current = getattr(current, "parent", None)

    return None


def lexer_for(path: str) -> Lexer | None:
    """The Pygments lexer for a file name, or None for plain text and unknown files."""
    try:
        # stripnl=False keeps leading/trailing empty lines, so line numbers stay aligned.
        lexer: Lexer = get_lexer_for_filename(path, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None

    return None if "text" in lexer.aliases else lexer


def lexer_for_language(name: str) -> Lexer | None:
    """The Pygments lexer for a language name (a code block's "```python"), or None."""
    if not name:
        return None

    try:
        lexer: Lexer = get_lexer_by_name(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None

    return None if "text" in lexer.aliases else lexer


def lex_lines(lexer: Lexer, texts: list[str]) -> list[list[Span]]:
    """Lex consecutive lines as one text and return the spans of each line."""
    spans: list[list[Span]] = [[] for _ in texts]
    line = 0
    column = 0

    for token_type, value in lexer.get_tokens("\n".join(texts) + "\n"):
        kind = token_kind(token_type)

        # A token can cover several lines (docstrings, block comments).
        for index, part in enumerate(value.split("\n")):
            if index > 0:
                line += 1
                column = 0

            if line >= len(spans):
                break

            if kind is not None and part:
                line_spans = spans[line]

                # Merge with the previous span when it's adjacent and of the same kind.
                if (
                    line_spans
                    and line_spans[-1][1] == column
                    and line_spans[-1][2] == kind
                ):
                    line_spans[-1] = (line_spans[-1][0], column + len(part), kind)
                else:
                    line_spans.append((column, column + len(part), kind))

            column += len(part)

    return spans


def side_pieces(
    lines: list[DiffLine], include: Callable[[DiffLine], bool]
) -> list[list[int]]:
    """Indexes of the lines of one version, split into pieces at hunk separators."""
    pieces: list[list[int]] = [[]]

    for index, line in enumerate(lines):
        if line.kind == "hunk":
            pieces.append([])
        elif include(line):
            pieces[-1].append(index)

    return [piece for piece in pieces if piece]


def highlight_lines(lines: list[DiffLine], path: str) -> None:
    """Fill the spans of every line of a document, if the file's language is known."""
    lexer = lexer_for(path)

    if lexer is None:
        return

    new_pieces = side_pieces(lines, lambda line: line.kind in ("ctx", "add"))
    old_pieces = side_pieces(lines, lambda line: line.kind in ("ctx", "del"))

    # The old version is only needed for deleted lines: skip pieces without any.
    old_pieces = [
        piece
        for piece in old_pieces
        if any(lines[index].kind == "del" for index in piece)
    ]

    size = sum(
        len(lines[index].text) + 1
        for piece in new_pieces + old_pieces
        for index in piece
    )

    if size > MAX_HIGHLIGHT_CHARS:
        return

    for pieces, kinds in ((new_pieces, ("ctx", "add")), (old_pieces, ("del",))):
        for piece in pieces:
            # Pygments is third-party code: a lexer failure only costs the colors.
            try:
                piece_spans = lex_lines(lexer, [lines[index].text for index in piece])
            except Exception:
                continue

            for index, spans in zip(piece, piece_spans, strict=True):
                line = lines[index]

                if line.kind in kinds and len(line.text) <= MAX_HIGHLIGHT_LINE_CHARS:
                    line.spans = spans

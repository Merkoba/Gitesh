"""Text search used by the find bars: where a query matches, and which match comes next."""

from __future__ import annotations

import re


def find_matches(text: str, query: str) -> list[tuple[int, int]]:
    """Character spans (start, end) of every case-insensitive occurrence of query."""
    if not query:
        return []

    return [
        (match.start(), match.end())
        for match in re.finditer(re.escape(query), text, re.IGNORECASE)
    ]


def match_index(
    matches: list[tuple[int, int]], offset: int, backwards: bool = False
) -> int | None:
    """Index of the first match starting at or after offset (or the last one
    starting before it when going backwards), wrapping around the ends."""
    if not matches:
        return None

    if backwards:
        before = [i for i, (start, _end) in enumerate(matches) if start < offset]
        return before[-1] if before else len(matches) - 1

    return next((i for i, (start, _end) in enumerate(matches) if start >= offset), 0)


def count_text(query: str, index: int | None, total: int) -> str:
    """The find bar's counter: "2 of 7", "No matches", or nothing without a query."""
    if not query:
        return ""

    if index is None:
        return "No matches"

    return f"{index + 1} of {total}"

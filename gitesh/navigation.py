"""Tk-free math for stepping through the changed files with Prev/Next and the arrows."""

from __future__ import annotations

# A changed file in the sidebar: (repo path, file path).
FileKey = tuple[str, str]


def step_file(
    keys: list[FileKey], current: FileKey | None, step: int
) -> tuple[int, bool] | None:
    """Pick the next (step 1) or previous (step -1) file from keys.

    Stepping stays inside the current file's repo: past its last file it wraps
    to its first one (and the reverse) instead of moving on to the next repo.
    Returns (index into keys, whether it wrapped), or None when keys is empty.
    """
    if not keys:
        return None

    repo = current[0] if current else None
    positions = [i for i, (path, _file) in enumerate(keys) if path == repo]

    # No file of the current repo to step through: start at the first / last file of all.
    if not positions:
        return (0 if step > 0 else len(keys) - 1), False

    # The shown file is gone from the list (committed, discarded) or comes from a
    # commit: start at the first / last file of its repo.
    if current not in keys:
        return (positions[0] if step > 0 else positions[-1]), False

    position = positions.index(keys.index(current)) + step
    wrapped = not 0 <= position < len(positions)
    return positions[position % len(positions)], wrapped


def next_after_removed(
    previous: list[str], current: list[str], removed: str
) -> int | None:
    """Pick the replacement file index in current when the shown file disappears.

    Prefers the next file that followed removed in previous, then the closest
    file that preceded it, and finally the first remaining file. Returns None
    when current is empty.
    """
    if not current:
        return None

    positions = {path: index for index, path in enumerate(current)}

    if removed in previous:
        old_index = previous.index(removed)

        for path in previous[old_index + 1 :]:
            if path in positions:
                return positions[path]

        for path in reversed(previous[:old_index]):
            if path in positions:
                return positions[path]

    return 0

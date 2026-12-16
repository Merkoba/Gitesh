"""The branch picker's logic: which rows to show for a typed filter, and branch name checks.

Kept free of Tk so it can be tested; widgets/branch_dialog.py only draws the result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from gitesh.git import Branch, BranchList

# Characters git refuses anywhere in a ref name (see `git help check-ref-format`).
FORBIDDEN_CHARACTERS = set("~^:?*[\\")

RowKind = Literal["local", "remote", "create"]
ChoiceAction = Literal["switch", "create", "rename", "delete", "merge", "push"]


@dataclass(frozen=True)
class PickerRow:
    """One line of the picker: a branch, or "create a branch named <name>".

    problem says why a new name can't be used (create rows only).
    """

    kind: RowKind
    name: str
    branch: Branch | None = None
    problem: str | None = None


@dataclass(frozen=True)
class BranchChoice:
    """What the user picked in the dialog. name is the branch, or the new one for create."""

    action: ChoiceAction
    name: str
    branch: Branch | None = None


def branch_name_problem(name: str) -> str | None:
    """Why name can't be a new branch name, following git's rules, or None if it can."""
    if not name:
        return "Type a name"

    if name.startswith("-"):
        return "A branch name can't start with -"

    if name in ("HEAD", "@"):
        return f"{name} can't be used as a branch name"

    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in name):
        return "A branch name can't contain spaces"

    if any(char in FORBIDDEN_CHARACTERS for char in name):
        return "A branch name can't contain ~ ^ : ? * [ \\"

    if ".." in name or "@{" in name or "//" in name:
        return "A branch name can't contain .. or @{ or //"

    if name.startswith("/") or name.endswith(("/", ".")):
        return "A branch name can't start with / or end with / or ."

    for part in name.split("/"):
        if part.startswith(".") or part.endswith(".lock"):
            return "No part of a branch name can start with . or end with .lock"

    return None


def remote_short_name(name: str) -> str:
    """The branch part of a remote branch ("origin/feature/x" → "feature/x")."""
    return name.split("/", 1)[1] if "/" in name else name


def local_branches(info: BranchList) -> list[Branch]:
    """Local branches: the current one, then by last checkout, then by newest commit."""
    recent = {name: index for index, name in enumerate(info.recent)}
    local = [branch for branch in info.branches if not branch.remote]

    return sorted(
        local,
        key=lambda branch: (
            not branch.current,
            recent.get(branch.name, len(recent)),
            -branch.timestamp,
        ),
    )


def remote_only_branches(info: BranchList) -> list[Branch]:
    """Remote branches with no local branch of the same name yet, newest commit first."""
    local_names = {branch.name for branch in info.branches if not branch.remote}

    remote = [
        branch
        for branch in info.branches
        if branch.remote and remote_short_name(branch.name) not in local_names
    ]

    return sorted(remote, key=lambda branch: -branch.timestamp)


def picker_rows(info: BranchList, query: str) -> list[PickerRow]:
    """The rows for a typed filter: matching branches, then a create row for a new name.

    Matching ignores case. The create row appears when the typed text isn't the name
    of an existing branch: local, remote ("origin/x"), or the local name a remote one
    gets when switching to it ("x").
    """

    query = query.strip()
    needle = query.lower()

    rows = [
        PickerRow("local", branch.name, branch)
        for branch in local_branches(info)
        if needle in branch.name.lower()
    ]

    remote = [
        PickerRow("remote", branch.name, branch)
        for branch in remote_only_branches(info)
        if needle in branch.name.lower()
    ]

    rows.extend(remote)

    # Remote branches block both their full name and the local name switching would give them.
    taken = {branch.name for branch in info.branches}
    taken.update(remote_short_name(b.name) for b in info.branches if b.remote)

    if query and query not in taken:
        rows.append(PickerRow("create", query, problem=branch_name_problem(query)))

    return rows


def default_selection(
    rows: list[PickerRow], preferred: str | None = None
) -> int | None:
    """Row selected after the list changes: the first one that isn't the current branch.

    Without a filter that's usually the previous branch, to go back and forth. The
    current branch is only selected when it's the only row (Enter can't switch to it).
    A preferred local branch (the picker was opened for it) wins when it's listed.
    """

    for index, row in enumerate(rows):
        if preferred is not None and row.kind == "local" and row.name == preferred:
            return index

    for index, row in enumerate(rows):
        if row.branch is None or not row.branch.current:
            return index

    return 0 if rows else None


def row_detail(row: PickerRow) -> str:
    """Dim text after a row's name: tracking state and last commit date."""
    if row.kind == "create":
        return row.problem or "new branch from the current commit"

    branch = row.branch

    if branch is None:
        return ""

    parts: list[str] = []

    if branch.current:
        parts.append("current")

    if branch.remote:
        parts.append("remote")
    elif branch.track == "gone":
        parts.append("deleted on the remote")
    elif branch.upstream is None:
        parts.append("not published")
    elif branch.track:
        parts.append(
            branch.track.replace("ahead ", "↑").replace("behind ", "↓").replace(",", "")
        )

    if branch.date:
        parts.append(branch.date)

    return " · ".join(parts)


def primary_action(row: PickerRow | None) -> ChoiceAction | None:
    """What Enter (or the main button) does on the selected row, or None when nothing can."""
    if row is None:
        return None

    if row.kind == "create":
        return None if row.problem else "create"

    if row.branch is not None and row.branch.current:
        return None

    return "switch"


def can_rename(row: PickerRow | None) -> bool:
    """Only local branches can be renamed."""
    return row is not None and row.kind == "local"


def can_delete(row: PickerRow | None) -> bool:
    """Local branches other than the current one can be deleted."""
    return (
        row is not None
        and row.kind == "local"
        and row.branch is not None
        and not row.branch.current
    )


def ahead_count(branch: Branch) -> int:
    """Commits a branch is ahead of its upstream, read from git's tracking summary (0 if unknown)."""
    match = re.search(r"ahead (\d+)", branch.track)
    return int(match.group(1)) if match else 0


def can_push(row: PickerRow | None) -> bool:
    """Local branches with something to upload: not published yet, or ahead of their remote branch."""
    if row is None or row.kind != "local" or row.branch is None:
        return False

    return row.branch.published_as() is None or ahead_count(row.branch) > 0


def can_merge(row: PickerRow | None) -> bool:
    """Local branches can be merged into the main one (which one that is, git says later)."""
    return row is not None and row.kind == "local"

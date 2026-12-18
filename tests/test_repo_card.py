"""The repo card (gitesh/widgets/repo_card.py): its main button, the file filter and how file rows are reordered."""

from __future__ import annotations

from gitesh.git import FileChange, RepoStatus
from gitesh.widgets.repo_card import (
    PrimaryButton,
    badge_hint,
    box_to_message,
    can_push,
    filter_count_text,
    filter_files,
    filter_query,
    has_push,
    is_repo_clean,
    message_placeholder,
    message_to_box,
    other_branches_hint,
    pack_moves,
    primary_button,
    stat_texts,
)

CHANGE = FileChange("a.py", "M")


def status(**fields: object) -> RepoStatus:
    """A pushable status (branch with a remote), changed by fields."""
    base = RepoStatus(branch="main", upstream="origin/main", has_remote=True)

    for name, value in fields.items():
        setattr(base, name, value)

    return base


def test_changes_mean_commit_even_with_commits_to_push() -> None:
    # The accident this prevents: typing a message, clicking, and pushing instead.
    expected = PrimaryButton("Commit", "commit")
    assert primary_button(status(files=[CHANGE], ahead=2), False) == expected


def test_clean_tree_pushes() -> None:
    assert primary_button(status(ahead=2), False) == PrimaryButton("Push (2)", "push")


def test_nothing_to_do_is_disabled() -> None:
    assert primary_button(status(), False) == PrimaryButton("Push", None)
    assert primary_button(status(ahead=1, has_remote=False), False).action is None
    assert primary_button(status(ahead=1, branch="(detached)"), False).action is None


def test_new_branch_without_commits_can_be_published() -> None:
    # Made from a commit the remote already has: nothing ahead, but it isn't on the remote yet.
    new_branch = status(upstream=None)
    assert primary_button(new_branch, False) == PrimaryButton("Publish", "push")
    assert primary_button(new_branch, True) == PrimaryButton("Publish", None)
    assert primary_button(status(upstream=None, has_remote=False), False).action is None
    assert primary_button(status(upstream=None, has_head=False), False).action is None


def test_busy_and_errors_disable_it() -> None:
    # Busy keeps the label (no jumping text), only the action goes.
    assert primary_button(status(ahead=2), True) == PrimaryButton("Push (2)", None)
    assert primary_button(status(files=[CHANGE]), True) == PrimaryButton("Commit", None)

    assert primary_button(status(error="Folder not found"), False).action is None
    assert primary_button(None, False).action is None


def test_can_push_needs_a_remote_and_a_branch() -> None:
    # Ctrl+Enter pushes after its commit only when this holds (with or without commits ahead yet).
    assert can_push(status())
    assert not can_push(status(has_remote=False))
    assert not can_push(status(branch="(detached)"))
    assert not can_push(status(error="Folder not found"))
    assert not can_push(None)


def test_is_repo_clean() -> None:
    assert is_repo_clean(status())
    assert not is_repo_clean(None)
    assert not is_repo_clean(status(error="Folder not found"))
    assert not is_repo_clean(status(files=[CHANGE]))
    assert not is_repo_clean(status(unpushed_branches=["feature"]))
    assert not is_repo_clean(status(ahead=1))
    assert not is_repo_clean(status(behind=1))


def apply_moves(current: list[str], wanted: list[str]) -> list[str]:
    """Replay pack_moves() like Tk's pack(before=...) would, to check the final order."""
    keep = set(wanted)
    order = [item for item in current if item in keep]

    for item, before in pack_moves(current, wanted):
        if item in order:
            order.remove(item)

        order.insert(order.index(before) if before is not None else len(order), item)

    return order


def test_pack_moves_leaves_rows_in_place_alone() -> None:
    # The common poll: same files, or one removed, needs no repacking at all.
    assert pack_moves(["a", "b", "c"], ["a", "b", "c"]) == []
    assert pack_moves(["a", "b", "c"], ["a", "c"]) == []


def test_pack_moves_inserts_new_rows_where_they_belong() -> None:
    assert pack_moves(["a", "c"], ["a", "b", "c"]) == [("b", "c")]
    assert pack_moves(["a", "b"], ["a", "b", "c"]) == [("c", None)]
    assert pack_moves([], ["a", "b"]) == [("a", None), ("b", None)]


def test_pack_moves_reaches_any_order() -> None:
    cases = [
        (["a", "b", "c", "d"], ["d", "c", "b", "a"]),
        (["a", "b", "c"], ["c", "x", "a"]),
        (["a", "b", "c", "d"], ["b", "a", "d", "y", "c"]),
        (["a"], []),
    ]

    for current, wanted in cases:
        assert apply_moves(current, wanted) == wanted


def test_stat_texts_hide_zero_and_unknown_sides() -> None:
    assert stat_texts(12, 3) == ("+12", "-3")
    assert stat_texts(5, 0) == ("+5", "")
    assert stat_texts(0, 7) == ("", "-7")
    assert stat_texts(None, None) == ("", "")


def test_badge_hint_adds_the_line_totals() -> None:
    files = [FileChange("a.py", "M", added=4, deleted=1), FileChange("b.png", "M")]
    assert badge_hint(status(files=files)) == "2 changed files  ·  +4 -1"
    assert badge_hint(status(files=[FileChange("b.png", "M")])) == "1 changed file"


def test_other_branches_hint() -> None:
    assert other_branches_hint([]) == ""
    one = "feature has unpushed commits. Click to see it in the branches."
    assert other_branches_hint(["feature"]) == one
    two = "2 other branches have unpushed commits: a, b."
    assert other_branches_hint(["a", "b"]) == two
    many = "5 other branches have unpushed commits: a, b, c and 2 more."
    assert other_branches_hint(["a", "b", "c", "d", "e"]) == many


def test_has_push_matches_the_button() -> None:
    # The ⋯ menu's Push follows this, so it's off when a push would upload nothing.
    assert not has_push(status())
    assert not has_push(None)
    assert has_push(status(ahead=1))
    assert has_push(status(ahead=1, files=[CHANGE]))
    assert has_push(status(upstream=None))
    assert not has_push(status(upstream=None, has_remote=False))
    assert not has_push(status(ahead=1, branch="(detached)"))


def test_filter_query_needs_the_prefix_at_the_start() -> None:
    assert filter_query("/card") == "card"
    assert filter_query("/  widget card ") == "widget card"
    assert filter_query("Fix the card") is None
    assert filter_query(" /card") is None
    assert filter_query("") is None

    # Just "/" is already a filter (showing every file), so Commit is blocked right away.
    assert filter_query("/") == ""

    # A doubled slash escapes it: a message that starts with "/".
    assert filter_query("//var is now /bin") is None
    assert filter_query("//") is None


def test_doubled_slash_commits_a_single_one() -> None:
    assert box_to_message("//var is now /bin") == "/var is now /bin"
    assert box_to_message("var is now /bin") == "var is now /bin"
    assert box_to_message("/card") == "/card"


def test_messages_starting_with_a_slash_go_back_in_escaped() -> None:
    # Recalled from history (or suggested, or restored after an undo), it must not turn into a filter.
    assert message_to_box("/var is now /bin") == "//var is now /bin"
    assert message_to_box("Fix /login") == "Fix /login"
    assert filter_query(message_to_box("/login redirects")) is None

    for message in ["/a", "//b", "c", ""]:
        assert box_to_message(message_to_box(message)) == message


def test_filter_files_matches_every_word_anywhere_in_the_path() -> None:
    files = [
        FileChange("gitesh/widgets/repo_card.py", "M"),
        FileChange("gitesh/app.py", "M"),
        FileChange("tests/test_repo_card.py", "A"),
    ]

    paths = [change.path for change in filter_files(files, "CARD widget")]
    assert paths == ["gitesh/widgets/repo_card.py"]
    assert len(filter_files(files, "card")) == 2
    assert filter_files(files, "") == files
    assert filter_files(files, "nothing") == []


def test_filter_count_text() -> None:
    assert filter_count_text(12, 12, False) == "12"
    assert filter_count_text(3, 12, True) == "3/12"


def test_filtering_blocks_commit_but_not_push() -> None:
    # The filter text must never end up as a commit message.
    changes = status(files=[CHANGE])
    push = PrimaryButton("Push (2)", "push")
    assert primary_button(changes, False, True) == PrimaryButton("Commit", None)
    assert primary_button(status(ahead=2), False, True) == push


def test_placeholder_mentions_the_filter_only_when_it_is_on() -> None:
    assert "/filter" in message_placeholder(True)
    assert "/" not in message_placeholder(False)

# Agent Guidelines

## Codebase Map

- Read `CODEBASE_MAP.txt` first on new tasks for a quick overview of the directory layout, the core modules (`gitesh/`), the Tk widgets (`gitesh/widgets/`), the data flow, and the scripts, instead of re-scanning the repository. Keep `CODEBASE_MAP.txt` updated if you add, remove, or rename files, or move responsibilities between them.

## Project Notes

- Gitesh is a Python + Tkinter desktop app, made for Linux but kept working on Windows and macOS: OS-specific paths and commands go through `gitesh/system.py`. Entry point: `main.py` (source tree) or the installed `gitesh` command → `gitesh/cli.py` (flags) → `gitesh/app.py`.
- Git calls are blocking and must run in background threads through `TaskRunner` (`gitesh/tasks.py`). Never touch Tk widgets from a worker thread.
- Repository actions go in `gitesh/actions.py`. New entries for a repo's "⋯" menu go in `RepoActions.menu_items()`.
- Confirmations use the generic system: add a preset to `gitesh/confirms.py` and show it with `ask_confirm()`.
- Colors and fonts come from `gitesh/theme.py`. Don't hardcode colors in widgets.
- New settings: add them to `DEFAULT_SETTINGS_TEXT` (with a comment), the `Settings` dataclass and `SETTING_TYPES` in `gitesh/config.py`, plus the README settings table. The settings file is user-edited text: never rewrite it from parsed data.

## Naming Style

- Do **not** prefix "private" or internal helper functions with a leading underscore (e.g., write `def do_something():`, not `def _do_something():`).
- Avoid leading underscores on module-level helper variables/constants and attributes as well — use normal, descriptive names (except standard Python dunder methods like `__init__` or `__post_init__`).

## Vertical Spacing (Blank Lines)

Follow a strict structural rule for blank lines rather than grouping statements by logical relatedness:

- **Keep consecutive single-line statements together** with no blank lines between them, even when they are logically unrelated.
- **Separate anything that spans multiple lines** from adjacent single-line statements and from other multi-line blocks with a blank line, even when they are logically related (do not add blank lines immediately after a block header or at the end of a block).
- This applies to **both** compound blocks (`if`/`else`, `for`, `while`, `try`/`except`, `with`) **and** single statements wrapped across multiple lines (e.g., multi-line function calls, assignments, or collection literals) — if a statement spans more than one line, treat it as a block.
- **Treat a leading comment and the code it describes as a block** — keep the comment directly attached to the code it describes (no blank line after the comment), and surround the whole comment + code unit with blank lines just like any other multi-line block. This applies to commented multi-line blocks as well as commented single-line statements:
  - A comment followed by a single-line statement forms a multi-line unit, so place a blank line before the comment and after the statement.
  - When a comment describes multiple consecutive single-line statements, keep those lines grouped directly under the comment, then add a blank line before unrelated statements that follow.
- **Exception for collection literals (lists, tuples, dicts, sets)**: do **not** add blank lines before comments or between multi-line items inside a collection literal — the formatter/linter removes empty lines between collection elements anyway, so keep elements and their comments compact inside the collection.

Example:

```python
some_action()
a = 5
x = len("something")

if a < 4:
    do_something()

b = 49
other_action()

# Leading comments belong to the block, so the blank line goes before the comment.
result = compute(
    a,
    b,
    flag=True,
)

c = result + 1

# A commented single line is also treated as a block.
limit = 10

d = c + limit

# Group consecutive lines together when the comment describes all of them.
prepare_input()
run_step()
save_output()

unrelated_action()

for x in some_list:
    x += 1

    if x > 4:
        print("ok")
    else:
        print("what")

    x += 2
    print(x)

items = [
    # Primary option
    make_item(
        name="first",
        enabled=True,
    ),
    # Fallback option (no blank line between items inside a collection)
    make_item(
        name="second",
        enabled=False,
    ),
]

something = 45
m = "another line"
```

## Comments

- Add clear, helpful comments whenever logic is complex, non-obvious, or hard to follow, explaining the intent or why an approach is used.
- When implementing new functions, include a brief comment or docstring describing what the function does.
- Avoid redundant comments that just restate obvious code; focus on making non-trivial behavior easy to understand at a glance.

## Testing

- Tests live in `tests/` (pytest, plain `assert`s, one `test_<module>.py` per module under test) and run with `utils/test.sh` (extra arguments go to pytest, e.g. `utils/test.sh -k diff`). `utils/check.sh` and `utils/check2.sh` run them too, after the linters and type checkers.
- When you add or change logic in a module that can be tested without a display (`git.py` parsers, `diff.py`, `diff_layout.py`, `config.py`, `history.py`, `editor.py`, ...), add or update tests for it in the same task. Bug fixes get a test that would have caught the bug.
- Keep testable logic out of widgets: put calculations in plain functions that take data and return data (like `gitesh/diff_layout.py` for the diff view), and leave the widget to apply the result. Tests must not create Tk windows.
- Tests are type-checked like the app (`mypy --strict` and `pyright` cover `tests/`), so annotate test functions and fixtures (`-> None`, `tmp_path: Path`).
- Use `tmp_path` for files and real git repositories (see the `repo` fixture in `tests/test_git.py`); never touch the user's settings, state or cache folders.
- pytest is a development-only dependency: it's in `requirements-dev.txt` and in the nix dev shell (`pythonDevFor` in `flake.nix`), not in `requirements.txt`.

## Linting & Checks

Use the `check-and-format` skill at the end to ensure space formatting is correct, types check and the tests pass, and to fix other issues.

## Sanity Checks & Pushback

- If a request seems excessive, questionable, or would require a large refactor, heavy new dependencies, breaking changes, or anything otherwise drastic, **stop and warn the user first** instead of going straight ahead with it. Explain the tradeoffs, propose simpler alternatives if applicable, or ask clarifying questions to confirm before proceeding.

## End-of-Task Summary

At the end of a task, after summarizing what was done:

- **Vibe check**: Add a short, honest note on how the changes felt — e.g. whether they came out clean, proper, useful, and well-fitted to the codebase, or if anything felt awkward, hacky, fragile, or odd.
- **Suggested follow-ups**: If something obvious was left out of the request, or an adjacent, useful piece can be done right away to round out the work, briefly suggest it at the end so nothing important gets missed.

## Dependencies

Third-party dependencies are allowed. Gitesh is not a stdlib-only project.

- **Prefer a well-maintained library over hand-written code** when it does the job better: more correct, covers more cases (other OSs, more languages), or is the standard tool for it. Examples: `platformdirs` for data folders, `pygments` for syntax highlighting. Don't reimplement these by hand to avoid a dependency.
- Only ask first when a dependency is heavy (large, native extensions, a whole framework) or replaces just a few trivial lines.
- When adding or removing one, edit `requirements.txt`, `pyproject.toml` (`dependencies`), `flake.nix` (the `pythonFor` package list) and `packaging/arch/PKGBUILD` (`depends`, Arch's `python-<name>` package), and update this list.
- Pygments has no type hints: libraries without them need an `ignore_missing_imports` section in `mypy.ini`.
- Current third-party dependencies: `platformdirs`, `pygments`, `pillow`, `markdown-it-py`. Development only: `pytest` (`requirements-dev.txt` and the dev shell's `pythonDevFor` in `flake.nix`).

## Readme

If something changed and the readme must be updated then do that.

## Commit/Push button
The button never shows busy text: while the repo is busy it keeps its label and is only disabled.
Busy messages ("Pushing…", "Writing a message…") are shown over the message box (busy_overlay in repo_card.py), so the card never changes height.
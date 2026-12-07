---
name: check-and-format
description: Run utils/check.sh, inspect the resulting git diff, and apply formatting fixes so all changes strictly follow AGENTS.md preferences. Use when validating changes, running checks, or cleaning up after auto-formatters. Why?
---

# Check and Format

Run the repository check script, review everything it modified, and ensure the final code strictly respects all style and formatting rules in `AGENTS.md`.

This is because ruff format is going to turn long lines into multi-line lines, and they'll be touching other single lines like:

line 1
previously_long(
  1,
  2,
  3m
)
another line

It should be:

line 1

previously_long(
  1,
  2,
  3m
)

another line

---

Just like AGENTS.md describes.

## Steps

1. **Run the check script**
   Execute `utils/check.sh` from the repository root and capture its output. If it reports errors or failing checks, note them for fixing.

2. **Inspect the diff**
   Run `git status` and `git diff` to inspect every change made by `utils/check.sh` (as well as any pending working-tree edits).

3. **Review against `AGENTS.md`**
   Read `AGENTS.md` in full and check every modified hunk in the diff against its formatting, syntax, spacing, and style preferences.

4. **Apply formatting fixes**
   Edit any lines that `utils/check.sh` reformatted in a way that conflicts with `AGENTS.md`, and resolve any remaining issues flagged by the script. Do not alter unrelated logic or untouched code.

5. **Final verification**
   Run `git diff` once more to confirm all changes are clean and compliant with `AGENTS.md`, then briefly report what `utils/check.sh` flagged or changed and what formatting fixes were applied.
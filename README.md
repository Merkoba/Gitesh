<p align="center"><img src="https://raw.githubusercontent.com/merkoba/gitesh/main/gitesh/assets/icon.png" alt="Gitesh icon" width="256"></p>

# Gitesh

A mouse-driven git overview for the repositories you work on, made with Python and Tkinter.

Gitesh shows the changes of several repositories side by side, like the VS Code
source control panel, but as its own app.

## Opinionated by design

Gitesh is built around one person's workflow: the dev's (madprops). Each
feature is there because madprops needed it, and works the way madprops
wanted it to.

It is not a full git client. There's no staging area, no interactive
rebase, no merge conflict editor, no branch graph, and no attempt to wrap
every git command in a button. For anything it doesn't do, there's the
terminal.

The core of it is short: look at what changed across several repositories,
commit everything with a quick message, push when ready, and throw away what
you don't want. Around that core it covers the everyday steps that would
otherwise mean a trip to the terminal or to GitHub:

- **Branches**: switch, create, rename and delete them, with a way back when
  a delete was a mistake.
- **Merging**: merge a branch into the main one after a preview of what would
  land and whether it conflicts, like a pull request without the web page.
  Conflicts are reported, not solved: that stays in your editor.
- **Releases**: tag a commit, and make a GitHub release from it.
- **Undo**: take back the last commit, a discard or a deleted branch.

Each of these does the one common thing, safely, and stops there. Merging
means "this branch into main", not arbitrary merges; branches are a list to
pick from, not a graph.

If you work like madprops, keeping a handful of repositories that you
commit to often and with little ceremony, Gitesh should feel right. If you
need fine control over history, a general-purpose git client is a better
fit.

Made on and for Linux. It also runs on Windows and macOS (data folders,
opening files and links, sounds and notifications adapt), but those are less
tested.

![](https://raw.githubusercontent.com/merkoba/gitesh/main/img/screenshot.png)

## Features

- **Multi-repo panel**: every registered repository gets a card with its
  branch, unpushed/incoming commit counts and changed files. The panel
  scrolls with the mouse wheel and cards can be collapsed. A collapsed card
  still shows how many files changed (e.g. **● 3**) next to its branch.
  A card only follows the branch that is checked out, so when another local
  branch holds commits that aren't on the remote, a line on the card names it.
  Click that line to open the branch picker on that branch, where **Push**
  uploads it without switching to it.
- **Line counts**: each changed file shows its added and deleted lines
  (**+12 -3**, against the last commit), and the CHANGES header shows the
  total of the repository. Binary and very large files have no counts.
- **App menu**: click **Gitesh** at the top left for About, Expand all /
  Collapse all / Collapse clean (collapse repos with no changes or
  unpushed/incoming commits), Recent activity, Open settings folder and Quit.
- **Remembered window**: size, position, maximized state, sidebar width,
  collapsed cards and line wrapping are restored on the next start (kept in
  `window.json` in the [state folder](#where-files-are-kept)). Removing a repo
  forgets whether its card was collapsed, so adding it back shows it expanded.
  Double-click the divider next to the sidebar to reset it to its default
  width. **F11** toggles
  fullscreen.
- **Commit / Push**: type a message and press Enter (or click **Commit**) to
  commit *all* changes (untracked files included, no staging). Ctrl+Enter
  commits and then pushes, or with an empty box pushes the commits waiting to
  go out. Like VS Code, the button next to the box reads **Commit** while there are changes, and
  only turns into **Push (N)** once everything is committed, so it never
  pushes by accident. It's disabled when there's nothing to push, no remote,
  or a detached HEAD. The first push of a new branch sets its upstream; a new
  branch with no commits of its own yet shows **Publish** to create it on the remote. Click the "pushed" notification to
  open the pushed commit on the remote's web page. A push that had nothing
  to upload says so instead of "pushed".
- **Message history**: Up/Down in the message box cycle through the
  messages you committed in that repository (kept in
  `commit_history.json` in the state folder). With no history yet, Up
  fills in `Mods` (see `default_commit_message`). Escape, or clicking
  anywhere else, leaves the box.
- **Filtering files**: start the message box with `/` (like Dolphin's filter
  bar) to filter the card's changed files instead of writing a message:
  `/card` lists only the paths with "card" in them, and several words must
  all match (`/widget card`). The count reads matches/total, and Commit is off
  while filtering. Enter opens the first match, and opening a file or pressing
  Escape clears the filter. For a message that really starts with a slash,
  double it: `//login redirects home` commits `/login redirects home`.
  Turn it off with `file_filter = false`.
- **Suggested messages**: set `message_command` to a program that writes
  commit messages, like [Claude Code](https://claude.com/claude-code)'s
  `claude -p`, and a **✨** button appears next to the commit box (Ctrl+Space
  in the box does the same). It runs the
  command in the repository with the changes on stdin (recent commit messages,
  the changed files and the diff, untracked files included) and puts what it
  prints in the box. Nothing is committed until you press Enter or **Commit**.
  `message_instructions` adds rules at the end of that input, whatever the
  command's prompt says (by default: no Co-Authored-By line).
  `claude -p` runs your Claude Code hooks like any session (a notification
  hook flashes on every click): add `--settings '{"disableAllHooks": true}'`
  to skip them.
- **Diff view** with two modes:
  - **Full file** (default): the whole file with additions and deletions
    highlighted in place.
  - **Changes**: only the changed parts with a few lines of context.

  On start, the first changed file (from the top card) is shown right away.
  When a file you're looking at stops being a change (discarded, committed),
  the view moves to the next remaining changed file of that repo, or back to
  recent activity when none are left.

  Modified lines highlight the exact changed words/tokens inline. Code is syntax
  highlighted with [Pygments](https://pygments.org/), so every language it knows
  is colored, picked from the file name. Very large files and very long lines
  (minified code, one-line SVGs) stay plain so they open quickly. Long lines
  don't wrap by default (a horizontal scrollbar appears, and Shift + wheel
  scrolls sideways); press **Wrap** in the toolbar to toggle line wrapping
  (remembered across restarts).

  Images (PNG, JPG, GIF, WebP, BMP, ICO) are shown instead of a "binary
  file" notice, read with [Pillow](https://python-pillow.org/): a changed
  image shows Before and After side by side, scaled down to fit the pane,
  and animated GIFs play.

  ![Image diff showing Before and After](https://raw.githubusercontent.com/merkoba/gitesh/main/img/images.png)

  Markdown files (README.md and the like) get a third mode, **Preview**: the
  file rendered with headings, lists, task lists, quotes, tables, links and
  highlighted code blocks, read with
  [markdown-it-py](https://github.com/executablebooks/markdown-it-py). Local
  images are shown in place, and so are GitHub links to the repo's own files
  (`raw.githubusercontent.com/<you>/<repo>/...`), read from disk without
  downloading anything; other remote images keep a clickable placeholder.
  README-style HTML (a centered logo and title) is understood. Links to
  `#headings` scroll the preview, URLs open in the browser and relative links
  open the file. The preview opens at the top, follows Older / Newer and
  live edits, can be searched with **Ctrl+F**, and **Open** starts the editor
  at the part in view. **⋯ → View README** shows a repository's README this
  way even when it has no changes, and `markdown_preview = true` opens every
  Markdown file in Preview.

- **Recent activity**: with no file selected (on start with nothing
  changed, or with the **⌂** button), the diff pane shows the last 7 days
  of commits across every repository (see `activity_days`), newest first and
  grouped by day: time, repo, message, lines added/removed and file count.
  Commits by other people show their author, unpushed ones a **↑**, and new
  tags appear in the timeline. Click a commit to list its files, and a file
  to see that commit's version of it. Pressing **⌂** while the overview is
  shown closes every opened commit. Repos with unpushed commits get a
  line on top that opens their **Unpushed commits** list.

  ![Recent activity overview](https://raw.githubusercontent.com/merkoba/gitesh/main/img/overview.png)

- **Change navigation**: with a file shown, **Down** (or the **Next**
  button) jumps to the next group of changes (changes that fit on screen
  together count as one). After the last change of a file it moves on to the
  first change of the next changed file of the same repo, and from the repo's
  last file back to its first one (it never moves on to another repo). **Up**
  (or **Prev**) walks the same trail backwards, so Next then Prev always
  brings you back where you were. **Right** (or **>**) and **Left** (or **<**)
  skip the changes within a file and jump straight to the next or previous
  changed file of the same repo (wrapping the same way). Files in collapsed
  cards are skipped.
  Scrolling by hand continues the trail from what's visible. A soft sound
  plays when navigation wraps from the repo's last file back to its first (or
  the reverse), so you know you're going over the same files again.
- **Minimap scrollbar**: an overview of the file next to the diff that
  marks additions and deletions. Click to jump, drag to scroll.
- **Go back in time**: **‹ Older** / **Newer ›** step through the versions
  of the file. Only commits that changed the file are shown, and renames
  are followed.
- **Open** the file in your editor, at the line you're looking at.
- **Copy**: select text in the diff with the mouse and copy it with
  **Ctrl+C** or the right-click menu (which also has **Select all**).
- **Find** (**Ctrl+F**): search the file shown (or its Markdown preview), ignoring case. Every match is
  highlighted; **Enter** / **Shift+Enter** (or **F3** / **Shift+F3**) jump to
  the next or previous one and **Escape** closes the bar. The search stays
  open while you move to other files or versions, and F3 reopens a closed
  bar with the last search.
- **Discard** a single file or **Discard all**, both behind a confirmation.
  Discards can be undone from the notification or later from the
  repository's **⋯** menu (until Gitesh is closed). Right-clicking a file in
  the sidebar opens a menu to open it in the editor, open its containing
  folder, copy its relative or full path, or discard it.
- **Tag**: tags the current commit and pushes it. The confirmation has an
  optional name field: type a name (e.g. `v1.2.0`), or leave it empty to use
  the total commit count (e.g. `1200`). With `confirm_tag` off there is no
  dialog and the commit count is used. Unpushed commits are pushed first. If
  the name is invalid or the tag already exists, nothing happens.
- **⋯ menu**: Fetch, Pull, Push, Branches, Merge branch, View README (the repo's README.md rendered), Open folder, Open terminal, Open repo
  (the remote's web page, e.g. on GitHub), Unpushed commits, Undo last
  commit, Undo discard, More, Remove from list. Push is disabled
  when there's nothing to upload, like the button. The **More** submenu holds
  the rarely needed ones: Make release, Remote URL, Copy path, Move (to the
  top, up, down, to the bottom: reorders the repositories in the panel).
- **Remote URL** (⋯ → More): changes where the repository's remote (`origin`,
  or the first one) points, for example after renaming or moving it on GitHub.
  The current URL is prefilled. Gitesh then fetches from the new URL: if that
  fails the URL is still set, and a notification says why it couldn't be
  reached. A repository without a remote gets the URL added as `origin`.
- **Branches** (⋯ menu, or click the branch name on the card): a filter box
  over the repository's branches: the current one, then the ones used most
  recently, then remote branches with no local copy yet. Type to filter,
  Up/Down to select, Enter or double-click to switch. Uncommitted changes come
  along; if they'd conflict, git refuses and nothing changes. Picking a remote
  branch creates a local one that tracks it. Typing a name that isn't a branch
  offers **Create branch** (from the current commit, then switches to it).
  **Rename…** renames the selected branch; a published one stops tracking its
  old remote name, and the next push publishes it under the new one.
  **Delete…** deletes a local branch (never the current one, and never the
  remote branch). The confirmation says whether any of its commits are on no
  other branch, remote branch or tag; if so it lists them and you have to type
  the branch name. The notification afterwards can restore the branch.
  **Merge…** opens the merge preview for the selected local branch (see below).
  **Push** pushes the selected local branch without switching to it (enabled
  when it isn't published yet or is ahead of its remote branch); the first
  push publishes it and sets its upstream.
- **Merge branch** (⋯ menu, or **Merge…** in the branch picker for any local
  branch): merges a branch into the main branch, on your machine, without a
  pull request. The main branch is the remote's default one (or
  `init.defaultBranch`, `main`, `master`). A preview comes first, made after
  fetching so it's compared with what the remote has now: the commits that
  would land, the files they touch and whether they merge cleanly, checked
  without touching the working tree. With conflicts there's no Merge button,
  only the list of conflicting files: solve them in a terminal (merge the main
  branch into yours) and come back. **Merge** checks out the main branch,
  updates it to the remote's when that is ahead, merges, and leaves you on it;
  your branch is kept as it is. With **Push main afterwards** on (the default
  when there's a remote), the main branch is pushed after the merge.
  **Squash into one commit** (off unless `merge_squash` is set) adds the
  branch's changes as a single new commit, with a message you can type; the
  branch then isn't recorded as merged, so continue on a new branch afterwards.
  It needs a clean working tree, and if anything fails before the merge is
  done, nothing is merged and your branch is checked out again.
- **Unpushed commits** (⋯ menu): lists the commits a push would upload,
  newest first (the order Undo last commit takes them back), with the files
  each one changed. Click a file to see that commit's version of it in the
  diff view (then step with Older/Newer). **Copy file list** copies every
  changed path once. **Undo last commit…** takes back the top commit (same
  confirm as the ⋯ menu) and reopens the list, to undo commits one by one.

  ![Unpushed commits window](https://raw.githubusercontent.com/merkoba/gitesh/main/img/unpushed.png)

- **Undo last commit** (⋯ menu): removes the last commit after a
  confirmation and puts its changes back in the working tree, uncommitted.
  Its message goes back into the message box. Commits that are already
  pushed, merge commits and the first commit of a repository are refused.
- **Make release** (⋯ → More): publishes a GitHub release with the
  [GitHub CLI](https://cli.github.com) (`gh`, signed in with `gh auth login`).
  The tag starts as the project's version with the `release_tag_prefix`
  (`v` by default): `23.0.0` in `package.json` becomes `v23.0.0`. The version
  is read from `package.json`, `pyproject.toml`, `Cargo.toml`, `composer.json`,
  `deno.json`, `jsr.json`, `pubspec.yaml`, `setup.cfg`, `setup.py`, `mix.exs`,
  `build.gradle(.kts)`, `pom.xml`, `CMakeLists.txt` (`project(... VERSION ...)`),
  `meson.build`, `configure.ac`, `manifest.json`, `VERSION`, `version.txt`,
  or a Python package's `__version__` / `VERSION`, the first one found. The tag
  can be changed to anything; a line under it says whether it's new (created on
  the current commit and pushed, after any unpushed commits), already exists
  (here, on GitHub, or on an older commit) or already has a release. Then a
  **name** (the tag when empty), a **description** in Markdown and
  **Generate notes** (GitHub's own notes, added after the description),
  **Draft** and **Pre-release**. **Fill from commits** adds the commit
  messages since the previous GitHub release (its tag, whatever its name: a
  release "v21.2" made on the tag `1122` counts; offline, tags shaped like the
  new one, like `v*`, are preferred), skipping ones that say nothing: merges,
  reverts, `default_commit_message`, and messages with fewer than two telling
  words ("Mods", "Fixes", "Fix typo", "Theme mod"); repeats like "Preset mods"
  and "Preset mods 2" give one line. If the tag already has a release, Gitesh
  offers to edit it (name, description and options are replaced) or cancel.

  ![Make release wizard](https://raw.githubusercontent.com/merkoba/gitesh/main/img/release.png)

- **Live updates**: repositories are checked every couple of seconds while
  the window is focused, and right away when you come back to it. Each card
  also has its own **↻** refresh button.
- **Text settings**: a TOML file edited inside the app that holds only what
  you change, next to a Reference tab with every setting to copy from, plus
  Save, Restore defaults and a Find bar (Ctrl+F).

## Running

### Nix

```sh
nix run                # run the packaged app
nix develop            # shell with python+tkinter, git, ruff, mypy, pyright, pytest
./run.sh               # run from the source tree
```

The Nix package also installs a `gitesh.desktop` entry with the app icon, so
Gitesh shows up in app launchers (rofi, GNOME, KDE, ...) once it's in your
system or home-manager packages.

### Arch Linux

A `PKGBUILD` for the AUR (`gitesh-git`, built from the latest commit) is in
`packaging/arch`. It installs the `gitesh` command, the launcher entry and the
icon, with tkinter and git as dependencies. It builds the latest commit on
GitHub, not your local checkout. Without an AUR helper:

```sh
cd packaging/arch
makepkg -si
```

### Other Linux distributions (pipx)

Gitesh needs Python 3.12+ with tkinter, and git. Install those with your
package manager, plus [pipx](https://pipx.pypa.io), which installs Python apps
in their own environment:

```sh
sudo apt install python3-tk git pipx          # Debian 13+ / Ubuntu 24.04+
sudo pacman -S python tk git python-pipx      # Arch
sudo dnf install python3-tkinter git pipx     # Fedora
```

Then install Gitesh and add it to your app launchers:

```sh
pipx install gitesh
gitesh --install-desktop
```

`gitesh --install-desktop` writes `~/.local/share/applications/gitesh.desktop`
(and a copy of the icon), so Gitesh shows up in rofi, GNOME, KDE, ...
`gitesh --uninstall-desktop` removes them. Update with `pipx upgrade gitesh`
and remove with `pipx uninstall gitesh`. If the `gitesh` command isn't found,
run `pipx ensurepath` and open a new terminal.
`uv tool install gitesh` works too, and
`pipx install git+https://github.com/merkoba/gitesh` installs the latest
unreleased code.

### From the source tree

With Python 3.12+ (with tkinter) and git installed:

```sh
pip install -r requirements.txt   # platformdirs, pygments, pillow, markdown-it-py
./run.sh               # Linux / macOS
python main.py         # Windows (pythonw main.py to run without a console)
```

Running `python3 main.py --install-desktop` from the source tree adds a
launcher entry that runs this checkout.

### Optional tools

`zenity` (or `kdialog`) is optional. When installed, the "Add repo" wizard
uses it for a native folder picker.

`notify-send` (libnotify) is optional. When installed, a desktop notification
is shown when a push or tag finishes while the window is unfocused. macOS uses
its notification center; Windows shows no notification.

`gh` (GitHub CLI) is optional. **Make release** needs it, signed in with
`gh auth login`; Gitesh never sees your GitHub credentials.

### Where files are kept

| | Linux | macOS | Windows |
| --- | --- | --- | --- |
| Settings | `~/.config/gitesh` | `~/Library/Application Support/gitesh` | `%APPDATA%\gitesh` |
| State (window, message history, removed repos) | `~/.local/state/gitesh` | `~/Library/Application Support/gitesh` | `%LOCALAPPDATA%\gitesh` |
| Cache (discard backups) | `~/.cache/gitesh` | `~/Library/Caches/gitesh` | `%LOCALAPPDATA%\gitesh\Cache` |

The folders come from [platformdirs](https://pypi.org/project/platformdirs/). On
Linux the `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME` variables are
respected.

## Settings

Settings live in `settings.toml` in the settings folder (`~/.config/gitesh` on
Linux, see [above](#where-files-are-kept)). Open them with **⚙ Settings**:
the window has two tabs (Ctrl+Tab switches, unsaved edits are kept).

- **Settings** is your file. It starts almost empty, since anything missing
  keeps its default: only the settings you change go in, above the
  `[[repo]]` blocks (in TOML, a line below `[[repo]]` belongs to that repo).
  Edit the text and press **Save** (or Ctrl+S). Invalid settings are reported and not saved,
  and so are unknown ones (usually typos, with a hint like *Did you mean "push_on_commit"?*,
  or settings an update renamed or removed).
  **Restore defaults** clears every setting and keeps your repositories.
- **Reference** shows every available setting with its comments and default
  value, read only. Select the lines you want and press **Copy to settings**:
  they're added to your file above the repositories (a setting already there
  is shown instead of added twice). New settings added by updates show up here.

**Find…** (or Ctrl+F) opens a find bar in either tab: Enter / Shift+Enter (or F3 / Shift+F3)
jump to the next or previous match, Escape closes it. F3 reopens a closed bar
with the last search.

![Settings editor](https://raw.githubusercontent.com/merkoba/gitesh/main/img/settings.png)

| Setting | Default | Description |
| --- | --- | --- |
| `editor` | `"code -g {file}:{line}"` | Command used by "Open" (see placeholders below) |
| `terminal` | `""` | Command used by **⋯ → Open terminal** (`""` = auto-detect `$TERMINAL` / installed terminal; supports `{repo}`) |
| `push_on_commit` | `false` | Push automatically after each commit |
| `confirm_push` | `false` | Ask for confirmation before pushing (automatic pushes from `push_on_commit` never ask) |
| `confirm_tag` | `true` | Ask for confirmation (with an optional tag name) before creating and pushing a tag. Off: the commit count is used |
| `merge_squash` | `false` | Start the merge dialog with **Squash into one commit** on |
| `release_tag_prefix` | `"v"` | Added to the detected version to name a release's tag (versions starting with `v` are kept as they are) |
| `notify_on_push` | `true` | Desktop notification when a push or tag succeeds or fails while the window is unfocused |
| `default_commit_message` | `"Mods"` | Message Up offers when a repo has no history (empty = none) |
| `message_command` | `""` | Command behind the ✨ button: gets the changes on stdin, prints a commit message (empty = no button). Split like a shell command, so quote the prompt; `'''...'''` around the value and `"..."` around the prompt allow apostrophes. Example: `'''claude -p "Write a one-line git commit message for these changes. Don't add a body. Output only the message."'''` |
| `file_filter` | `true` | Typing `/` first in the commit box filters the repo's changed files (`//` commits a message starting with `/`). Off: the box is only for messages |
| `message_instructions` | `"Don't add a Co-Authored-By line or any other trailer."` | Instructions added at the end of what `message_command` gets on stdin (empty = none) |
| `poll_interval` | `2.0` | Seconds between automatic checks for changes |
| `poll_when_unfocused` | `false` | Keep checking while the window is unfocused |
| `default_view` | `"full"` | `"full"` or `"changes"` |
| `markdown_preview` | `false` | Open Markdown files (README.md, ...) in the **Preview** mode instead of `default_view` |
| `context_lines` | `3` | Context lines in the "changes" view |
| `max_file_kb` | `2048` | Larger text files are not rendered (images have their own, larger limit) |
| `syntax_highlighting` | `true` | Color code in the diff view by language (from the file name, very large files stay plain) |
| `activity_days` | `7` | Days of commits shown in the "Recent activity" overview |
| `diff_font_family` / `diff_font_size` | `""` / `13` | Font of the diff view (empty = automatic) |
| `ui_font_family` / `ui_font_size` | `""` / `12` | Font of the interface (empty = automatic) |
| `tooltip_delay` | `1.0` | Seconds the pointer must rest on a button before its tooltip shows |
| `wrap_sound` | `true` | Soft sound when Prev/Next wraps around the changed files of a repo |
| `discard_history` | `20` | How many discards can be undone per session |

### Editor placeholders

| Placeholder | Value |
| --- | --- |
| `{file}` | Absolute path of the file |
| `{relfile}` | Path relative to the repository |
| `{line}` | First visible changed line, or the top line of the view |
| `{repo}` | Absolute path of the repository |

If the command has no placeholders, the file path is appended at the end,
so `editor = "code"` works too. Terminal editors need a terminal, for example
`editor = "kitty -e nvim +{line} {file}"`.

### Repositories

Each repository is a `[[repo]]` block at the end of the settings file:

```toml
[[repo]]
name = "Projekt"
path = "/some/path"

[[repo]]
path = "/some/other/fun"   # no name: shown as "fun"
```

**+ Add repo** (in the panel or the settings editor), or a double-click on the
empty space below the cards, opens a wizard that adds the block for you.
Its **Browse…** starts in the folder where most of your repositories live (e.g. `~/projects` when you have `~/projects/app`),
or your home folder before the first one. **Remove from list** in a card's **⋯** menu deletes
the block, along with a comment written right above its `[[repo]]` line.
Neither touches the repository on disk.

The panel shows the repositories in the order of their blocks. To reorder
them, drag a card by the **✥** handle in its header (left of **Tag**): a line shows
where it will land, and holding it near the top or bottom scrolls the list.
**⋯ → More → Move** on a card (To the top, Up, Down, To the bottom) does the
same. Both reorder the blocks for you. A comment written right above a
`[[repo]]` line (no blank line in between) moves with its repository; other
comments and blank lines stay where they are.

Removed repositories are remembered: the wizard lists them under
**Recently removed**, newest first, and a click adds one back with the name it
had. So you can keep only the repositories you're working on in the panel and
bring the others back without typing their paths. The **✕** next to one forgets
it. The list holds the last 30 (also the blocks you delete by hand in the
settings editor) and is kept in `removed_repos.json` in the state folder;
repositories whose folder is missing are hidden.

## Development

- `CODEBASE_MAP.txt` describes every file and where things live.
- `AGENTS.md` has the code style rules (naming, blank lines, comments).
- `utils/check2.sh` runs `ruff check`, `mypy --strict`, `pyright` and the tests
  (`utils/check.sh` does the same after `ruff format`).
- `utils/test.sh` runs the test suite in `tests/` with pytest (extra arguments go
  to pytest, e.g. `utils/test.sh -k diff`). Outside the Nix shell, install the
  development tools with `pip install -r requirements-dev.txt`.

## License

Dual-licensed under the GPLv3 or a commercial license. See `LICENSE`.
For commercial licensing, contact contact@merkoba.com.

Made by Merkoba, 2026.

"""Main window and controller.

App owns the settings, one RepoState per registered repo (with its card),
the diff pane, and the polling loop that keeps statuses fresh. Repository
actions live in actions.RepoActions.
"""

from __future__ import annotations

import signal
import sys
import time
import tkinter as tk
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from gitesh import git, sound
from gitesh.actions import RepoActions
from gitesh.activity import MAX_COMMITS, Action, ActivityCache, RepoFeed, activity_key
from gitesh.config import CONFIG_DIR, RepoEntry, Settings, load_settings
from gitesh.discards import DiscardStore
from gitesh.git import FileChange, GitError, RepoStatus
from gitesh.github import GhError
from gitesh.history import CommitHistory
from gitesh.info import APP_ID, APP_NAME, HOMEPAGE, ICON_PATH
from gitesh.navigation import next_after_removed, step_file
from gitesh.removed_repos import RemovedRepos
from gitesh.suggest import MessageCommandError
from gitesh.tasks import TaskRunner
from gitesh.theme import Colors, Fonts, setup_styles
from gitesh.widgets.about_dialog import AboutDialog
from gitesh.widgets.common import Tooltip, setup_select_all_key
from gitesh.widgets.diff_pane import DiffPane, DiffTarget
from gitesh.widgets.diff_view import FILE_NAV_KEYS, NAV_KEYS
from gitesh.widgets.dialogs import show_error
from gitesh.widgets.menus import MenuItem, popup_at_pointer, popup_menu
from gitesh.widgets.repo_card import MAX_FILES_SHOWN, RepoCard, is_repo_clean
from gitesh.widgets.settings_window import SettingsWindow
from gitesh.widgets.sidebar import Sidebar
from gitesh.widgets.toast import ToastManager
from gitesh.widgets.wheel import install_wheel_router
from gitesh.window_state import (
    DEFAULT_SIDEBAR_WIDTH,
    load_window_state,
    parse_geometry,
    save_window_state,
    update_collapsed,
)

# Minimum seconds between polls triggered by the window gaining focus.
FOCUS_POLL_GAP = 1.0

# Milliseconds without moves/resizes before the window layout is saved.
WINDOW_SAVE_DELAY = 1000

# Repositories whose status is checked at the same time during a poll.
POLL_WORKERS = 6


@dataclass
class RepoState:
    """Runtime state of a registered repository."""

    entry: RepoEntry
    card: RepoCard
    status: RepoStatus | None = None
    busy: bool = False

    # Bumped when an operation starts, so status checks begun before it are dropped.
    generation: int = 0


class App:
    """The Gitesh application. Also implements the RepoCard handler protocol."""

    def __init__(self) -> None:
        self.root = tk.Tk(className=APP_ID)
        self.root.title(APP_NAME)
        self.icon = self.load_icon()
        self.root.minsize(900, 520)
        self.window_state = load_window_state()

        # Window decoration size (title bar, borders), measured after mapping. See restore_window().
        self.frame_offset = (0, 0)
        self.window_save_job: str | None = None

        self.restore_window()
        setup_styles(self.root)
        setup_select_all_key(self.root)
        self.root.configure(bg=Colors.bg)
        self.fonts = Fonts(self.root)
        self.settings, settings_error = load_settings()
        self.apply_fonts()
        Tooltip.delay_ms = round(self.settings.tooltip_delay * 1000)

        self.runner = TaskRunner(
            self.root, lambda exc: self.show_error("Something went wrong", exc)
        )

        self.toasts = ToastManager(self.root)
        self.discards = DiscardStore(self.settings.discard_history)
        self.commit_history = CommitHistory()
        self.removed_repos = RemovedRepos()
        self.actions = RepoActions(self)
        self.repos: dict[str, RepoState] = {}
        self.activity_cache = ActivityCache()
        self.poll_job: str | None = None
        self.poll_pool = ThreadPoolExecutor(POLL_WORKERS, thread_name_prefix="poll")
        self.poll_running = False
        self.poll_again = False
        self.last_poll = 0.0

        # Until the first status check is done: it shows the first changed file (see show_first_file).
        self.first_poll = True

        self.build_layout()
        install_wheel_router(self.root)
        self.sync_repos()
        self.root.bind("<FocusIn>", self.on_focus_in, add="+")
        self.root.bind("<FocusOut>", self.on_focus_out, add="+")

        # Any click outside an input takes the focus away from a commit message box
        # (buttons are labels and wouldn't take it themselves).
        self.root.bind_all("<ButtonPress-1>", self.on_any_click, add="+")

        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<Configure>", self.on_configure, add="+")

        # Main window only (dialogs are other toplevels). The diff text handles the
        # keys itself and stops them before they get here.
        for key, step in NAV_KEYS.items():
            self.root.bind(key, self.make_nav_handler(self.diff_pane.navigate, step))

        for key, step in FILE_NAV_KEYS.items():
            self.root.bind(
                key, self.make_nav_handler(self.diff_pane.navigate_file, step)
            )

        self.root.bind("<Control-f>", lambda _event: self.diff_pane.open_find())
        self.root.bind("<F3>", lambda _event: self.diff_pane.find_again(False))
        self.root.bind("<Shift-F3>", lambda _event: self.diff_pane.find_again(True))
        self.root.bind("<F11>", self.toggle_fullscreen)

        if settings_error:
            message = f"{settings_error}\n\nThe defaults are used until the file is fixed (⚙ Settings)."

            self.root.after(
                300, lambda: self.show_error("The settings file has errors", message)
            )

        self.root.after(50, lambda: self.poll(force=True))

    def build_layout(self) -> None:
        self.paned = tk.PanedWindow(
            self.root,
            orient="horizontal",
            sashwidth=5,
            bg=Colors.sash,
            bd=0,
            sashrelief="flat",
            opaqueresize=True,
            showhandle=False,
        )

        self.paned.pack(fill="both", expand=True)
        self.paned.bind("<Double-Button-1>", self.on_sash_double_click)

        self.sidebar = Sidebar(
            self.paned,
            on_add=self.actions.add_repo,
            on_refresh_all=self.poll_now,
            on_settings=self.open_settings,
            on_app_menu=self.open_app_menu,
            on_move=self.actions.move_repo,
        )

        self.diff_pane = DiffPane(
            self.paned,
            self.runner,
            on_open=self.actions.open_file,
            on_navigate_file=self.navigate_file,
            on_activity=self.on_activity,
            on_activity_shown=self.refresh_activity,
            on_home=self.show_activity,
            on_wrap_change=self.on_wrap_change,
            on_open_link=self.actions.open_url,
            wrap=self.window_state.wrap,
        )

        self.paned.add(
            self.sidebar,
            minsize=320,
            width=self.window_state.sidebar_width,
            stretch="never",
        )

        self.paned.add(self.diff_pane, minsize=420, stretch="always")
        self.diff_pane.apply_settings(self.settings)

    def on_sash_double_click(self, event: tk.Event[tk.Misc]) -> None:
        """Reset the sidebar to its default width when the sash is double-clicked.

        The new width is saved by on_configure, like after a drag.
        """

        # The panes cover the rest of the paned window, but check it's the sash anyway.
        if "sash" not in str(self.paned.identify(event.x, event.y)):
            return

        self.paned.sash_place(0, DEFAULT_SIDEBAR_WIDTH, 0)

    def load_icon(self) -> tk.PhotoImage | None:
        """Set the window icon (also used by dialogs). Returns the image to keep it alive."""
        try:
            icon = tk.PhotoImage(file=str(ICON_PATH))
        except tk.TclError:
            return None

        self.root.iconphoto(True, icon)
        return icon

    def run(self) -> None:
        """Run the main loop until the window closes or Ctrl+C is pressed."""

        # Python only runs signal handlers between bytecodes, which happens often
        # enough here because TaskRunner.pump() wakes up every few milliseconds.
        # Destroying the root window ends the main loop, like closing the window.
        signal.signal(signal.SIGINT, lambda _signum, _frame: self.quit())

        self.root.mainloop()

    def quit(self) -> None:
        """Remember the window layout, then close the window (ending the main loop)."""

        if self.window_save_job is not None:
            self.root.after_cancel(self.window_save_job)

        self.save_window()
        self.discards.close()
        self.poll_pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    # ----- Window size and position -----

    def restore_window(self) -> None:
        """Apply the remembered size, position and maximized state.

        The position is dropped when it would put the window off screen
        (e.g. a monitor that is no longer connected), letting the WM place it.
        """
        state = self.window_state
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(state.width, screen_width)
        height = min(state.height, screen_height)
        geometry = f"{width}x{height}"

        if state.x is not None and state.y is not None:
            on_screen = (
                0 <= state.x <= screen_width - 100
                and 0 <= state.y <= screen_height - 100
            )

            if on_screen:
                geometry += f"+{state.x}+{state.y}"

                self.root.bind(
                    "<Map>",
                    lambda event: self.on_first_map(event, state.x, state.y),
                    add="+",
                )

        self.root.geometry(geometry)

        if state.maximized:
            self.set_maximized(True)

    def on_first_map(
        self, event: tk.Event[tk.Misc], x: int | None, y: int | None
    ) -> None:
        """Measure the decoration size once the WM has placed the window.

        Tk positions the window by its frame (decorations included) but reports
        the position of its inside, so a saved position would move down by the
        title bar height on every start. The offset between the requested frame
        position and the actual inside position is subtracted when saving.
        """
        if event.widget is not self.root or x is None or y is None:
            return

        self.root.unbind("<Map>")

        def measure() -> None:
            dx = self.root.winfo_rootx() - x
            dy = self.root.winfo_rooty() - y

            # Anything else means the WM moved the window on its own.
            if 0 <= dx <= 100 and 0 <= dy <= 200:
                self.frame_offset = (dx, dy)

        self.root.after(200, measure)

    def is_maximized(self) -> bool:
        # X11 exposes maximizing as the -zoomed attribute; Windows and macOS as the "zoomed" state.
        try:
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                return bool(self.root.attributes("-zoomed"))

            return self.root.state() == "zoomed"
        except tk.TclError:
            return False

    def set_maximized(self, maximized: bool) -> None:
        try:
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                self.root.attributes("-zoomed", maximized)
            elif maximized:
                self.root.state("zoomed")
        except tk.TclError:
            pass

    def toggle_fullscreen(self, _event: object = None) -> str:
        """Switch the main window in or out of fullscreen (F11)."""
        try:
            self.root.attributes("-fullscreen", not self.is_fullscreen())
        except tk.TclError:
            pass

        return "break"

    def is_fullscreen(self) -> bool:
        try:
            return bool(self.root.attributes("-fullscreen"))
        except tk.TclError:
            return False

    def on_configure(self, event: tk.Event[tk.Misc]) -> None:
        """Schedule a layout save after the window or the sidebar is moved or resized.

        <Configure> fires continuously while dragging, so the save is debounced:
        each event pushes it back, and it runs once things settle.
        """

        # The root binding also gets the events of every child widget. The sidebar's
        # own events cover dragging the sash.
        if event.widget is not self.root and event.widget is not self.sidebar:
            return

        if self.window_save_job is not None:
            self.root.after_cancel(self.window_save_job)

        self.window_save_job = self.root.after(WINDOW_SAVE_DELAY, self.save_window)

    def save_window(self) -> None:
        """Store the current layout, skipping the write when nothing changed.

        While maximized, the last normal size and position are kept. Nothing is
        saved while fullscreen, so the screen-sized window isn't remembered.
        """
        self.window_save_job = None

        if self.is_fullscreen():
            return

        old = self.window_state
        maximized = self.is_maximized()
        sidebar_width = self.paned.sash_coord(0)[0]

        state = replace(old, maximized=maximized, sidebar_width=sidebar_width)
        parsed = None if maximized else parse_geometry(self.root.geometry())

        if parsed is not None:
            width, height, x, y = parsed
            dx, dy = self.frame_offset
            state.width, state.height, state.x, state.y = width, height, x - dx, y - dy

        if state != old:
            self.window_state = state
            save_window_state(state)

    # ----- Settings -----

    def apply_fonts(self) -> None:
        settings = self.settings

        self.fonts.apply(
            settings.ui_font_family,
            settings.ui_font_size,
            settings.diff_font_family,
            settings.diff_font_size,
        )

    def apply_settings(self, settings: Settings) -> None:
        """Use new settings everywhere (called after saving the settings file)."""
        self.removed_repos.update(self.settings.repos, settings.repos)
        self.settings = settings
        self.apply_fonts()
        Tooltip.delay_ms = round(settings.tooltip_delay * 1000)
        self.discards.limit = settings.discard_history
        self.diff_pane.apply_settings(settings)
        self.sync_repos()
        self.poll_now()

    def open_settings(self) -> None:
        SettingsWindow(
            self.root, on_saved=self.apply_settings, removed=self.removed_repos
        ).show_settings()

    # ----- App menu (the app name at the top left) -----

    def open_app_menu(self, anchor: tk.Widget) -> None:
        """Show the general menu under the app name."""
        cards = [state.card for state in self.repos.values()]

        items = [
            MenuItem(f"About {APP_NAME}…", self.show_about),
            MenuItem(separator=True),
            MenuItem(
                "Expand all",
                lambda: self.set_all_collapsed(False),
                enabled=any(card.collapsed for card in cards),
            ),
            MenuItem(
                "Collapse all",
                lambda: self.set_all_collapsed(True),
                enabled=any(not card.collapsed for card in cards),
            ),
            MenuItem(
                "Collapse clean",
                self.collapse_clean,
                enabled=any(
                    not state.card.collapsed and is_repo_clean(state.status)
                    for state in self.repos.values()
                ),
            ),
            MenuItem(separator=True),
            MenuItem("Recent activity", self.show_activity),
            MenuItem("Open settings folder", self.open_settings_folder),
            MenuItem(separator=True),
            MenuItem("Quit", self.quit),
        ]

        popup_menu(anchor, items, align="left")

    def set_all_collapsed(self, collapsed: bool) -> None:
        """Collapse or expand every repo card."""
        for state in self.repos.values():
            state.card.set_collapsed(collapsed)

        self.remember_collapsed(dict.fromkeys(self.repos, collapsed))

    def collapse_clean(self) -> None:
        """Collapse every repo card that has no changes, no unpushed/incoming commits, and no error."""
        changes: dict[str, bool] = {}

        for path, state in self.repos.items():
            if is_repo_clean(state.status):
                state.card.set_collapsed(True)
                changes[path] = True

        if changes:
            self.remember_collapsed(changes)

    def on_collapse(self, repo_path: str, collapsed: bool) -> None:
        self.remember_collapsed({repo_path: collapsed})

    def on_wrap_change(self, wrap: bool) -> None:
        """Store the diff view's line-wrapping state in window.json right away."""
        state = replace(self.window_state, wrap=wrap)

        if state != self.window_state:
            self.window_state = state
            save_window_state(state)

    def remember_collapsed(self, changes: dict[str, bool]) -> None:
        """Store which cards are collapsed ({repo path: collapsed}) in window.json right away."""
        collapsed = update_collapsed(self.window_state.collapsed, changes)
        state = replace(self.window_state, collapsed=collapsed)

        if state != self.window_state:
            self.window_state = state
            save_window_state(state)

    def show_about(self) -> None:
        AboutDialog(
            self.root,
            on_homepage=lambda: self.actions.open_url(HOMEPAGE, str(Path.home())),
        ).show()

    def open_settings_folder(self) -> None:
        """Open the folder of settings.toml in the file manager."""
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        self.actions.open_folder(str(CONFIG_DIR))

    def sync_repos(self) -> None:
        """Create, update, reorder and destroy cards to match settings.repos."""
        wanted = {entry.path: entry for entry in self.settings.repos}
        removed: list[str] = []

        for path in list(self.repos):
            if path in wanted:
                continue

            self.repos.pop(path).card.destroy()
            removed.append(path)

            if (
                self.diff_pane.target is not None
                and self.diff_pane.target.repo_path == path
            ):
                self.diff_pane.clear()

        # Forget whether removed repos were collapsed, so adding one back shows it expanded.
        # Only repos whose card was just destroyed are forgotten: at startup there are no
        # cards yet, and apply_settings() only runs after a valid save, so a settings file
        # with errors (no repos loaded) never wipes the collapsed states.
        self.remember_collapsed(dict.fromkeys(removed, False))

        for entry in self.settings.repos:
            state = self.repos.get(entry.path)

            if state is None:
                card = RepoCard(self.sidebar.container, entry, self)
                card.set_collapsed(entry.path in self.window_state.collapsed)
                self.repos[entry.path] = RepoState(entry, card)
            else:
                state.entry = entry
                state.card.set_entry(entry)

        cards = [self.repos[entry.path].card for entry in self.settings.repos]
        suggest = bool(self.settings.message_command.strip())

        for card in cards:
            card.set_suggest_visible(suggest)
            card.set_filter_enabled(self.settings.file_filter)

        self.sidebar.show_cards(cards)

        # Drop removed repos from the overview (added ones show after their first check).
        self.refresh_activity()

    # ----- Polling -----

    def should_poll(self) -> bool:
        """Poll only while the window is focused, unless configured otherwise."""
        return self.settings.poll_when_unfocused or self.is_focused()

    def is_focused(self) -> bool:
        """Whether the window (or one of its dialogs) has the focus and isn't minimized."""
        try:
            if self.root.state() == "iconic":
                return False

            return self.root.focus_displayof() is not None
        except (tk.TclError, KeyError):
            return True

    def schedule_poll(self, delay_ms: int) -> None:
        if self.poll_job is not None:
            self.root.after_cancel(self.poll_job)

        self.poll_job = self.root.after(delay_ms, self.poll)

    def poll_delay(self) -> int:
        return int(self.settings.poll_interval * 1000)

    def poll(self, force: bool = False) -> None:
        """Check the status of every idle repo in one background task."""
        self.poll_job = None

        if self.poll_running:
            self.poll_again = self.poll_again or force
            return

        if not force and not self.should_poll():
            self.schedule_poll(self.poll_delay())
            return

        generations = {
            path: state.generation
            for path, state in self.repos.items()
            if not state.busy
        }

        self.poll_running = True
        self.last_poll = time.monotonic()

        # Each repo in its own pool thread, so one slow repo doesn't hold up the others.
        def work() -> dict[str, RepoStatus]:
            paths = list(generations)

            return dict(
                zip(paths, self.poll_pool.map(git.get_status, paths), strict=True)
            )

        def finish() -> None:
            self.poll_running = False

            if self.poll_again:
                self.poll_again = False
                self.poll(force=True)
            else:
                self.schedule_poll(self.poll_delay())

        def done(results: dict[str, RepoStatus]) -> None:
            # finish() must run even if applying a status fails, or polling would stop for good.
            try:
                for path, status in results.items():
                    self.apply_status(
                        path, status, generations[path], refresh_overview=False
                    )

                # Once for the whole poll, not once per repo.
                if self.first_poll:
                    self.first_poll = False
                    self.show_first_file()
                else:
                    self.refresh_activity()
            finally:
                finish()

        def failed(exc: Exception) -> None:
            sys.stderr.write(f"gitesh: status poll failed: {exc}\n")
            finish()

        self.runner.run(work, done, failed)

    def show_first_file(self) -> None:
        """At startup, show the first changed file instead of an empty diff pane.

        Skipped if the user already picked a file while the first check ran.
        """
        if self.diff_pane.target is None and not self.navigate_file(1):
            self.refresh_activity()

    def poll_now(self) -> None:
        if self.poll_job is not None:
            self.root.after_cancel(self.poll_job)
            self.poll_job = None

        self.poll(force=True)

    def on_focus_in(self, _event: tk.Event[tk.Misc]) -> None:
        # Coming back to the window: refresh right away (throttled).
        if time.monotonic() - self.last_poll > FOCUS_POLL_GAP:
            self.poll_now()

    def on_focus_out(self, _event: tk.Event[tk.Misc]) -> None:
        # Checked once the focus has settled: it may only be moving inside the app.
        self.root.after_idle(self.release_empty_messages)

    def release_empty_messages(self) -> None:
        """When the app loses the focus, unfocus empty message boxes.

        Otherwise Tk gives the focus back to the box when the window is focused
        again, and its cursor blinks for nothing. A box with a draft keeps it.
        """
        try:
            if self.root.focus_get() is not None:
                return
        except (KeyError, tk.TclError):
            # focus_get() fails on some Tk-internal windows (menus): the app still has the focus.
            return

        for state in self.repos.values():
            if not state.card.message.value():
                state.card.release_message()

    def on_any_click(self, event: tk.Event[tk.Misc]) -> None:
        """Unfocus the commit message boxes when something else is clicked."""
        widget = event.widget

        # Menu entries report a string, inputs keep the focus they just took.
        if not isinstance(widget, tk.Misc) or isinstance(widget, tk.Entry):
            return

        if widget.winfo_toplevel() is not self.root:
            return

        for state in self.repos.values():
            state.card.release_message()

    def refresh_repo(self, path: str) -> None:
        """Refresh a single repository now."""
        state = self.repos.get(path)

        if state is None:
            return

        generation = state.generation

        self.runner.run(
            lambda: git.get_status(path),
            lambda status: self.apply_status(path, status, generation),
        )

    def apply_status(
        self,
        path: str,
        status: RepoStatus,
        generation: int,
        refresh_overview: bool = True,
    ) -> None:
        """Show a status on its card and refresh the diff pane if its file changed.

        generation is the repo's generation when the check started. If an
        operation ran since then, the status may predate it and is dropped
        (the operation's own refresh brings the right one). refresh_overview=False
        leaves the overview to the caller (a poll refreshes it once for every repo).
        """
        state = self.repos.get(path)

        if state is None or state.busy or state.generation != generation:
            return

        previous_files = (
            [item.path for item in state.status.files[:MAX_FILES_SHOWN]]
            if state.status
            else []
        )

        state.status = status
        state.card.update_status(status)
        target = self.diff_pane.target

        if target is not None and target.repo_path == path and not status.error:
            change = status.find(target.path)

            # The working copy shown isn't a change anymore (discarded, committed, reverted):
            # step to the next remaining file of this repo, or go back to the overview.
            if (
                change is None
                and target.change is not None
                and self.diff_pane.position == 0
            ):
                remaining = status.files[:MAX_FILES_SHOWN]

                next_index = (
                    None
                    if state.card.collapsed
                    else next_after_removed(
                        previous_files,
                        [item.path for item in remaining],
                        target.path,
                    )
                )

                if next_index is not None:
                    self.on_select_file(path, remaining[next_index], focus=False)
                else:
                    self.show_activity()
            else:
                self.diff_pane.notify_change(change, status.has_head)
        elif target is None and refresh_overview:
            self.refresh_activity()

    # ----- Background repo operations -----

    def run_repo_task[T](
        self,
        path: str,
        busy_text: str,
        work: Callable[[], T],
        on_done: Callable[[T], None] | None = None,
        error_title: str = "Git error",
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Run a repo operation in the background with the card in a busy state.

        Only one operation per repo runs at a time. The repo is refreshed when
        the operation ends, whether it succeeded or not. on_error runs before
        the error dialog, which blocks until it's closed. on_done is skipped if
        the repo was removed from the list meanwhile.
        """
        state = self.repos.get(path)

        if state is None or state.busy:
            return

        state.busy = True
        state.generation += 1
        state.card.set_busy(busy_text)

        # The repo can be removed from the list while the operation runs. Its card is
        # gone then, so the success follow-up (toasts, confirms, card updates) is
        # skipped. Errors are still reported.
        def still_listed() -> bool:
            return self.repos.get(path) is state

        def finish() -> None:
            if still_listed():
                state.busy = False
                state.card.set_busy(None)
                self.refresh_repo(path)

        def done(result: T) -> None:
            finish()

            if on_done is not None and still_listed():
                on_done(result)

        def failed(exc: Exception) -> None:
            finish()

            if on_error is not None:
                on_error(exc)

            self.show_error(error_title, exc)

        self.runner.run(work, done, failed)

    def show_error(self, title: str, error: Exception | str) -> None:
        """Error dialog. Git errors show the command and git's output."""
        if isinstance(error, (GitError, GhError, MessageCommandError)):
            show_error(self.root, title, f"{error.command()} failed.", error.output)
        else:
            show_error(self.root, title, str(error))

    # ----- RepoCard handler protocol -----

    def on_commit(self, repo_path: str, message: str, push: bool = False) -> None:
        self.actions.commit(repo_path, message, push)

    def message_history(self, repo_path: str) -> list[str]:
        return self.commit_history.get(repo_path, self.settings.default_commit_message)

    def on_suggest_message(self, repo_path: str) -> None:
        self.actions.suggest_message(repo_path)

    def on_push(self, repo_path: str) -> None:
        self.actions.push(repo_path)

    def on_tag(self, repo_path: str) -> None:
        self.actions.tag(repo_path)

    def on_branches(self, repo_path: str, select: str | None = None) -> None:
        self.actions.branches(repo_path, select)

    def on_refresh(self, repo_path: str) -> None:
        self.refresh_repo(repo_path)

    def on_menu(self, repo_path: str, anchor: tk.Widget) -> None:
        popup_menu(anchor, self.actions.menu_items(repo_path))

    def on_file_menu(
        self,
        repo_path: str,
        change: FileChange,
        anchor: tk.Widget,
        event: tk.Event[tk.Misc],
    ) -> None:
        popup_at_pointer(anchor, self.actions.file_menu_items(repo_path, change), event)

    def on_discard_file(self, repo_path: str, change: FileChange) -> None:
        self.actions.discard_file(repo_path, change)

    def on_discard_all(self, repo_path: str) -> None:
        self.actions.discard_all(repo_path)

    def on_select_file(
        self, repo_path: str, change: FileChange, focus: bool = True
    ) -> None:
        """Show a file in the diff pane and highlight it in its card."""
        state = self.repos.get(repo_path)

        if state is None:
            return

        has_head = state.status.has_head if state.status else True

        # Take the focus away from a message box, so Up/Down move through the changes.
        if focus:
            self.diff_pane.focus_set()

        self.diff_pane.show_file(
            DiffTarget(repo_path, state.entry.name, change.path, change, has_head)
        )

        for other in self.repos.values():
            other.card.set_selected(change.path if other is state else None)

    def show_commit_file(self, repo_path: str, path: str, commit: str) -> None:
        """Show a file in the diff pane as a commit changed it (from "Unpushed commits")."""
        state = self.repos.get(repo_path)

        if state is None:
            return

        status = state.status
        change = status.find(path) if status else None
        has_head = status.has_head if status else True
        self.diff_pane.focus_set()

        self.diff_pane.show_commit_file(
            DiffTarget(repo_path, state.entry.name, path, change, has_head), commit
        )

        for other in self.repos.values():
            other.card.set_selected(path if other is state else None)

    def show_readme(self, repo_path: str, path: str) -> None:
        """Show a repo's README in the diff pane, rendered (from ⋯ → View README)."""
        state = self.repos.get(repo_path)

        if state is None:
            return

        status = state.status
        change = status.find(path) if status else None
        has_head = status.has_head if status else True
        self.diff_pane.focus_set()

        self.diff_pane.show_file(
            DiffTarget(repo_path, state.entry.name, path, change, has_head),
            mode="preview",
        )

        for other in self.repos.values():
            other.card.set_selected(path if other is state else None)

    # ----- Recent activity overview -----

    def show_activity(self) -> None:
        """Close the file shown and go back to the recent activity overview.

        When the overview is already shown, close its opened commits instead.
        """

        if self.diff_pane.showing_activity():
            self.diff_pane.activity.collapse_all()
            return

        for state in self.repos.values():
            state.card.set_selected(None)

        self.diff_pane.clear()

    def refresh_activity(self) -> None:
        """Fill the overview, fetching the activity of repos that changed since last time.

        Called when the overview shows and on every status update while it's
        shown. Waits for the first poll, which may open a file instead.
        """

        if self.first_poll or not self.diff_pane.showing_activity():
            return

        days = self.settings.activity_days
        today = date.today()

        keys = {
            path: activity_key(state.status, state.generation, days, today)
            for path, state in self.repos.items()
            if state.status is not None and not state.status.error
        }

        since = int(time.time()) - days * 86400

        for path in self.activity_cache.start(keys):
            key = keys[path]

            def work(path: str = path) -> git.RepoActivity:
                return git.recent_activity(path, since, MAX_COMMITS)

            def done(
                activity: git.RepoActivity, path: str = path, key: object = key
            ) -> None:
                self.activity_cache.store(path, key, activity)
                self.render_activity()

            def failed(exc: Exception, path: str = path, key: object = key) -> None:
                self.activity_cache.store(path, key, None, str(exc))
                self.render_activity()

            self.runner.run(work, done, failed)

        self.render_activity()

    def render_activity(self) -> None:
        """Hand the cached activity of every repo (in sidebar order) to the overview."""
        if not self.diff_pane.showing_activity():
            return

        feeds: list[RepoFeed] = []

        for entry in self.settings.repos:
            state = self.repos.get(entry.path)
            cached = self.activity_cache.get(entry.path)

            if state is None or cached is None:
                continue

            ahead = state.status.ahead if state.status else 0

            feeds.append(
                RepoFeed(entry.path, entry.name, cached.activity, ahead, cached.error)
            )

        self.diff_pane.activity.set_feeds(
            feeds, self.settings.activity_days, self.activity_cache.loading()
        )

    def on_activity(self, action: Action) -> None:
        """A click in the overview: a file at a commit, or a repo's unpushed commits."""
        if action.kind == "file":
            self.show_commit_file(action.repo_path, action.path, action.sha)
        elif action.kind == "unpushed":
            self.actions.show_unpushed(action.repo_path)

    def make_nav_handler(
        self, callback: Callable[[int], None], step: int
    ) -> Callable[[tk.Event[tk.Misc]], None]:
        """Up/Down/Left/Right handler outside the diff text: step through changes or files."""

        def handler(event: tk.Event[tk.Misc]) -> None:
            # In inputs (message box, find bar) the arrows keep moving the cursor
            # (Up/Down in a message box already stop there, since they recall messages).
            if isinstance(event.widget, tk.Entry):
                return

            callback(step)

        return handler

    def navigate_file(self, step: int) -> bool:
        """Select the next (step 1) or previous (step -1) changed file of the shown file's repo.

        It wraps around within that repo instead of moving on to the next one
        (see navigation.step_file). Files of collapsed cards are skipped.
        Returns False when there is no file.
        """
        files: list[tuple[str, FileChange]] = []

        for entry in self.settings.repos:
            state = self.repos.get(entry.path)

            if state is None or state.status is None or state.card.collapsed:
                continue

            files.extend(
                (entry.path, change) for change in state.status.files[:MAX_FILES_SHOWN]
            )

        target = self.diff_pane.target
        keys = [(path, change.path) for path, change in files]
        current = (target.repo_path, target.path) if target else None
        picked = step_file(keys, current, step)

        if picked is None:
            return False

        index, wrapped = picked

        # Going past the repo's last file (or before its first) starts over: a soft sound tells the user.
        if wrapped and self.settings.wrap_sound:
            sound.play(sound.WRAP_SOUND)

        path, change = files[index]
        self.on_select_file(path, change)
        return True


def main() -> None:
    """Start Gitesh."""

    # Ctrl+C during startup (before the main loop installs its handler) exits quietly too.
    try:
        App().run()
    except KeyboardInterrupt:
        sys.exit(130)

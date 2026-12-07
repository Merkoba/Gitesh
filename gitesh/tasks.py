"""Background work: runs blocking calls in threads, delivers results on the Tk thread.

Tk is not thread-safe, so worker threads never touch widgets. They push
callbacks into a queue that the Tk main loop drains every few milliseconds.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from collections.abc import Callable
from functools import partial

PUMP_INTERVAL_MS = 30


class TaskRunner:
    """Runs work in daemon threads and calls on_done/on_error on the Tk thread."""

    def __init__(self, root: tk.Misc, on_error: Callable[[Exception], None]) -> None:
        self.root = root
        self.on_error = on_error
        self.pending: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self.pump()

    def run[T](
        self,
        work: Callable[[], T],
        on_done: Callable[[T], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Run work in a thread. Exactly one of the callbacks is called afterwards."""
        error_handler = on_error or self.on_error

        def worker() -> None:
            try:
                result = work()
            except Exception as exc:  # every failure is reported to the UI
                self.pending.put(partial(error_handler, exc))
                return

            if on_done is not None:
                self.pending.put(partial(on_done, result))

        threading.Thread(target=worker, daemon=True).start()

    def pump(self) -> None:
        """Reschedule, then run the callbacks queued by worker threads.

        Rescheduling first matters: a callback can open a modal dialog, which
        runs a nested event loop until it's closed. Without a pending pump,
        every other result (polls, diff loads) would wait for that dialog.
        """
        self.root.after(PUMP_INTERVAL_MS, self.pump)

        while True:
            try:
                callback = self.pending.get_nowait()
            except queue.Empty:
                break

            try:
                callback()
            except Exception:  # keep the loop alive no matter what
                traceback.print_exc()

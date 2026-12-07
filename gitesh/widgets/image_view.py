"""Image previews in the diff pane: one or two images side by side, fitted to the pane.

The images arrive decoded (gitesh/images.py). This widget scales them to the
space it has (again on every resize), puts transparent ones on a checkerboard,
and plays animations with after().
"""

from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageTk

from gitesh.images import ImageVersion, checkerboard, fit_size, image_caption
from gitesh.theme import FONT_UI, FONT_UI_SMALL, Colors

# Space around the images, and between the image and its caption.
PADDING = 16
CAPTION_GAP = 8

# Side of a checkerboard square behind transparent images.
CHECKER_CELL = 8

# Wait this long after the last resize before scaling the images again.
RESIZE_DELAY_MS = 80


class ImagePanel(tk.Frame):
    """One image with its caption below. fit() scales it to a box."""

    def __init__(self, master: tk.Misc, version: ImageVersion) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.version = version
        self.fitted_size: tuple[int, int] | None = None

        # Scaled frames as Tk images, by frame index (Tk shows nothing once they're collected).
        self.photos: dict[int, ImageTk.PhotoImage] = {}

        self.frame_index = 0
        self.job: str | None = None
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.picture = tk.Label(
            self,
            bg=Colors.diff_bg,
            fg=Colors.text_dim,
            font=FONT_UI,
            bd=0,
            justify="center",
            text=version.error or "",
        )

        self.picture.grid(row=0, column=0)

        self.caption = tk.Label(
            self,
            text=image_caption(version),
            bg=Colors.diff_bg,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
        )

        self.caption.grid(row=1, column=0, pady=(CAPTION_GAP, 0))

    def caption_height(self) -> int:
        return self.caption.winfo_reqheight() + CAPTION_GAP

    def fit(self, max_width: int, max_height: int) -> None:
        """Scale the image to fit the box (only shrinks), and start playing if animated."""
        frames = self.version.frames

        if not frames:
            return

        first = frames[0]
        size = fit_size(first.width, first.height, max_width, max_height)

        if size == self.fitted_size:
            return

        self.fitted_size = size
        self.photos.clear()
        self.show_frame(self.frame_index)

    def photo(self, index: int) -> ImageTk.PhotoImage:
        """Tk image of a frame at the current size (made the first time it's needed)."""
        photo = self.photos.get(index)

        if photo is not None:
            return photo

        size = self.fitted_size or (1, 1)
        image = self.version.frames[index]

        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)

        if self.version.transparent:
            board = checkerboard(
                size, CHECKER_CELL, Colors.checker_light, Colors.checker_dark
            )

            image = Image.alpha_composite(board, image)

        photo = ImageTk.PhotoImage(image)
        self.photos[index] = photo
        return photo

    def show_frame(self, index: int) -> None:
        """Show a frame, then schedule the next one for animations."""
        self.stop()
        self.frame_index = index
        self.picture.configure(image=self.photo(index))
        count = len(self.version.frames)

        if count > 1:
            self.job = self.after(
                self.version.durations[index], self.show_frame, (index + 1) % count
            )

    def stop(self) -> None:
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def destroy(self) -> None:
        self.stop()
        super().destroy()


class ImageView(tk.Frame):
    """The images of a document, side by side, refitted when the pane is resized."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.panels: list[ImagePanel] = []
        self.resize_job: str | None = None
        self.bind("<Configure>", self.on_configure)

    def show(self, versions: list[ImageVersion]) -> None:
        """Replace the images shown."""
        self.clear()

        for column, version in enumerate(versions):
            panel = ImagePanel(self, version)
            panel.grid(row=0, column=column, sticky="nsew", padx=PADDING, pady=PADDING)
            self.grid_columnconfigure(column, weight=1, uniform="images")
            self.panels.append(panel)

        self.grid_rowconfigure(0, weight=1)
        self.layout()

    def clear(self) -> None:
        """Remove the images (stops animations)."""
        for column, panel in enumerate(self.panels):
            panel.destroy()
            self.grid_columnconfigure(column, weight=0, uniform="")

        self.panels = []

    def on_configure(self, _event: tk.Event[tk.Misc]) -> None:
        if self.resize_job is not None:
            self.after_cancel(self.resize_job)

        self.resize_job = self.after(RESIZE_DELAY_MS, self.layout)

    def layout(self) -> None:
        """Fit every image to its share of the pane's width and to its height."""
        self.resize_job = None

        if not self.panels:
            return

        width = self.winfo_width()
        height = self.winfo_height()

        # Not mapped yet: the <Configure> that follows will fit them.
        if width <= 1 or height <= 1:
            return

        box_width = max(width // len(self.panels) - PADDING * 2, 1)

        for panel in self.panels:
            box_height = max(height - PADDING * 2 - panel.caption_height(), 1)
            panel.fit(box_width, box_height)

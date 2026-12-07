"""Images in the diff pane: decoding with Pillow and the sizing math.

Image files are shown as pictures instead of a "binary file" notice. Decoding
happens in the load thread (decode_image), the widget (widgets/image_view.py)
only scales the frames to the pane and turns them into Tk images.

Large images are shrunk while decoding (MAX_SIDE), so the Tk thread never has
to scale a huge photo, and animations keep a bounded number of frames.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from PIL import Image, ImageColor, ImageSequence

# File extensions shown as images (lowercase).
IMAGE_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".apng"}
)

# Images above this size are not decoded (much larger than max_file_kb, since photos are big).
MAX_IMAGE_BYTES = 50 * 1024 * 1024

# Longest side kept after decoding a still image, and an animation frame.
MAX_SIDE = 2048
MAX_FRAME_SIDE = 1024

# Frames of an animation beyond this are dropped.
MAX_FRAMES = 300

# Modes Pillow resizes well as they are. Shrinking those before converting to RGBA
# avoids a full-size RGBA copy (400 MB for a 100-megapixel photo).
RESIZE_FIRST_MODES = frozenset({"RGB", "RGBA", "L", "LA"})

# Browsers play frames that ask for 0-10 ms at this speed, so do the same.
DEFAULT_FRAME_MS = 100
MIN_FRAME_MS = 20


@dataclass
class ImageVersion:
    """One decoded version of an image file (Before / After), or why it couldn't be decoded.

    frames are RGBA, already shrunk to MAX_SIDE / MAX_FRAME_SIDE. width and
    height are the original size, for the caption.
    """

    label: str
    byte_size: int
    format: str = ""
    width: int = 0
    height: int = 0
    frames: list[Image.Image] = field(default_factory=list)
    durations: list[int] = field(default_factory=list)
    transparent: bool = False
    error: str | None = None


def is_image_path(path: str) -> bool:
    """Whether a file is shown as an image, judging by its extension."""
    return PurePosixPath(path).suffix.lower() in IMAGE_EXTENSIONS


def frame_duration(value: object) -> int:
    """Milliseconds a frame stays on screen, from its "duration" info (missing = None)."""
    if not isinstance(value, (int, float)) or value <= 10:
        return DEFAULT_FRAME_MS

    return max(int(value), MIN_FRAME_MS)


def has_transparency(image: Image.Image) -> bool:
    """Whether an RGBA image has any pixel that isn't fully opaque."""
    extrema = image.getchannel("A").getextrema()
    return isinstance(extrema[0], (int, float)) and extrema[0] < 255


def decode_image(data: bytes, label: str) -> ImageVersion:
    """Decode an image file's content. Errors end up in ImageVersion.error, never raised."""
    version = ImageVersion(label=label, byte_size=len(data))

    if len(data) > MAX_IMAGE_BYTES:
        version.error = f"Too large to display ({format_bytes(len(data))})."
        return version

    try:
        with Image.open(io.BytesIO(data)) as image:
            version.format = image.format or ""
            version.width, version.height = image.size
            animated = getattr(image, "n_frames", 1) > 1
            side = MAX_FRAME_SIDE if animated else MAX_SIDE

            # JPEGs can be decoded at 1/2, 1/4 or 1/8 scale directly (a no-op for other formats).
            if not animated:
                image.draft(None, fit_size(image.width, image.height, side, side))

            for index, frame in enumerate(ImageSequence.Iterator(image)):
                if index >= MAX_FRAMES:
                    break

                version.frames.append(shrink_rgba(frame, side))
                version.durations.append(frame_duration(frame.info.get("duration")))

                if not animated:
                    break

    # Pillow raises many kinds of errors for broken files (OSError, SyntaxError,
    # ValueError, DecompressionBombError...): any of them means "can't show it".
    except Exception as exc:
        version.frames = []
        version.durations = []
        version.error = f"Could not read this image: {exc}"
        return version

    version.transparent = any(has_transparency(frame) for frame in version.frames)
    return version


def shrink_rgba(frame: Image.Image, side: int) -> Image.Image:
    """A new RGBA copy of a frame, shrunk to fit a side x side box.

    Palette and other modes are converted first, since they can't be resized smoothly.
    """
    size = fit_size(frame.width, frame.height, side, side)

    if frame.mode in RESIZE_FIRST_MODES and frame.size != size:
        frame = frame.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)

    rgba = frame.convert("RGBA")

    if rgba.size != size:
        rgba = rgba.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)

    return rgba


def fit_size(
    width: int, height: int, max_width: int, max_height: int
) -> tuple[int, int]:
    """Size of an image scaled down to fit a box, keeping its proportions (never enlarged)."""
    if width <= 0 or height <= 0:
        return (1, 1)

    scale = min(max_width / width, max_height / height, 1.0)
    return (max(round(width * scale), 1), max(round(height * scale), 1))


def format_bytes(size: int) -> str:
    """Human file size: 512 B, 12.3 KB, 4.5 MB."""
    if size < 1024:
        return f"{size} B"

    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"

    return f"{size / (1024 * 1024):.1f} MB"


def image_caption(version: ImageVersion) -> str:
    """Caption under an image: label, size in pixels, format, file size and frames."""
    parts = [version.label] if version.label else []

    if version.error is None:
        parts.append(f"{version.width} x {version.height}")

        if version.format:
            parts.append(version.format)

    parts.append(format_bytes(version.byte_size))

    if len(version.frames) > 1:
        parts.append(f"{len(version.frames)} frames")

    return "  ·  ".join(parts)


def checkerboard(
    size: tuple[int, int], cell: int, light: str, dark: str
) -> Image.Image:
    """An RGBA checkerboard, the usual background that makes transparency visible."""
    cols = -(-size[0] // cell)
    rows = -(-size[1] // cell)
    light_rgba = ImageColor.getrgb(light)
    dark_rgba = ImageColor.getrgb(dark)

    # One pixel per cell, then blown up: much faster than pasting every cell.
    small = Image.new("RGB", (cols, rows))
    small.putdata(
        [
            light_rgba if (x + y) % 2 == 0 else dark_rgba
            for y in range(rows)
            for x in range(cols)
        ]
    )

    board = small.resize((cols * cell, rows * cell), Image.Resampling.NEAREST)
    return board.crop((0, 0, size[0], size[1])).convert("RGBA")

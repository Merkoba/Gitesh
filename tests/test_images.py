"""Image decoding and sizing (gitesh/images.py) and image documents (gitesh/diff.py)."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from gitesh import git
from gitesh.diff import image_doc, load_commit_doc, load_working_doc
from gitesh.images import (
    MAX_SIDE,
    checkerboard,
    decode_image,
    fit_size,
    format_bytes,
    frame_duration,
    image_caption,
    is_image_path,
)
from tests.test_git import run


def encode(image: Image.Image, fmt: str, **options: object) -> bytes:
    """Bytes of an image saved in a format."""
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **options)
    return buffer.getvalue()


def png(width: int, height: int, color: tuple[int, ...] = (255, 0, 0, 255)) -> bytes:
    return encode(Image.new("RGBA", (width, height), color), "PNG")


def test_is_image_path() -> None:
    assert is_image_path("assets/icon.png")
    assert is_image_path("Photo.JPG")
    assert is_image_path("a/b.jpeg")
    assert is_image_path("anim.gif")
    assert not is_image_path("main.py")
    assert not is_image_path("png")


def test_fit_size_only_shrinks() -> None:
    assert fit_size(100, 50, 1000, 1000) == (100, 50)
    assert fit_size(1000, 500, 500, 500) == (500, 250)
    assert fit_size(500, 1000, 500, 500) == (250, 500)
    assert fit_size(1000, 10, 10, 10) == (10, 1)
    assert fit_size(0, 0, 10, 10) == (1, 1)


def test_decode_png() -> None:
    version = decode_image(png(30, 20), "After")
    assert version.error is None
    assert (version.width, version.height, version.format) == (30, 20, "PNG")
    assert len(version.frames) == 1
    assert version.frames[0].mode == "RGBA"
    assert not version.transparent


def test_decode_transparent_png() -> None:
    assert decode_image(png(4, 4, (0, 0, 0, 0)), "").transparent


def test_decode_jpeg_shrinks_large_images() -> None:
    data = encode(Image.new("RGB", (MAX_SIDE * 2, 100), "blue"), "JPEG")
    version = decode_image(data, "")
    assert version.error is None
    assert version.format == "JPEG"
    assert version.width == MAX_SIDE * 2
    assert version.frames[0].width == MAX_SIDE


def test_decode_large_png_keeps_its_look() -> None:
    """Shrunk before the RGBA conversion: same colors, original size in the caption."""
    data = encode(Image.new("RGB", (MAX_SIDE * 3, MAX_SIDE), (10, 200, 30)), "PNG")
    version = decode_image(data, "")
    assert (version.width, version.height) == (MAX_SIDE * 3, MAX_SIDE)
    frame = version.frames[0]
    assert frame.mode == "RGBA"
    assert frame.size == (MAX_SIDE, round(MAX_SIDE / 3))
    assert frame.getpixel((5, 5)) == (10, 200, 30, 255)
    assert not version.transparent


def test_decode_animated_gif() -> None:
    frames = [Image.new("RGB", (8, 8), color) for color in ("red", "green", "blue")]

    data = encode(
        frames[0],
        "GIF",
        save_all=True,
        append_images=frames[1:],
        duration=[50, 0, 200],
        loop=0,
    )

    version = decode_image(data, "")
    assert version.error is None
    assert len(version.frames) == 3

    # A 0 ms frame plays at the browsers' default speed.
    assert version.durations == [50, 100, 200]


def test_decode_broken_image() -> None:
    version = decode_image(b"not an image", "Before")
    assert version.error is not None
    assert version.frames == []
    assert image_caption(version) == "Before  ·  12 B"


def test_frame_duration() -> None:
    assert frame_duration(None) == 100
    assert frame_duration(10) == 100
    assert frame_duration(15) == 20
    assert frame_duration(80) == 80


def test_format_bytes() -> None:
    assert format_bytes(512) == "512 B"
    assert format_bytes(2048) == "2.0 KB"
    assert format_bytes(3 * 1024 * 1024) == "3.0 MB"


def test_image_caption() -> None:
    caption = image_caption(decode_image(png(30, 20), "After"))
    assert caption.startswith("After  ·  30 x 20  ·  PNG  ·  ")


def test_checkerboard() -> None:
    board = checkerboard((5, 3), 2, "#ffffff", "#000000")
    assert board.size == (5, 3)
    assert board.getpixel((0, 0)) == (255, 255, 255, 255)
    assert board.getpixel((2, 0)) == (0, 0, 0, 255)
    assert board.getpixel((2, 2)) == (255, 255, 255, 255)


def test_image_doc_versions() -> None:
    old = png(2, 2)
    new = png(3, 3)
    assert [v.label for v in image_doc(old, new).images] == ["Before", "After"]
    assert [v.label for v in image_doc(old, old).images] == [""]
    assert [v.label for v in image_doc(None, new).images] == [""]
    assert [v.label for v in image_doc(old, None).images] == ["Deleted"]
    assert image_doc(None, None).notice is not None


def test_image_docs_from_a_repo(tmp_path: Path) -> None:
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "pic.png").write_bytes(png(2, 2))
    run(tmp_path, "add", "pic.png")
    run(tmp_path, "commit", "-q", "-m", "First")
    (tmp_path / "pic.png").write_bytes(png(5, 4))
    repo = str(tmp_path)
    status = git.get_status(repo)
    change = status.files[0]
    doc = load_working_doc(repo, "pic.png", change, True, "full", 3, 1024)
    assert [(v.label, v.width) for v in doc.images] == [("Before", 2), ("After", 5)]

    entry = git.file_history(repo, "pic.png")[0]
    doc = load_commit_doc(repo, entry, "changes", 3, 1024)
    assert [(v.label, v.width) for v in doc.images] == [("", 2)]

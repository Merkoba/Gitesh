"""Short interface sounds, played through whichever audio player the desktop has."""

from __future__ import annotations

import functools
import shutil
import sys
from pathlib import Path

from gitesh.editor import launch

# Soft chime played when Prev/Next wraps around the changed files of a repo.
WRAP_SOUND = Path(__file__).parent / "assets" / "wrap.wav"

# Players tried in order: PipeWire, PulseAudio, plain ALSA, then macOS. Windows uses winsound.
PLAYERS = (["pw-play"], ["paplay"], ["aplay", "-q"], ["afplay"])


@functools.cache
def find_player() -> list[str] | None:
    """The first available audio player command, looked up once."""
    return next((command for command in PLAYERS if shutil.which(command[0])), None)


def play(path: Path) -> None:
    """Play a sound file without waiting. Does nothing if no player is installed."""
    if sys.platform == "win32":
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        return

    player = find_player()

    if player is None:
        return

    try:
        launch([*player, str(path)], str(Path.home()))
    except OSError:
        pass

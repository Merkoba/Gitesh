"""Short interface sounds, played through whichever audio player the desktop has."""

from __future__ import annotations

import functools
import shutil
from pathlib import Path

from gitesh.editor import launch

# Soft chime played when Prev/Next wraps around the list of changed files.
WRAP_SOUND = Path(__file__).parent / "assets" / "wrap.wav"

# Players tried in order: PipeWire, PulseAudio, then plain ALSA.
PLAYERS = (["pw-play"], ["paplay"], ["aplay", "-q"])


@functools.cache
def find_player() -> list[str] | None:
    """The first available audio player command, looked up once."""
    return next((command for command in PLAYERS if shutil.which(command[0])), None)


def play(path: Path) -> None:
    """Play a sound file without waiting. Does nothing if no player is installed."""
    player = find_player()

    if player is None:
        return

    try:
        launch([*player, str(path)], str(Path.home()))
    except OSError:
        pass

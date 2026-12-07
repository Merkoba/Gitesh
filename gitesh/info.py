"""Application name, version and icon."""

from pathlib import Path

# Display name used in the UI. APP_ID is the lowercase identifier (WM_CLASS, paths).
APP_NAME = "Gitesh"
APP_ID = "gitesh"
VERSION = "0.1.0"

# App icon, shipped inside the package so it works from source and from the nix build.
ICON_PATH = Path(__file__).parent / "assets" / "icon.png"

"""Application name, version, credits and icon."""

from pathlib import Path

# Display name used in the UI. APP_ID is the lowercase identifier (WM_CLASS, paths).
APP_NAME = "Gitesh"
APP_ID = "gitesh"
VERSION = "1.8.0"

# Shown in the About dialog (app menu).
DESCRIPTION = "A mouse-driven git overview for the repositories you work on."
AUTHOR = "Merkoba"
YEAR = "2026"
LICENSE_NAME = "GPLv3 or a commercial license"
CONTACT = "contact@merkoba.com"
HOMEPAGE = "https://github.com/merkoba/gitesh"

# App icon, shipped inside the package so it works from source and from the nix build.
ICON_PATH = Path(__file__).parent / "assets" / "icon.png"

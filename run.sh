#!/usr/bin/env bash
# Run Gitesh from the source tree.
# Uses the system Python when it has tkinter, platformdirs and pygments, otherwise the flake's dev shell.
cd "$(dirname "$(readlink -f "$0")")" || exit 1

if python3 -c "import sys, tkinter, platformdirs, pygments; sys.exit(sys.version_info < (3, 12))" 2>/dev/null; then
  exec python3 main.py "$@"
elif command -v nix >/dev/null 2>&1; then
  exec nix develop --command python3 main.py "$@"
else
  echo "Gitesh needs Python 3.12+ with tkinter, platformdirs and pygments (pip install -r requirements.txt), and git." >&2
  exit 1
fi

#!/usr/bin/env bash
# Run Gitesh from the source tree.
# Uses the system Python when it has tkinter, platformdirs, pygments and pillow,
# otherwise resolves the flake's Python and runs it in the current clean environment
# (so spawned terminals and editors don't inherit Gitesh's nix develop shell).
cd "$(dirname "$(readlink -f "$0")")" || exit 1

if python3 -c "import sys, tkinter, platformdirs, pygments, PIL; sys.exit(sys.version_info < (3, 12))" 2>/dev/null; then
  exec python3 main.py "$@"
elif command -v nix >/dev/null 2>&1; then
  py="$(nix develop --command python3 -c 'import sys; print(sys.executable)')" || exit 1
  exec "$py" main.py "$@"
else
  echo "Gitesh needs Python 3.12+ with tkinter, platformdirs, pygments and pillow (pip install -r requirements.txt), and git." >&2
  exit 1
fi

#!/usr/bin/env bash
# Lint and type-check without formatting (see AGENTS.md).
cd "$(dirname "$0")/.." &&
ruff check &&
mypy --strict main.py gitesh &&
pyright

#!/usr/bin/env bash
# Lint, type-check and test without formatting (see AGENTS.md).
cd "$(dirname "$0")/.." &&
ruff check &&
mypy --strict main.py gitesh tests &&
pyright &&
utils/test.sh

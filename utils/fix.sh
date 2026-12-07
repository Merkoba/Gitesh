#!/usr/bin/env bash
clear &&
cd "$(dirname "$0")/.." &&
ruff format && ruff check --fix &&
mypy --strict main.py gitesh tests
pyright

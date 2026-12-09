#!/usr/bin/env bash
# Build Gitesh and upload it to PyPI.
#   utils/pypi.sh          upload to PyPI
#   utils/pypi.sh --test   upload to TestPyPI instead (https://test.pypi.org)
#
# The version comes from gitesh/info.py (VERSION). Bump it before running.
# Credentials come from ~/.pypirc or the TWINE_USERNAME / TWINE_PASSWORD
# variables (username "__token__", password an API token); otherwise twine asks.
# build and twine are installed in a throwaway venv, so nothing extra is needed.
set -euo pipefail
cd "$(dirname "$0")/.."

repository="pypi"
index_url="https://pypi.org"

if [[ "${1:-}" == "--test" ]]; then
  repository="testpypi"
  index_url="https://test.pypi.org"
fi

version=$(python3 -c 'import gitesh.info; print(gitesh.info.VERSION)')
echo "Gitesh $version → $repository"

# Uploading uncommitted code would publish something that isn't in git.
if [[ -n "$(git status --porcelain)" ]]; then
  echo "The working tree has uncommitted changes. Commit or stash them first."
  exit 1
fi

# PyPI never accepts the same version twice, so stop early with a clear message.
status=$(curl -s -o /dev/null -w "%{http_code}" "$index_url/pypi/gitesh/$version/json" || true)

if [[ "$status" == "200" ]]; then
  echo "Version $version is already on $repository. Bump VERSION in gitesh/info.py."
  exit 1
fi

if ! git rev-parse -q --verify "refs/tags/v$version" >/dev/null; then
  echo "Note: there's no v$version git tag yet."
fi

read -r -p "Build and upload $version? [y/N] " answer

if [[ "$answer" != [yY] ]]; then
  echo "Cancelled."
  exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# Tools in a temporary venv, the package built into a temporary folder.
python3 -m venv "$work/venv"
"$work/venv/bin/pip" install -q --upgrade pip build twine
"$work/venv/bin/python" -m build --outdir "$work/dist" .
"$work/venv/bin/twine" check --strict "$work/dist"/*
"$work/venv/bin/twine" upload --repository "$repository" "$work/dist"/*

# Clean what setuptools leaves in the source tree.
rm -rf build gitesh.egg-info

echo "Done: $index_url/project/gitesh/$version/"

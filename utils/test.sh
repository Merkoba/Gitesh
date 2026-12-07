#!/usr/bin/env bash
# Run the test suite (tests/). Extra arguments go to pytest, e.g. utils/test.sh -k diff
cd "$(dirname "$0")/.." &&
python3 -m pytest -q "$@"

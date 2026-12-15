#!/bin/sh
# Run from the project checkout. Pass a .pkg path to also verify the release.
set -eu
cd "$(dirname "$0")/../.."
export PYTHONPATH="$PWD"
.venv/bin/python -B gui/tests/network.py
.venv/bin/python -B gui/tests/profiles.py
.venv/bin/python -B gui/tests/tun.py
.venv/bin/python -B gui/tests/worker.py
if [ "$#" -eq 1 ]; then
    temp=$(mktemp -d)
    trap 'rm -rf "$temp"' EXIT
    /usr/sbin/pkgutil --expand-full "$1" "$temp/package"
    .venv/bin/python -B gui/tests/package.py "$temp/package"
fi

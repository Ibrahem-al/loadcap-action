#!/bin/bash
# For a new release of loadcap: ./update.sh 0.7.0      Needs uv. Writes requirements.in and requirements.txt.
set -eu
cd "$(dirname "$0")"
v="${1:?which version? ./update.sh 0.7.0}"
echo "loadcap @ https://github.com/Ibrahem-al/loadcap/releases/download/v$v/loadcap-$v-py3-none-any.whl" > requirements.in
echo "# The release that this action installs, and what it needs, each with its checksum. Made by update.sh" > requirements.new
uv pip compile -q --universal --python-version 3.9 --generate-hashes --no-header requirements.in >> requirements.new
mv requirements.new requirements.txt
sed -n '/^loadcap/,/sha256/p' requirements.txt

#!/bin/bash
# For a new release of loadcap: ./update.sh (the newest) or ./update.sh 0.7.1      Needs uv. Writes requirements.in and requirements.txt.
# Then: commit, wait for the tests, tag it v1.x.0, and move the tag v1 there. Whoever wrote @v1 gets it with the next job.
set -eu
cd "$(dirname "$0")"
v="${1:-}"
if [ -z "$v" ]; then
  page="$(curl -fsSL -o /dev/null -w '%{url_effective}' https://github.com/Ibrahem-al/loadcap/releases/latest)"
  v="${page##*/v}"
fi
case "$v" in [0-9]*.[0-9]*.[0-9]*) ;; *) echo "not a version: $v" >&2; exit 2 ;; esac
trap 'rm -f new.in new.txt' EXIT
echo "loadcap @ https://github.com/Ibrahem-al/loadcap/releases/download/v$v/loadcap-$v-py3-none-any.whl" > new.in
echo "# The release that this action installs, and what it needs, each with its checksum. Made by update.sh" > new.txt
uv pip compile -q --universal --python-version 3.9 --generate-hashes --no-header new.in | sed 's/via -r new\.in/via -r requirements.in/' >> new.txt
mv new.in requirements.in
mv new.txt requirements.txt
sed -n '/^loadcap/,/sha256/p' requirements.txt

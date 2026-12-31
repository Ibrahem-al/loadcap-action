#!/bin/bash
# Finds a Python 3.9 or newer and lets it run setup_loadcap.py. (macOS has bash 3.2.)
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fits() {
  # Without Apple's command line tools /usr/bin/python3 only opens a window that offers them
  if [ "$1" = /usr/bin/python3 ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then return 1; fi
  "$1" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1
}

# A Python that actions/setup-python brought lies in the folder of one runner, so it comes last: all runners use what is installed here
first="$(command -v python3 || true)"
case "$first" in "${RUNNER_TOOL_CACHE:-/nowhere}"/*) last="$first"; first="" ;; *) last="" ;; esac
for python in "$first" /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3 "$last"; do
  if [ -n "$python" ] && [ -x "$python" ] && fits "$python"; then
    exec "$python" -I "$here/setup_loadcap.py"
  fi
done
echo "::error title=loadcap::No Python 3.9 or newer found. Install one on this machine, or loadcap itself: https://github.com/Ibrahem-al/loadcap#install"
exit 1

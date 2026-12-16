#!/bin/bash
# Starts Merlin Capture on macOS and Linux. The first start sets it up, which needs internet once.
cd "$(dirname "$0")" || exit 1
fail() { printf '\n  %s\n\n' "$1"; read -r -p "  Press Enter to close. " _; exit 1; }
[ -f app/merlin_capture/__main__.py ] || fail "Some files are missing. Unzip the whole zip file, then try again."

if [ "$(uname)" = Darwin ]; then
  data="$HOME/Library/Application Support/MerlinCapture"
else
  data="${XDG_CONFIG_HOME:-$HOME/.config}/MerlinCapture"
fi
# Kept outside this folder, so the folder can be moved. A new version of the parts gets a new setup.
env="$data/python-$(cksum < app/requirements.txt | cut -d' ' -f1)"

if [ ! -f "$env/ready" ]; then
  python=""
  for p in python3.13 python3.14 python3.12 python3.15 python3 \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
      python="$p"; break
    fi
  done
  [ -n "$python" ] || fail "Python 3.12 or newer is needed. Install it from python.org/downloads, then open this file again."
  echo "Setting up Merlin Capture. This happens once, needs internet, and takes a few minutes..."
  rm -rf "$env"; mkdir -p "$data"
  "$python" -m venv "$env" || fail "Setup failed. On Linux, install the python3-venv package, then open this file again."
  "$env/bin/python" -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r app/requirements.txt ||
    fail "Setup could not finish. Check the internet connection, then open this file again."
  touch "$env/ready"
fi
unset PYTHONHOME
export PYTHONPATH="$PWD/app"
"$env/bin/python" -m merlin_capture "$@" || fail "Merlin Capture stopped because of a problem. See Troubleshooting in SETUP.html. Details: $data/log.txt"

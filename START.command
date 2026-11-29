#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

# Include common Homebrew / python.org paths (Finder-launched shells may have minimal PATH)
export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"

find_python() {
  local require_tk="$1"
  local cand
  for cand in python3 python3.13 python3.12 python3.11 python3.10 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if command -v "$cand" >/dev/null 2>&1; then
      if [ "$require_tk" = "1" ]; then
        if "$cand" -c "import sys, tkinter; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
          command -v "$cand"
          return 0
        fi
      else
        if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
          command -v "$cand"
          return 0
        fi
      fi
    fi
  done
  return 1
}

if [ "$#" -gt 0 ]; then
  PYTHON_BIN="$(find_python 0 || true)"
  if [ -z "$PYTHON_BIN" ]; then
    echo "[ERROR] Python 3.10+ not found."
    echo "Install from https://www.python.org/downloads/macos/ or via: brew install python"
    exit 1
  fi
  exec "$PYTHON_BIN" "$HERE/aglaunch.py" "$@"
fi

PYTHON_BIN="$(find_python 1 || true)"
if [ -z "$PYTHON_BIN" ]; then
  if find_python 0 >/dev/null 2>&1; then
    echo "[ERROR] Python 3.10+ found, but tkinter is missing."
    echo "Install Tk support via: brew install python-tk"
    echo "Or install the official package from https://www.python.org/downloads/macos/"
  else
    echo "[ERROR] Python 3.10+ not found."
    echo "Install from https://www.python.org/downloads/macos/ or via: brew install python python-tk"
  fi
  read -r -p "Press Enter to exit..." _
  exit 1
fi

exec "$PYTHON_BIN" "$HERE/aglaunch.py"

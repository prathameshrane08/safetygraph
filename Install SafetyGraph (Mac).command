#!/bin/bash
# Double-click in Finder to install SafetyGraph and add it to your Applications.
set -e
cd "$(dirname "$0")"
PY="$(command -v python3 || true)"
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  echo "SafetyGraph needs Python 3.10 or newer. Install it from https://www.python.org/downloads/ and run this again."
  read -r -p "Press Enter to close."
  exit 1
fi
echo "Installing SafetyGraph (about a minute)..."
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -e .
./scripts/make-mac-app.sh
open "$HOME/Applications/SafetyGraph.app"
echo
echo "Done. Next time, open SafetyGraph from Launchpad or Spotlight (Cmd+Space, type SafetyGraph)."

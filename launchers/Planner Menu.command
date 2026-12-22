#!/bin/bash
# Double-click on a Mac: opens the planner menu. Needs `make setup` once on this computer.
cd "$(dirname "$0")/.." || exit 1
if ! command -v uv >/dev/null 2>&1; then export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"; fi
if ! command -v uv >/dev/null 2>&1; then echo "This computer is not set up yet. Ask your MFA contact to run 'make setup'."; read -r -p "Press Enter to close."; exit 1; fi
uv run python -m mfa.cli planner
read -r -p "Press Enter to close."

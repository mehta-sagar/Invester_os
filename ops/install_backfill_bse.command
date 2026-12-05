#!/bin/bash
# S1-T10: installs the BSE backfill launchd job (a second job; the NSE job com.investos.backfill is never touched).
# Template for the _transfer folder: the Orchestrator has already pulled the repository, so this script does no git work.
# Run it once on the Mac, in Terminal (double click), logged in to the GUI session. Safe to run again.
set -euo pipefail

REPO="${INVESTOS_REPO:-$HOME/invester_os}"
VENV="${INVESTOS_VENV:-$REPO/.venv}"
LABEL="com.investos.backfill-bse"
SRC="$REPO/ops/launchd/$LABEL.plist.example"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

[ -f "$SRC" ] || { echo "missing $SRC (is the repository pulled?)"; exit 1; }
[ -x "$VENV/bin/investos" ] || { echo "missing $VENV/bin/investos"; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents" "$REPO/data/ledger/.state"

# the example's paths become the real ones
sed -e "s#/Users/example/invester_os#$REPO#g" "$SRC" > "$DEST"
plutil -lint "$DEST"

# (re)load only this job
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
launchctl print "gui/$(id -u)/$LABEL" | head -5

cd "$REPO"
export INVESTOS_ROOT="$REPO" INVESTOS_CONFIG="$REPO/config/investos.toml"
"$VENV/bin/investos" backfill status --group bse
echo "installed $LABEL: it starts at 18:07 IST every evening."

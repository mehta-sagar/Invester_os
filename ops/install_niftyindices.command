#!/bin/bash
# Installs the daily launchd job for niftyindices.com (spec collect_niftyindices N6) on Sagar's Mac.
# Double-click or run from Terminal. Safe to run again: it boots out the old job first.
#   1. smoke test: `investos collect niftyindices --smoke` (one request per source; refused Monday to Friday 08:30-16:30 IST)
#   2. writes ~/Library/LaunchAgents/com.investos.niftyindices.plist (StartCalendarInterval 18:43) with the real paths
#   3. plutil -lint, then launchctl bootstrap
#   4. writes everything to data/ledger/.state/niftyindices-install-<timestamp>.log
# Uses the installed Google Chrome (own profile chrome-profile-niftyindices); Aqua = needs the logged-in desktop session.
# A source that answers "needs real browser" or a block: stop and tell the Orchestrator, do not work around it.
# The history is not started here: run `investos collect niftyindices --history` by hand until it reports 0 left.
set -u
REPO="${INVESTOS_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
BIN="${INVESTOS_BIN:-$REPO/.venv/bin/investos}"
AGENTS="$HOME/Library/LaunchAgents"
STATE="$REPO/data/ledger/.state"
LABEL=com.investos.niftyindices
LOG="$STATE/niftyindices-install-$(date +%Y%m%dT%H%M%S).log"
mkdir -p "$STATE" "$AGENTS"
export INVESTOS_ROOT="$REPO" INVESTOS_CONFIG="$REPO/config/investos.toml"
exec > >(tee -a "$LOG") 2>&1
echo "install_niftyindices: repo=$REPO bin=$BIN"
[ -x "$BIN" ] || { echo "ERROR: $BIN not found; create the virtualenv and pip install -e . first"; exit 1; }

echo "--- smoke test (one request per source)"
( cd "$REPO" && "$BIN" collect niftyindices --smoke ) || echo "WARNING: smoke command exited non-zero"

OUT="$AGENTS/$LABEL.plist"
cat > "$OUT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$BIN</string>
    <string>collect</string>
    <string>niftyindices</string>
    <string>--daily</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>EnvironmentVariables</key><dict>
    <key>INVESTOS_ROOT</key><string>$REPO</string>
    <key>INVESTOS_CONFIG</key><string>$REPO/config/investos.toml</string>
  </dict>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>43</integer></dict>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>StandardOutPath</key><string>$STATE/$LABEL.out.log</string>
  <key>StandardErrorPath</key><string>$STATE/$LABEL.err.log</string>
</dict>
</plist>
PLIST
plutil -lint "$OUT" || { echo "ERROR: bad plist $OUT"; exit 1; }
UID_NOW="$(id -u)"
launchctl bootout "gui/$UID_NOW/$LABEL" 2>/dev/null
launchctl bootstrap "gui/$UID_NOW" "$OUT" && echo "bootstrapped $LABEL" || echo "ERROR: bootstrap $LABEL failed"
echo "next: $BIN collect niftyindices --history   (repeat until 0 indices left)"
echo "log: $LOG"

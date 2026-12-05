#!/bin/bash
# Installs the two launchd jobs for the government / industry collectors (spec collect_gov R10) on Sagar's Mac.
# Double-click or run from Terminal. Safe to run again: it boots out the old jobs first.
#   1. writes ~/Library/LaunchAgents/com.investos.gov.plist (daily, StartCalendarInterval 10:17) and
#      com.investos.gov-history.plist (hourly history slices) with the real repo and virtualenv paths
#   2. bootstraps both with launchctl
#   3. smoke test: `investos collect gov --smoke` (one honest request per source), then `investos check`
#   4. writes everything to data/ledger/.state/gov-install-<timestamp>.log
# A source that answers "needs real browser" refuses scripts; do not work around it, tell the Orchestrator.
set -u
REPO="${INVESTOS_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
BIN="${INVESTOS_BIN:-$REPO/.venv/bin/investos}"
AGENTS="$HOME/Library/LaunchAgents"
STATE="$REPO/data/ledger/.state"
LOG="$STATE/gov-install-$(date +%Y%m%dT%H%M%S).log"
mkdir -p "$STATE" "$AGENTS"
export INVESTOS_ROOT="$REPO" INVESTOS_CONFIG="$REPO/config/investos.toml"
exec > >(tee -a "$LOG") 2>&1
echo "install_gov_job: repo=$REPO bin=$BIN"
[ -x "$BIN" ] || { echo "ERROR: $BIN not found; create the virtualenv and pip install -e . first"; exit 1; }

write_plist() {  # label, extra args, schedule xml, extra keys
  local label="$1" args="$2" schedule="$3" out="$AGENTS/$1.plist"
  cat > "$out" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array>
    <string>$BIN</string>
    <string>collect</string>
    <string>gov</string>
    <string>$args</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>EnvironmentVariables</key><dict>
    <key>INVESTOS_ROOT</key><string>$REPO</string>
    <key>INVESTOS_CONFIG</key><string>$REPO/config/investos.toml</string>
  </dict>
  $schedule
  <key>StandardOutPath</key><string>$STATE/$label.out.log</string>
  <key>StandardErrorPath</key><string>$STATE/$label.err.log</string>
</dict>
</plist>
PLIST
  plutil -lint "$out" || { echo "ERROR: bad plist $out"; exit 1; }
}

DAILY_SCHEDULE='<key>StartCalendarInterval</key><dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>17</integer></dict>'
HIST_SCHEDULE='<key>StartInterval</key><integer>3600</integer><key>RunAtLoad</key><true/>'

# smoke test first: if a source refuses scripts we want to know before the jobs start asking
echo "--- smoke test (one honest request per source)"
( cd "$REPO" && "$BIN" collect gov --smoke ) || echo "WARNING: smoke command exited non-zero"

write_plist com.investos.gov "--daily" "$DAILY_SCHEDULE"
write_plist com.investos.gov-history "--history" "$HIST_SCHEDULE"
UID_NOW="$(id -u)"
for label in com.investos.gov com.investos.gov-history; do
  launchctl bootout "gui/$UID_NOW/$label" 2>/dev/null
  launchctl bootstrap "gui/$UID_NOW" "$AGENTS/$label.plist" && echo "bootstrapped $label" || echo "ERROR: bootstrap $label failed"
done

echo "--- investos check"
( cd "$REPO" && "$BIN" check ) || echo "WARNING: investos check reported problems"
echo "log: $LOG"

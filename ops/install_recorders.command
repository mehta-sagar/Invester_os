#!/bin/bash
# Installs the five launchd jobs of the day-one recorders (spec collect_recorders R7) on Sagar's Mac.
# Double-click or run from Terminal. Safe to run again: it boots out the old jobs first.
#   1. writes ~/Library/LaunchAgents/com.investos.recorders-oc / -gift / -global .plist with the real repo and virtualenv
#      paths and INVESTOS_ROOT / INVESTOS_CONFIG in EnvironmentVariables, each checked with plutil -lint
#   2. bootstraps them with launchctl
#   3. smoke test: `investos collect recorders --only global` (9 honest requests), --dry-run for the other two, then `investos check`
#   4. writes everything to data/ledger/.state/recorders-install-<timestamp>.log
# A source that answers with a block needs a real browser: do not work around it, tell the Orchestrator.
set -u
REPO="${INVESTOS_REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
BIN="${INVESTOS_BIN:-$REPO/.venv/bin/investos}"
AGENTS="$HOME/Library/LaunchAgents"
STATE="$REPO/data/ledger/.state"
LOG="$STATE/recorders-install-$(date +%Y%m%dT%H%M%S).log"
mkdir -p "$STATE" "$AGENTS"
export INVESTOS_ROOT="$REPO" INVESTOS_CONFIG="$REPO/config/investos.toml"
exec > >(tee -a "$LOG") 2>&1
echo "install_recorders: repo=$REPO bin=$BIN"
[ -x "$BIN" ] || { echo "ERROR: $BIN not found; create the virtualenv and pip install -e . first"; exit 1; }

write_plist() {  # label, --only value, schedule xml
  local label="$1" only="$2" schedule="$3" out="$AGENTS/$1.plist"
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
    <string>recorders</string>
    <string>--only</string>
    <string>$only</string>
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

weekdays() {  # hour minute [hour minute ...] -> StartCalendarInterval for Monday to Friday
  local x="<key>StartCalendarInterval</key><array>" h m w
  while [ $# -ge 2 ]; do
    h="$1"; m="$2"; shift 2
    for w in 1 2 3 4 5; do x="$x<dict><key>Hour</key><integer>$h</integer><key>Minute</key><integer>$m</integer><key>Weekday</key><integer>$w</integer></dict>"; done
  done
  echo "$x</array>"
}

echo "--- smoke test"
( cd "$REPO" && "$BIN" collect recorders --only global ) || echo "WARNING: global smoke exited non-zero"
( cd "$REPO" && "$BIN" collect recorders --only gift_nifty --dry-run ) || echo "WARNING: gift dry run exited non-zero"
( cd "$REPO" && "$BIN" collect recorders --only nse_snapshots --dry-run ) || echo "WARNING: nse snapshots dry run exited non-zero"
( cd "$REPO" && "$BIN" collect recorders --only india_public ) || echo "WARNING: india_public smoke exited non-zero (4 honest requests)"
( cd "$REPO" && "$BIN" collect recorders --only option_chain --dry-run ) || echo "WARNING: option chain dry run exited non-zero"

write_plist com.investos.recorders-oc option_chain "$(weekdays 18 35)"
write_plist com.investos.recorders-gift gift_nifty "$(weekdays 8 45 15 40 23 5)"
write_plist com.investos.recorders-nse nse_snapshots "$(weekdays 18 25)"
write_plist com.investos.recorders-public india_public '<key>StartCalendarInterval</key><dict><key>Hour</key><integer>19</integer><key>Minute</key><integer>10</integer></dict>'
write_plist com.investos.recorders-global global '<key>StartCalendarInterval</key><dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>50</integer></dict>'
UID_NOW="$(id -u)"
for label in com.investos.recorders-oc com.investos.recorders-gift com.investos.recorders-global com.investos.recorders-nse com.investos.recorders-public; do
  launchctl bootout "gui/$UID_NOW/$label" 2>/dev/null
  launchctl bootstrap "gui/$UID_NOW" "$AGENTS/$label.plist" && echo "bootstrapped $label" || echo "ERROR: bootstrap $label failed"
done

echo "--- investos check"
( cd "$REPO" && "$BIN" check ) || echo "WARNING: investos check reported problems"
echo "log: $LOG"

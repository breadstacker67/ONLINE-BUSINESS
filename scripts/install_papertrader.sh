#!/bin/bash
# Installs the paper trader as a macOS LaunchAgent so it starts at login and restarts if it stops.
# It runs `python run.py papertrade run` under caffeinate (keeps the Mac awake while plugged in).
# Practice account only: see ecosystem/papertrade.py. Uninstall with:
#   launchctl bootout gui/$(id -u)/com.onlinebusiness.papertrader && rm ~/Library/LaunchAgents/com.onlinebusiness.papertrader.plist
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd -P)"
LABEL=com.onlinebusiness.papertrader
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DASH="$HOME/Library/LaunchAgents/com.onlinebusiness.dashboard.plist"
PY=""
if [ -f "$DASH" ]; then   # use the same Python as the dashboard agent
  PY="$(/usr/libexec/PlistBuddy -c 'Print :ProgramArguments:0' "$DASH" 2>/dev/null || true)"
  case "$PY" in *python*) ;; *) PY="" ;; esac
fi
[ -n "$PY" ] || PY="$(command -v python3)"
mkdir -p "$REPO/data/runtime/papertrade" "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-is</string>
    <string>$PY</string><string>$REPO/run.py</string><string>papertrade</string><string>run</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>EnvironmentVariables</key><dict><key>PYTHONUNBUFFERED</key><string>1</string></dict>
  <key>StandardOutPath</key><string>$REPO/data/runtime/papertrade/agent.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/runtime/papertrade/agent.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Paper trader installed ($PY). Status: python3 run.py papertrade"
echo "After a git pull, restart it with: launchctl kickstart -k gui/\$(id -u)/$LABEL"

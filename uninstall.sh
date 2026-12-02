#!/bin/bash
# Stops and removes the Funding Radar launchd agents (keeps your data/ folder).
for l in com.fundingradar.ingest com.fundingradar.sweep com.fundingradar.refine com.fundingradar.dashboard; do
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null && echo "stopped $l"
  rm -f "$HOME/Library/LaunchAgents/$l.plist"
done
TS="$(command -v tailscale || echo /Applications/Tailscale.app/Contents/MacOS/Tailscale)"
[ -x "$TS" ] && "$TS" serve reset 2>/dev/null && echo "tailscale serve reset"

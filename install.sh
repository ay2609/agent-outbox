#!/bin/bash
# Installs Funding Radar on macOS as launchd agents:
#   ingest     every 3 h     python3 -m tracker run            (EDGAR, RSS, Google News, HN, YC + Claude classify)
#   sweep      08:13, 18:13  python3 -m tracker sweep          (Claude Sonnet web-research sweep)
#   refine     02:37         python3 -m tracker refine         (Claude Opus fills gaps on focus rounds)
#   dashboard  always on     python3 -m tracker serve          (published to your tailnet with `tailscale serve`)
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
PORT="${PORT:-8787}"
LA="$HOME/Library/LaunchAgents"
mkdir -p "$LA" logs data

PY="$(command -v python3 || true)"
[ -z "$PY" ] && { echo "python3 not found. Install Xcode command line tools: xcode-select --install"; exit 1; }
"$PY" -c 'import sys; assert sys.version_info >= (3, 9), sys.version' || { echo "need Python 3.9+"; exit 1; }

# Claude Code CLI (classification + agents run on your Claude plan's usage)
CLAUDE="$(command -v claude || true)"
for c in "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" /opt/homebrew/bin/claude /usr/local/bin/claude "$HOME/.bun/bin/claude"; do
  [ -z "$CLAUDE" ] && [ -x "$c" ] && CLAUDE="$c"
done
if [ -n "$CLAUDE" ]; then
  echo "Claude CLI: $CLAUDE"
  printf '{\n  "claude_bin": "%s"\n}\n' "$CLAUDE" > config/config.local.json
else
  echo "WARNING: claude CLI not found; classification falls back to regex and agent sweeps are skipped."
  echo "  Install: npm i -g @anthropic-ai/claude-code   then run: claude  (log in once), and re-run ./install.sh"
fi
CLAUDE_DIR="$(dirname "${CLAUDE:-/usr/bin/true}")"

# Tailscale
TS="$(command -v tailscale || true)"
[ -z "$TS" ] && [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ] && TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
HOST=0.0.0.0
[ -n "$TS" ] && HOST=127.0.0.1   # only reachable through `tailscale serve` (no LAN exposure, no firewall prompt)

ENVPATH="$CLAUDE_DIR:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

plist() { # label, program-args-xml, schedule-xml
cat > "$LA/$1.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>-m</string><string>tracker</string>$2</array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$ENVPATH</string>
    <key>HOME</key><string>$HOME</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>StandardOutPath</key><string>$DIR/logs/$1.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/$1.log</string>
  <key>ProcessType</key><string>Background</string>
  $3
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$LA/$1.plist"
echo "loaded $1"
}

plist com.fundingradar.ingest "<string>run</string><string>--days</string><string>2</string>" \
  "<key>StartInterval</key><integer>10800</integer><key>RunAtLoad</key><true/>"
plist com.fundingradar.sweep "<string>sweep</string><string>--days</string><string>2</string>" \
  "<key>StartCalendarInterval</key><array><dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>13</integer></dict><dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>13</integer></dict></array>"
plist com.fundingradar.refine "<string>refine</string><string>--limit</string><string>30</string>" \
  "<key>StartCalendarInterval</key><dict><key>Hour</key><integer>2</integer><key>Minute</key><integer>37</integer></dict>"
plist com.fundingradar.dashboard "<string>serve</string><string>--host</string><string>$HOST</string><string>--port</string><string>$PORT</string>" \
  "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>"

# keep the Mac mini awake enough to run jobs (display may sleep)
pmset -g | grep -q " sleep.*0" || echo "Tip: to never miss runs, disable system sleep: sudo pmset -a sleep 0"

echo
if [ -n "$TS" ]; then
  "$TS" serve --bg "$PORT" >/dev/null 2>&1 || "$TS" serve --bg "http://127.0.0.1:$PORT" || true
  NAME="$("$TS" status --json 2>/dev/null | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)"
  echo "Dashboard (tailnet only): https://${NAME:-<this-mac>.<tailnet>.ts.net}/"
  "$TS" serve status || true
else
  echo "Tailscale CLI not found. Dashboard is on http://$(ipconfig getifaddr en0 2>/dev/null || echo localhost):$PORT"
  echo "Once Tailscale is installed, re-run ./install.sh to publish it to your tailnet only."
fi
echo "Logs: $DIR/logs/   Uninstall: ./uninstall.sh"

#!/usr/bin/env bash
# Install/uninstall/status for Blackbox background daemon (launchd on macOS).
set -u
ACTION="${1:-status}"
PLIST="$HOME/Library/LaunchAgents/com.blackbox.daemon.plist"

if [ "$ACTION" = "install" ]; then
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.bb/logs"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.blackbox.daemon</string>
  <key>ProgramArguments</key><array><string>bb</string><string>ports</string><string>--json</string></array>
  <key>StartInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$HOME/.bb/logs/daemon.log</string>
  <key>StandardErrorPath</key><string>$HOME/.bb/logs/daemon.err</string>
</dict>
</plist>
EOF
  launchctl load "$PLIST" 2>/dev/null || true
  echo "Installed Blackbox launchd agent."
elif [ "$ACTION" = "uninstall" ]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Uninstalled Blackbox launchd agent."
else
  if [ -f "$PLIST" ]; then
    echo "Blackbox daemon: installed ($PLIST)"
  else
    echo "Blackbox daemon: not installed"
  fi
fi

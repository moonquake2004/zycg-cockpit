#!/bin/bash
set -euo pipefail
PLIST="$HOME/Library/LaunchAgents/com.waterfly.zycg.daily.plist"
mkdir -p "$HOME/Library/LaunchAgents"

cat > "$PLIST" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.waterfly.zycg.daily</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Library/Frameworks/Python.framework/Versions/3.14/bin/python3</string>
    <string>/Users/waterfly/gemini工作区/zycg/scripts/auto_update.py</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>ZYCG_AUTO_SYNC</key>
    <string>1</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>9</integer>
    <key>Minute</key>
    <integer>0</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/Users/waterfly/gemini工作区/zycg/data/launchd_stdout.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/waterfly/gemini工作区/zycg/data/launchd_stderr.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed daily 09:00 auto-update job: $PLIST"

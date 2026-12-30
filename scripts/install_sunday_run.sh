#!/usr/bin/env bash
# Let this Mac make a new list every Sunday at 06:23. A run missed while the Mac slept happens once
# when it wakes. caffeinate keeps it awake meanwhile: on battery it sleeps after a minute. The log is ~/Library/Logs/career-watch.log.
#   --print      show what would be installed, change nothing
#   --uninstall  stop and remove it
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
label=se.careerwatch.run
dest="$HOME/Library/LaunchAgents/$label.plist"
domain="gui/$(id -u)"
stop() {  # and wait until it's gone, or the next bootstrap fails
  launchctl bootout "$domain/$label" 2>/dev/null || return 0
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    launchctl print "$domain/$label" >/dev/null 2>&1 || return 0
    sleep 1
  done
}
case "${1:-}" in
  ""|--print) ;;
  --uninstall)
    stop
    rm -f "$dest"
    echo "removed $label"
    exit 0 ;;
  *) echo "use: $0 [--print | --uninstall]" >&2; exit 2 ;;
esac
uv=${UV:-$(command -v uv || true)}
[ -n "$uv" ] || { echo "uv not found (set UV=/path/to/uv)"; exit 1; }
xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }
log=$(xml "$HOME/Library/Logs/career-watch.log")
plist=$(cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$label</string>
	<key>ProgramArguments</key>
	<array>
		<string>/usr/bin/caffeinate</string>
		<string>-i</string>
		<string>$(xml "$uv")</string>
		<string>run</string>
		<string>--no-dev</string>
		<string>career-watch</string>
		<string>--patient</string>
	</array>
	<key>WorkingDirectory</key>
	<string>$(xml "$root")</string>
	<key>StartCalendarInterval</key>
	<dict>
		<key>Weekday</key>
		<integer>0</integer>
		<key>Hour</key>
		<integer>6</integer>
		<key>Minute</key>
		<integer>23</integer>
	</dict>
	<key>StandardOutPath</key>
	<string>$log</string>
	<key>StandardErrorPath</key>
	<string>$log</string>
</dict>
</plist>
PLIST
)
if [ "${1:-}" = "--print" ]; then
  printf '%s\n' "$plist"
  exit 0
fi
stop
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
printf '%s\n' "$plist" > "$dest"
launchctl bootstrap "$domain" "$dest"
echo "installed $dest (Sundays 06:23). Run it now: launchctl kickstart $domain/$label"

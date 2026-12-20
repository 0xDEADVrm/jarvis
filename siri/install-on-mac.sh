#!/usr/bin/env bash
# One-step Siri setup from a Mac signed in to the same Apple ID as your iPhone.
# Downloads the Jarvis and Good Morning shortcuts from your server, signs it, and opens it in Shortcuts.
# iCloud then syncs it to your iPhone, iPad and Apple Watch.
#
#   ./install-on-mac.sh https://jarvis.your-tailnet.ts.net <device token>
set -euo pipefail
URL="${1:?usage: $0 <jarvis url> <device token>}"; TOKEN="${2:?usage: $0 <jarvis url> <device token>}"
URL="${URL%/}"
command -v shortcuts >/dev/null || { echo "Needs macOS 12 or newer (the 'shortcuts' command)."; exit 1; }
tmp="$(mktemp -d)"
for kind in conversation briefing; do
  name=$([ "$kind" = briefing ] && echo "Good Morning" || echo "Jarvis")
  curl -fsS -H "Authorization: Bearer $TOKEN" "$URL/api/siri/shortcut?kind=$kind&base=$URL" -o "$tmp/$kind-unsigned.shortcut"
  shortcuts sign --mode anyone --input "$tmp/$kind-unsigned.shortcut" --output "$tmp/$name.shortcut"
  open "$tmp/$name.shortcut"
  sleep 2
done
echo "Click 'Add Shortcut' in each window that opened (Jarvis, Good Morning)."
echo "Then on your iPhone: say \"Hey Siri, Jarvis\", and set up the alarm automation from the 🎙 Siri panel in the app."

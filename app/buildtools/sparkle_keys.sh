#!/bin/bash
# PB-24 (SEC-02): the Sparkle part of Info.plist, printed to stdout; bundle.sh runs it before `swift build`.
#   PACENOTE_SPARKLE_PUBLIC_KEY  the public half of the EdDSA key (base64 of 32 bytes): SUFeedURL, SUPublicEDKey and
#                                the update schedule. With SUPublicEDKey Sparkle installs only an update whose EdDSA
#                                signature matches it.
#   missing                      the build stops, unless PACENOTE_SPARKLE_OFF=1 (a developer build with updates off)
#   not 32 bytes of base64       the build always stops
# Never reads, takes or prints a private key, and never prints the key it is given. Messages go to stderr.
set -euo pipefail
KEY="${PACENOTE_SPARKLE_PUBLIC_KEY:-}"
# a key copied from secrets.env edited on Windows can end in \r, or carry spaces: checked and written without them
KEY="$(printf '%s' "$KEY" | tr -d '[:space:]')"
if [ -z "$KEY" ]; then
  if [ "${PACENOTE_SPARKLE_OFF:-}" = "1" ]; then
    echo "sparkle: no PACENOTE_SPARKLE_PUBLIC_KEY in the environment, updates are off in this build (PACENOTE_SPARKLE_OFF=1)" >&2
    exit 0
  fi
  echo "sparkle: no PACENOTE_SPARKLE_PUBLIC_KEY in the environment: the build stops, an app without it cannot verify updates." >&2
  echo "sparkle: set it (the public key, from the build machine's secrets), or PACENOTE_SPARKLE_OFF=1 for a developer build with updates off." >&2
  exit 1
fi
if ! printf '%s' "$KEY" | python3 -c 'import base64, sys
try:
    ok = len(base64.b64decode(sys.stdin.read(), validate=True)) == 32
except Exception:
    ok = False
sys.exit(0 if ok else 1)'; then
  echo "sparkle: PACENOTE_SPARKLE_PUBLIC_KEY is not a Sparkle EdDSA public key (base64 of 32 bytes): the build stops." >&2
  exit 1
fi
printf '%s\n' "<key>SUFeedURL</key><string>${PACENOTE_SPARKLE_FEED:-https://pacenote.bodco.pm/appcast.xml}</string>
<key>SUPublicEDKey</key><string>$KEY</string>
<key>SUEnableAutomaticChecks</key><true/>
<key>SUScheduledCheckInterval</key><integer>43200</integer>
<key>SUAllowsAutomaticUpdates</key><true/>
<key>SUAutomaticallyUpdate</key><true/>"

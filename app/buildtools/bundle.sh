#!/bin/bash
# Wrap the SwiftPM binary into LiveTips.app and sign it.
#   bundle.sh <version> <build> [identity]   identity: a code signing identity name; "-" = ad-hoc (default)
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
VER="${1:-0.0.1}"; BUILD="${2:-1}"; IDENT="${3:--}"
BUNDLE_ID="${LIVETIPS_BUNDLE_ID:-io.github.example.livetips}"
SCRATCH="${LIVETIPS_SCRATCH:-$HOME/Library/Caches/livetips-build}"
# PB-152 (0.28.0): the style a fresh install opens in (Settings > General > Appearance); the standard build is Broadsheet,
# another build sets PACENOTE_DEFAULT_STYLE (roadbook | broadsheet | volya). The app reads PNDefaultStyle.
DEFAULT_STYLE="${PACENOTE_DEFAULT_STYLE:-broadsheet}"
case "$DEFAULT_STYLE" in roadbook|broadsheet|volya) ;; *) echo "PACENOTE_DEFAULT_STYLE must be roadbook, broadsheet or volya, not '$DEFAULT_STYLE'"; exit 1;; esac
cd "$HERE" && swift build -c release --scratch-path "$SCRATCH"
APP="${LIVETIPS_APP_OUT:-$SCRATCH}/LiveTips.app"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$SCRATCH/release/LiveTips" "$APP/Contents/MacOS/LiveTips"
# 0.16.0 (D3, updates): Sparkle 2 (SwiftPM binary target) next to the binary, found through @executable_path/../Frameworks
SPARKLE="$(find "$SCRATCH" -maxdepth 4 -path '*release*' -name Sparkle.framework -type d | head -1)"
if [ -z "$SPARKLE" ]; then SPARKLE="$(find "$SCRATCH/artifacts" -path '*macos*' -name Sparkle.framework -type d | head -1)"; fi
[ -n "$SPARKLE" ] || { echo "Sparkle.framework not found in $SCRATCH"; exit 1; }
mkdir -p "$APP/Contents/Frameworks"
ditto "$SPARKLE" "$APP/Contents/Frameworks/Sparkle.framework"
# The tips window (Pacenote 0.8, F2): Resources/tips (index.html, tokens.css, tips.css, feed.js, tips.js).
# The skill's live-transcriber keeps its own window (recorder/src/prompter.html).
mkdir -p "$APP/Contents/Resources/tips"
cp "$HERE/Resources/tips/"{index.html,tokens.css,tips.css,feed.js,speakers.js,tips.js} "$APP/Contents/Resources/tips/"
# Redesign block 1: the bundled faces (Barlow, Inter Tight, JetBrains Mono, IBM Plex Mono; SIL OFL), registered at start by PNFonts
mkdir -p "$APP/Contents/Resources/Fonts"
cp "$HERE/Resources/Fonts/"*.ttf "$HERE/Resources/Fonts/"OFL-*.txt "$APP/Contents/Resources/Fonts/"
# Interface strings (en, uk) and the macOS names and permission texts per language (Pacenote 0.8)
mkdir -p "$APP/Contents/Resources/i18n"
cp "$HERE/Resources/i18n/"*.json "$APP/Contents/Resources/i18n/"
cp -R "$HERE/Resources/InfoPlist/"*.lproj "$APP/Contents/Resources/"
# App icon, drawn at build time (no binary assets in the repo)
ICONSET="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICONSET"
xcrun swift "$HERE/buildtools/make_icon.swift" "$ICONSET" >/dev/null && iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns" || echo "icon: skipped"
# Self-contained beta (2026-10-22): the recorder core and the tips engine travel inside the app;
# the Setup window copies the core into the app folder and installs Python modules and models.
LT="$HERE/../recorder"
CORE="$APP/Contents/Resources/core"; mkdir -p "$CORE/src" "$CORE/bin"
cp "$LT/src/transcriber.py" "$LT/src/semantic.py" "$LT/src/fromfile.py" "$LT/src/fetchlink.py" "$LT/src/call_layout.py" "$LT/src/translate.py" "$CORE/src/"
cp "$LT/bin/lt" "$LT/bin/read_delta.py" "$CORE/bin/"
cp "$LT/config.json" "$CORE/config.json"
xcrun swiftc -O -o "$CORE/bin/audiocap" "$LT/src/audiocap.swift" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$LT/src/Info.plist"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID.recorder-audiocap" "$CORE/bin/audiocap"
echo "$VER-$BUILD" > "$CORE/VERSION"
ENG="$APP/Contents/Resources/engine"; mkdir -p "$ENG/spikes/m0"
rsync -a --exclude __pycache__ --exclude generated "$HERE/../rules/" "$ENG/rules/"
rsync -a --exclude __pycache__ "$HERE/../spikes/m0/livetips_m0" "$ENG/spikes/m0/"
# PB-156: the engine's version; at launch the app compares it with its own (app.log, Settings > Components)
echo "$VER-$BUILD" > "$ENG/VERSION"
cp "$HERE/Resources/setup.sh" "$APP/Contents/Resources/setup.sh"
# 0.24.1 (F1): the locked Python packages setup.sh installs (exact versions and hashes)
mkdir -p "$APP/Contents/Resources/python"; cp "$HERE/Resources/python/"*.lock "$APP/Contents/Resources/python/"
# 0.10.0 (Meeting Sheet, Google Picker): the local page that hosts Google Picker (GooglePicker.swift)
mkdir -p "$APP/Contents/Resources/google"
cp "$HERE/Resources/google/picker.html" "$APP/Contents/Resources/google/picker.html"
# 0.9.1 (rules/google.yaml > auth.client): the Google OAuth client comes from the build machine's environment, never git
if [ -n "${PACENOTE_GOOGLE_CLIENT_ID:-}" ] && [ -n "${PACENOTE_GOOGLE_CLIENT_SECRET:-}" ]; then
  # 0.10.0 (Meeting Sheet, Google Picker): PACENOTE_GOOGLE_PICKER_API_KEY and PACENOTE_GOOGLE_APP_ID (the Cloud
  # project number) go into the same file when both are set; without them "Confirm in Google" opens the file in the browser
  python3 -c 'import json,os; o={"client_id": os.environ["PACENOTE_GOOGLE_CLIENT_ID"], "client_secret": os.environ["PACENOTE_GOOGLE_CLIENT_SECRET"]}
k=os.environ.get("PACENOTE_GOOGLE_PICKER_API_KEY",""); a=os.environ.get("PACENOTE_GOOGLE_APP_ID","")
o.update({"picker_api_key": k, "app_id": a} if k and a else {}); print(json.dumps(o))' \
    > "$APP/Contents/Resources/google_oauth.json"
  if [ -z "${PACENOTE_GOOGLE_PICKER_API_KEY:-}" ] || [ -z "${PACENOTE_GOOGLE_APP_ID:-}" ]; then
    echo "google: no Picker key or App ID in the environment, Confirm in Google opens the file in the browser in this build"
  fi
else
  echo "google: no OAuth client in the environment, Google sign-in is off in this build"
fi
# 2026-10-29 (owner): the live-tips skill's instructions travel with the app (SKILL.md and references/), so a
# colleague without Cowork or the skill can prepare calls; a newer copy elsewhere (~/.claude/skills) still wins.
mkdir -p "$APP/Contents/Resources/skill/references"
cp "$HERE/../skill/SKILL.md" "$APP/Contents/Resources/skill/"
cp "$HERE/../skill/references/"*.md "$APP/Contents/Resources/skill/references/"
# Notion mirror (PB-167: the app runs mirror.py from here; its config and state live in Application Support)
mkdir -p "$APP/Contents/Resources/notion-mirror"
cp "$HERE/../notion-mirror/"{mirror.py,run.sh,install.sh,README.md,README.uk.md,mirror.config.example.json} "$APP/Contents/Resources/notion-mirror/"
mkdir -p "$APP/Contents/Helpers"
xcrun swiftc -O -o "$APP/Contents/Helpers/audiocap" "$HERE/Helpers/audiocap.swift"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID.audiocap" "$APP/Contents/Helpers/audiocap"
# 0.16.0 (D3, updates): the appcast and the public half of the EdDSA key. The key comes from the build machine's
# environment (PACENOTE_SPARKLE_PUBLIC_KEY, a public value); without it the build has updates off (About keeps the
# manual check). The private key never enters the repo or the app.
SPARKLE_KEYS=""
if [ -n "${PACENOTE_SPARKLE_PUBLIC_KEY:-}" ]; then
  SPARKLE_KEYS="<key>SUFeedURL</key><string>${PACENOTE_SPARKLE_FEED:-https://pacenote.bodco.pm/appcast.xml}</string>
<key>SUPublicEDKey</key><string>$PACENOTE_SPARKLE_PUBLIC_KEY</string>
<key>SUEnableAutomaticChecks</key><true/>
<key>SUScheduledCheckInterval</key><integer>43200</integer>
<key>SUAllowsAutomaticUpdates</key><true/>
<key>SUAutomaticallyUpdate</key><true/>"
else
  echo "sparkle: no PACENOTE_SPARKLE_PUBLIC_KEY in the environment, updates are off in this build"
fi
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
<key>CFBundleName</key><string>Pacenote</string>
<key>CFBundleDisplayName</key><string>Pacenote</string>
<key>CFBundleDevelopmentRegion</key><string>en</string>
<key>CFBundleLocalizations</key><array><string>en</string><string>uk</string></array>
<key>LSHasLocalizedDisplayName</key><true/>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleExecutable</key><string>LiveTips</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VER</string>
<key>CFBundleVersion</key><string>$BUILD</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>PNDefaultStyle</key><string>$DEFAULT_STYLE</string>
$SPARKLE_KEYS
<key>NSCalendarsFullAccessUsageDescription</key><string>Pacenote reads your calendars to suggest and prepare the right call. It never changes them.</string>
<key>NSCalendarsUsageDescription</key><string>Pacenote reads your calendars to suggest and prepare the right call. It never changes them.</string>
<key>NSMicrophoneUsageDescription</key><string>Pacenote transcribes your voice on this Mac. Audio never leaves it.</string>
<key>NSAppleEventsUsageDescription</key><string>Pacenote reads the current slide number from Keynote or PowerPoint during a presentation. It never changes your slides.</string>
<key>NSAudioCaptureUsageDescription</key><string>Pacenote transcribes the other side of the call on this Mac.</string>
<key>CFBundleDocumentTypes</key><array><dict>
<key>CFBundleTypeName</key><string>Audio or video recording</string>
<key>CFBundleTypeRole</key><string>Viewer</string>
<key>LSHandlerRank</key><string>Alternate</string>
<key>LSItemContentTypes</key><array><string>public.audio</string><string>public.movie</string><string>org.webmproject.webm</string><string>org.matroska.mkv</string></array>
</dict></array>
<key>CFBundleURLTypes</key><array><dict>
<key>CFBundleURLName</key><string>$BUNDLE_ID.call-link</string>
<key>CFBundleURLSchemes</key><array><string>pacenote</string></array>
</dict></array>
</dict></plist>
PLIST
# Sparkle's helpers first (inside out), then the framework, then the app
SF="$APP/Contents/Frameworks/Sparkle.framework/Versions/B"
for x in "$SF/XPCServices/Installer.xpc" "$SF/XPCServices/Downloader.xpc" "$SF/Autoupdate" "$SF/Updater.app"; do
  [ -e "$x" ] && codesign --force --sign "$IDENT" "$x"
done
codesign --force --sign "$IDENT" "$APP/Contents/Frameworks/Sparkle.framework"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID" "$APP"
codesign -dr - "$APP" 2>&1 | tail -1
echo "built $APP ($VER/$BUILD, identity $IDENT)"

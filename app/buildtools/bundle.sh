#!/bin/bash
# Wrap the SwiftPM binary into LiveTips.app and sign it.
#   bundle.sh <version> <build> [identity] [variant]   identity: a code signing identity name; "-" = ad-hoc (default)
#   variant: a file in app/variants (pacenote by default, or LIVETIPS_VARIANT): name, bundle id, mark, default style,
#   server, console, links, update feed and entitlements key (PB-23). The same code builds every variant.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
VER="${1:-0.0.1}"; BUILD="${2:-1}"; IDENT="${3:--}"; VARIANT="${4:-${LIVETIPS_VARIANT:-pacenote}}"
VARIANT_ENV="$(python3 -I "$HERE/buildtools/variant.py" env "$VARIANT")" || exit 1
eval "$VARIANT_ENV"
# The environment overrides stay for older build scripts; the variant file is the place to set them.
BUNDLE_ID="${LIVETIPS_BUNDLE_ID:-$VARIANT_BUNDLE_ID}"
APP_NAME="${LIVETIPS_APP_NAME:-$VARIANT_NAME}"
SCRATCH="${LIVETIPS_SCRATCH:-$HOME/Library/Caches/livetips-build}"
# PB-200: the oldest macOS Pacenote supports. Every binary in the app is built for it: a bare swiftc targets the build
# Mac's own macOS, and on an older Mac dyld killed the helper at launch ("built for macOS 28.0 which is newer").
MIN_OS="14.4"; SWIFT_TARGET="arm64-apple-macos$MIN_OS"
# PB-152 (0.28.0): the style a fresh install opens in (Settings > General > Appearance), from the variant file;
# PACENOTE_DEFAULT_STYLE (roadbook | broadsheet | volya | daybook) still overrides it. The app reads PNDefaultStyle.
DEFAULT_STYLE="${PACENOTE_DEFAULT_STYLE:-$VARIANT_STYLE}"
case "$DEFAULT_STYLE" in roadbook|broadsheet|volya|daybook) ;; *) echo "PACENOTE_DEFAULT_STYLE must be roadbook, broadsheet, volya or daybook, not '$DEFAULT_STYLE'"; exit 1;; esac
# 0.16.0 (D3, updates), PB-24 (SEC-02): the appcast and the public half of the EdDSA key (PACENOTE_SPARKLE_PUBLIC_KEY,
# a public value) from the build machine's environment, checked before anything is built: without it the build stops
# (PACENOTE_SPARKLE_OFF=1: a developer build with updates off). The private key never enters the repo, the app or
# this script.
# PB-23: the feed is the variant's urls.appcast; a variant without one builds with updates off.
FEED="${PACENOTE_SPARKLE_FEED:-$VARIANT_APPCAST}"
if [ -n "$FEED" ]; then SPARKLE_KEYS="$(PACENOTE_SPARKLE_FEED="$FEED" bash "$HERE/buildtools/sparkle_keys.sh")"
else SPARKLE_KEYS=""; echo "sparkle: variant $VARIANT_ID has no appcast, updates are off in this build" >&2; fi
cd "$HERE" && swift build -c release --scratch-path "$SCRATCH"
# PB-23: another variant goes to its own folder, so building both keeps both apps
if [ "$VARIANT_ID" = pacenote ]; then APP="${LIVETIPS_APP_OUT:-$SCRATCH}/LiveTips.app"
else APP="${LIVETIPS_APP_OUT:-$SCRATCH/variant-$VARIANT_ID}/LiveTips.app"; fi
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
# PB-23: the variant's name in the menu bar and Finder (the permission texts keep naming Pacenote)
for f in "$APP/Contents/Resources/"*.lproj/InfoPlist.strings; do python3 -I "$HERE/buildtools/variant.py" name "$f" "$APP_NAME"; done
# App icon, drawn at build time (no binary assets in the repo)
ICONSET="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$ICONSET"
# shellcheck disable=SC2086  # VARIANT_MARK is five words on purpose: shape ink dot tileTop tileBottom
xcrun swift "$HERE/buildtools/make_icon.swift" "$ICONSET" $VARIANT_MARK >/dev/null && iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns" || echo "icon: skipped"
# Self-contained beta (2026-10-22): the recorder core and the tips engine travel inside the app;
# the Setup window copies the core into the app folder and installs Python modules and models.
LT="$HERE/../recorder"
CORE="$APP/Contents/Resources/core"; mkdir -p "$CORE/src" "$CORE/bin"
cp "$LT/src/transcriber.py" "$LT/src/semantic.py" "$LT/src/fromfile.py" "$LT/src/fetchlink.py" "$LT/src/call_layout.py" "$LT/src/rehearsal_memory.py" "$LT/src/translate.py" "$LT/src/asr_choice.py" "$LT/src/heard_variants.py" "$LT/src/language_offer.py" "$LT/src/meeting_end.py" "$CORE/src/"
cp "$LT/bin/lt" "$LT/bin/read_delta.py" "$CORE/bin/"
cp "$LT/config.json" "$CORE/config.json"
xcrun swiftc -O -target "$SWIFT_TARGET" -o "$CORE/bin/audiocap" "$LT/src/audiocap.swift" \
  -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$LT/src/Info.plist"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID.recorder-audiocap" "$CORE/bin/audiocap"
echo "$VER-$BUILD" > "$CORE/VERSION"
ENG="$APP/Contents/Resources/engine"; mkdir -p "$ENG/spikes/m0"
rsync -a --exclude __pycache__ --exclude generated "$HERE/../rules/" "$ENG/rules/"
# PB-193: the user guides (the source of Help > Ask about Pacenote answers) next to the engine, both languages
mkdir -p "$ENG/docs/en" "$ENG/docs/uk"
cp "$HERE/../docs/en/live-tips.md" "$ENG/docs/en/live-tips.md"
cp "$HERE/../docs/uk/live-tips.md" "$ENG/docs/uk/live-tips.md"
# PB-278: the guides name the Prod website, console and feed; another variant's copies get its own URLs or plain labels
# (the repo docs stay as they are), so the variant check below passes for every variant
python3 -I "$HERE/buildtools/strip_foreign_hosts.py" "$VARIANT_ID" "$ENG/docs/en/live-tips.md" "$ENG/docs/uk/live-tips.md" \
  || { echo "variant $VARIANT_ID: another variant's host left in the bundled guides, stop"; exit 1; }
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
xcrun swiftc -O -target "$SWIFT_TARGET" -o "$APP/Contents/Helpers/audiocap" "$HERE/Helpers/audiocap.swift"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID.audiocap" "$APP/Contents/Helpers/audiocap"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
<key>CFBundleName</key><string>$APP_NAME</string>
<key>CFBundleDisplayName</key><string>$APP_NAME</string>
<key>CFBundleDevelopmentRegion</key><string>en</string>
<key>CFBundleLocalizations</key><array><string>en</string><string>uk</string></array>
<key>LSHasLocalizedDisplayName</key><true/>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleExecutable</key><string>LiveTips</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VER</string>
<key>CFBundleVersion</key><string>$BUILD</string>
<key>LSMinimumSystemVersion</key><string>$MIN_OS</string>
<key>PNDefaultStyle</key><string>$DEFAULT_STYLE</string>
$(python3 -I "$HERE/buildtools/variant.py" plist "$VARIANT_ID")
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
# PB-23: stop before signing when the app holds another variant's host, key or bundle id (Info.plist, the binary,
# the bundled engine, rules, skill and pages)
find "$APP/Contents/Info.plist" "$APP/Contents/MacOS" "$APP/Contents/Resources" -type f \
  \( -name Info.plist -o -name LiveTips -o -name '*.py' -o -name '*.yaml' -o -name '*.json' -o -name '*.md' -o -name '*.js' \
     -o -name '*.html' -o -name '*.sh' -o -name '*.strings' -o -name lt \) -print0 \
  | xargs -0 python3 -I "$HERE/buildtools/variant.py" check "$VARIANT_ID" || { echo "variant $VARIANT_ID: another variant's values in the app, stop"; exit 1; }
# PB-200: stop when any Mach-O in the app needs a newer macOS than MIN_OS (LC_BUILD_VERSION minos)
too_new=""
while IFS= read -r -d '' f; do
  file -b "$f" | grep -q Mach-O || continue
  # every slice of a universal binary; minos (LC_BUILD_VERSION) or version (older LC_VERSION_MIN_MACOSX)
  for m in $(otool -arch all -l "$f" 2>/dev/null | awk '$1=="cmd"{c=$2} $1=="minos"{print $2} c=="LC_VERSION_MIN_MACOSX" && $1=="version"{print $2}'); do
    [ "$(printf '%s\n%s\n' "$m" "$MIN_OS" | sort -V | tail -1)" = "$MIN_OS" ] || too_new="$too_new\n  $f (minos $m)"
  done
done < <(find "$APP" -type f -perm -u+x -print0)
[ -z "$too_new" ] || { printf "binaries need a newer macOS than %s:%b\n" "$MIN_OS" "$too_new"; exit 1; }
# Sparkle's helpers first (inside out), then the framework, then the app
SF="$APP/Contents/Frameworks/Sparkle.framework/Versions/B"
for x in "$SF/XPCServices/Installer.xpc" "$SF/XPCServices/Downloader.xpc" "$SF/Autoupdate" "$SF/Updater.app"; do
  [ -e "$x" ] && codesign --force --sign "$IDENT" "$x"
done
codesign --force --sign "$IDENT" "$APP/Contents/Frameworks/Sparkle.framework"
codesign --force --sign "$IDENT" --identifier "$BUNDLE_ID" "$APP"
codesign -dr - "$APP" 2>&1 | tail -1
echo "built $APP ($VER/$BUILD, variant $VARIANT_ID, identity $IDENT)"

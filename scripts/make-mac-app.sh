#!/bin/bash
# Build SafetyGraph.app in ~/Applications so the app opens with a double-click
# (Launchpad, Spotlight or the Dock). The app starts the local server if it is not
# running and opens it in the default browser.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SG="$REPO/.venv/bin/safetygraph"
APP="$HOME/Applications/SafetyGraph.app"

if [ ! -x "$SG" ]; then
  echo "Install first: python3 -m venv .venv && .venv/bin/pip install -e ." >&2
  exit 1
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>SafetyGraph</string>
  <key>CFBundleDisplayName</key><string>SafetyGraph</string>
  <key>CFBundleIdentifier</key><string>local.safetygraph.app</string>
  <key>CFBundleVersion</key><string>0.2.0</string>
  <key>CFBundleShortVersionString</key><string>0.2.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>SafetyGraph</string>
  <key>CFBundleIconFile</key><string>SafetyGraph</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST

cat > "$APP/Contents/MacOS/SafetyGraph" <<SCRIPT
#!/bin/bash
URL="http://127.0.0.1:8765/"
LOG="\$HOME/Library/Logs/SafetyGraph.log"
if ! /usr/bin/curl -s -o /dev/null --max-time 1 "\${URL}api/projects"; then
  nohup "$SG" app --no-browser >>"\$LOG" 2>&1 &
  for i in \$(seq 1 60); do
    /usr/bin/curl -s -o /dev/null --max-time 1 "\${URL}api/projects" && break
    sleep 0.25
  done
fi
/usr/bin/open "\$URL"
SCRIPT
chmod +x "$APP/Contents/MacOS/SafetyGraph"

# Icon: render docs/icon.svg with Chrome when available, then build an .icns.
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [ -x "$CHROME" ] && command -v iconutil >/dev/null; then
  TMP="$(mktemp -d)"
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --default-background-color=00000000 \
    --window-size=1024,1024 --screenshot="$TMP/icon.png" "file://$REPO/docs/icon.svg" >/dev/null 2>&1 || true
  if [ -s "$TMP/icon.png" ]; then
    mkdir "$TMP/SafetyGraph.iconset"
    for s in 16 32 64 128 256 512; do
      sips -z $s $s "$TMP/icon.png" --out "$TMP/SafetyGraph.iconset/icon_${s}x${s}.png" >/dev/null
      d=$((s * 2)); sips -z $d $d "$TMP/icon.png" --out "$TMP/SafetyGraph.iconset/icon_${s}x${s}@2x.png" >/dev/null
    done
    iconutil -c icns "$TMP/SafetyGraph.iconset" -o "$APP/Contents/Resources/SafetyGraph.icns" || true
  fi
  rm -rf "$TMP"
fi

touch "$APP"
echo "Built $APP"
echo "Open it from Launchpad or Spotlight (Cmd+Space, type SafetyGraph)."

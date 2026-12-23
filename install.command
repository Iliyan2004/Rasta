#!/bin/sh
# Builds Rasta and puts it on the iPhone that is connected to this Mac. Double-click it.
# With a free Apple ID the app works for 7 days: run this again to renew it (your places and what it learned stay).
cd "$(dirname "$0")" || exit 1
stop() { echo; echo "$1"; echo; exit 1; }
xcodebuild -version >/dev/null 2>&1 || stop "Xcode is missing. Install it from the App Store, open it once, then run this again."
sh libraries/get.sh || stop "The libraries could not be downloaded. Check the internet connection and run this again."
sh tools/get_data.sh || stop "The map files are missing."

TEAM=$(defaults read com.apple.dt.Xcode IDEProvisioningTeamByIdentifier 2>/dev/null | sed -n 's/.*teamID = "\{0,1\}\([A-Z0-9]\{10\}\).*/\1/p' | head -1)
if [ -z "$TEAM" ]; then
    open Rasta.xcodeproj
    stop "Xcode needs your Apple ID once: in Xcode choose Settings > Accounts > + and sign in. Then run this again."
fi
LIST=$(mktemp); xcrun devicectl list devices --json-output "$LIST" >/dev/null 2>&1
PHONE=$(plutil -extract result.devices json -o - "$LIST" 2>/dev/null | /usr/bin/python3 -c '
import json, sys
for d in json.load(sys.stdin):
    if d.get("hardwareProperties", {}).get("deviceType") == "iPhone" and d["hardwareProperties"].get("reality") == "physical" and d.get("connectionProperties", {}).get("pairingState") == "paired": print(d["identifier"]); break' 2>/dev/null)
[ -n "$PHONE" ] || stop "No iPhone found. Connect it with a cable, unlock it and tap Trust, then run this again."

# Not in this folder: on a Desktop kept in iCloud, macOS tags the built app and signing it then fails.
BUILD="$HOME/Library/Developer/Xcode/DerivedData/Rasta-install"
echo "Building (a few minutes the first time) ..."
xcodebuild -project Rasta.xcodeproj -scheme Rasta -configuration Release -destination "generic/platform=iOS" -derivedDataPath "$BUILD" \
    -allowProvisioningUpdates DEVELOPMENT_TEAM="$TEAM" -quiet build || stop "The build failed. The reason is in the lines above."
n=0                                          # over Wi-Fi the connection to the phone sometimes drops: try again
until xcrun devicectl device install app --device "$PHONE" "$BUILD"/Build/Products/Release-iphoneos/Rasta.app; do
    n=$((n + 1)); [ $n -lt 3 ] ||
        stop "The iPhone could not take the app. Connect it with a cable and unlock it. If it still fails, turn on Settings > Privacy & Security > Developer Mode on the iPhone, restart it, then run this again."
    sleep 10
done
OPEN=$(xcrun devicectl device process launch --device "$PHONE" app.rasta.islamabad 2>&1) || case "$OPEN" in
    *Locked*) stop "Installed. The iPhone is locked: unlock it and open Rasta." ;;
    *) stop "Installed. The first time, allow it on the iPhone: Settings > General > VPN & Device Management > your Apple ID > Trust. Then open Rasta." ;;
esac
echo "Done: Rasta is running on your iPhone."

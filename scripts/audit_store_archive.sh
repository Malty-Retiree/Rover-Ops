#!/bin/sh
# Inspect a locally built, unsigned Rover Ops Store archive before distribution
# signing. This never modifies the archive or contacts App Store Connect.
set -eu

archive=${1:-"$(pwd)/.build/Archives/RoverOpsStore-Local.xcarchive"}
app="$archive/Products/Applications/Rover Ops.app"
binary="$app/Contents/MacOS/Rover Ops"
source_entitlements="$(pwd)/RoverOpsStore/RoverOpsStore/RoverOpsStore.entitlements"

fail() { printf '%s\n' "FAIL: $*" >&2; exit 1; }
[ -f "$binary" ] || fail "Store archive is missing: $binary"
[ -f "$source_entitlements" ] || fail "Store entitlements are missing"

archive_value() {
    /usr/libexec/PlistBuddy -c "Print :ApplicationProperties:$1" "$archive/Info.plist"
}

printf '%s\n' 'Store archive audit'
printf 'Archive: %s\n' "$archive"
printf 'Bundle ID: %s\n' "$(archive_value CFBundleIdentifier)"
printf 'Version: %s (%s)\n' "$(archive_value CFBundleShortVersionString)" "$(archive_value CFBundleVersion)"
printf 'Signing identity: %s\n' "$(archive_value SigningIdentity)"

[ "$(archive_value CFBundleIdentifier)" = 'com.andrewtucker.roverops.store' ] || fail "Unexpected bundle identifier"
architectures=$(lipo -archs "$binary")
printf 'Architectures: %s\n' "$architectures"
case " $architectures " in
    *' arm64 '* ) ;;
    * ) fail "Archive is missing arm64" ;;
esac
case " $architectures " in
    *' x86_64 '* ) ;;
    * ) fail "Archive is missing x86_64" ;;
esac

/usr/libexec/PlistBuddy -c 'Print :com.apple.security.app-sandbox' "$source_entitlements" | grep -qx 'true' || fail "App Sandbox is not enabled"
/usr/libexec/PlistBuddy -c 'Print :com.apple.security.network.client' "$source_entitlements" | grep -qx 'true' || fail "Outbound network client entitlement is missing"
if /usr/libexec/PlistBuddy -c 'Print :com.apple.security.network.server' "$source_entitlements" >/dev/null 2>&1; then
    fail "Network-server entitlement is present"
fi
printf '%s\n' 'Entitlements: sandboxed outbound client only'

if find "$app" \( -iname '*rtab*' -o -iname '*ros*' -o -iname '*ssh*' -o -iname '*python*' \) -print | grep -q .; then
    fail "Forbidden bundled component name found"
fi
if find "$app/Contents" -type d -name '*.framework' -print | grep -q .; then
    fail "Embedded framework found; inspect it before Store submission"
fi
printf '%s\n' 'Payload: no RTAB-Map, ROS, SSH, Python, or embedded framework found'

if otool -L "$binary" | awk '/^\t/ { print $1 }' | grep -vE '^(/System/Library/|/usr/lib/)' | grep -q .; then
    fail "Non-system dynamic library found"
fi
printf '%s\n' 'Linkage: Apple system frameworks/libraries only'
printf '%s\n' 'PASS: Store archive audit completed'

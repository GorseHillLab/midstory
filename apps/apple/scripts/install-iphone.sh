#!/usr/bin/env bash
# Put the iPhone app (and, inside it, the watch app) on your own iPhone, from the Mac the phone is plugged in to.
#
# Usage: install-iphone.sh [--dry-run] [--device ID] [--no-launch] [--derived DIR]
#   --dry-run     print every command and change nothing. It still reads your team and asks for the list of devices (read-only).
#   --device ID   which iPhone, when more than one is connected: its identifier, UDID or name, as the list shows.
#   --no-launch   install, but do not open the app.
#   --derived DIR xcodebuild's -derivedDataPath. Default: apps/apple/build/DerivedData-iphone.
# What it does, in order: reads your team from apps/apple/Signing.local.xcconfig; finds the iPhone with
# `xcrun devicectl list devices` and checks that it is paired and has Developer Mode on; builds the MidstoryiOS scheme for it (Debug,
# automatic signing, -allowProvisioningUpdates and -allowProvisioningDeviceRegistration, so Xcode registers the phone and makes
# the profile with the account that is signed in to Xcode); installs it with `devicectl device install app`; launches it. The
# watch app rides inside the iPhone app.
# It never touches the keychain or Apple's services itself: Xcode does, with your account. Run it yourself, in a Terminal.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
apple="$(cd "$here/.." && pwd -P)"

# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

die() { echo "install-iphone: $*" >&2; exit 1; }

dry=0; want=""; launch=1; derived="$apple/build/DerivedData-iphone"
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1; shift ;;
    --device) [ $# -ge 2 ] || die "--device needs an identifier, UDID or name"; want="$2"; shift 2 ;;
    --no-launch) launch=0; shift ;;
    --derived) [ $# -ge 2 ] || die "--derived needs a folder"; derived="$2"; shift 2 ;;
    -h|--help) sed -n "2,14p" "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

command -v xcrun >/dev/null 2>&1 || die "xcrun is not installed (this needs Xcode)"
command -v python3 >/dev/null 2>&1 || die "python3 is not installed (it reads devicectl's JSON)"

# 1. The team.
team="$(sl_local_team)"
[ -n "$team" ] || die "no team ID. Run apps/apple/scripts/signing-setup.sh: it asks for your team ID (10 letters and digits, at developer.apple.com under Membership details) and writes the file git ignores."
sl_valid_team "$team" || die "the team ID in $(basename "$sl_local_file") is not 10 upper-case letters or digits. Fix it, or run apps/apple/scripts/signing-setup.sh."

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Reads devicectl's JSON (a file) and prints what we need. Defensive: devicectl moves fields between 'deviceProperties',
# 'hardwareProperties', 'connectionProperties' and a newer 'properties', so each field is looked up by name anywhere in the device.
# devices FILE: one line per iPhone: identifier, name, udid, pairing, tunnel, developer mode, tab-separated, "-" for unknown.
# mode FILE:    the developer mode state of the one device described, or "-".
parse_json() {
  python3 -I - "$1" "$2" <<'PY'
import json, sys

mode, path = sys.argv[1], sys.argv[2]
try:
    with open(path) as f:
        data = json.load(f)
except Exception:
    sys.exit(3)


def find(node, key):
    """The first scalar value stored under KEY, searching the whole node."""
    if isinstance(node, dict):
        v = node.get(key)
        if isinstance(v, (str, int, bool)) and v != "":
            return str(v).lower() if isinstance(v, bool) else str(v)
        for child in node.values():
            r = find(child, key)
            if r is not None:
                return r
    elif isinstance(node, list):
        for child in node:
            r = find(child, key)
            if r is not None:
                return r
    return None


def clean(v):
    return "-" if not v else str(v).replace("\t", " ").replace("\n", " ")


result = data.get("result", data) if isinstance(data, dict) else {}
if mode == "devices":
    devices = result.get("devices", []) if isinstance(result, dict) else []
    for d in devices:
        if not isinstance(d, dict):
            continue
        kind = find(d, "deviceType") or ""
        product = find(d, "productType") or find(d, "marketingName") or ""
        if kind.lower() != "iphone" and not product.startswith("iPhone"):
            continue
        if str(find(d, "reality") or "").lower() == "simulated":
            continue  # devicectl lists the Simulator's devices too (hardwareProperties.reality); only a real phone counts
        name = None
        for scope in ("deviceProperties", "properties"):
            if isinstance(d.get(scope), dict) and isinstance(d[scope].get("name"), str):
                name = d[scope]["name"]
                break
        name = name or find(d, "name")
        print("\t".join(clean(x) for x in (
            d.get("identifier") or find(d, "identifier"), name, find(d, "udid"),
            find(d, "pairingState"), find(d, "tunnelState"), find(d, "developerModeStatus"))))
else:
    print(clean(find(result, "developerModeStatus")))
PY
}

lower() { printf '%s' "$1" | tr 'A-Z' 'a-z'; }

echo "Installing the iPhone app (team $team)"
echo

# 2. The device.
echo "Looking for your iPhone"
list_cmd=(xcrun devicectl list devices --json-output "$work/devices.json")
if [ "$dry" -eq 1 ]; then echo "  (read-only) ${list_cmd[*]}"; fi
"${list_cmd[@]}" >"$work/list.out" 2>&1 || { cat "$work/list.out" >&2; die "could not list devices. Open Xcode once so it can finish its setup, then run this again."; }
phones="$(parse_json devices "$work/devices.json")" || die "could not read the device list (devicectl's JSON had an unexpected shape)"
[ -n "$phones" ] || die "no iPhone found. Plug the phone into this Mac with a cable, unlock it, and run this again."

count="$(printf '%s\n' "$phones" | wc -l | tr -d ' ')"
show_phones() { printf '%s\n' "$phones" | while IFS=$'\t' read -r i n u _; do echo "  $n  (identifier $i, UDID $u)"; done; }

pick=""
if [ -n "$want" ]; then
  pick="$(printf '%s\n' "$phones" | awk -F'\t' -v w="$want" '$1 == w || $2 == w || $3 == w { print; exit }')"
  if [ -z "$pick" ]; then
    echo "install-iphone: no iPhone matches --device $want. These are connected:" >&2
    show_phones >&2
    exit 1
  fi
elif [ "$count" -gt 1 ]; then
  # devicectl also lists phones that were paired once and are not here now (tunnel "unavailable"). When exactly one phone is
  # reachable, that is the one plugged in: use it.
  reachable="$(printf '%s\n' "$phones" | awk -F'\t' 'tolower($5) != "unavailable"')"
  if [ -n "$reachable" ] && [ "$(printf '%s\n' "$reachable" | wc -l | tr -d ' ')" -eq 1 ]; then
    pick="$reachable"
  else
    echo "More than one iPhone is known to this Mac:" >&2
    show_phones >&2
    die "pick one: run this again with --device followed by its identifier, UDID or name"
  fi
else
  pick="$phones"
fi
IFS=$'\t' read -r dev_id dev_name dev_udid pairing tunnel devmode <<<"$pick"
echo "  Using $dev_name"

case "$(lower "$pairing")" in
  -|paired) ;;
  *) die "$dev_name is not paired with this Mac. Unlock the phone and tap Trust when it asks \"Trust This Computer?\", enter the passcode, then run this again." ;;
esac
case "$(lower "$tunnel")" in
  unavailable) die "$dev_name is paired but this Mac cannot reach it. Plug it in with a cable, unlock it, and run this again." ;;
esac

if [ "$devmode" = "-" ]; then
  details_cmd=(xcrun devicectl device info details --device "$dev_id" --json-output "$work/details.json")
  if [ "$dry" -eq 1 ]; then echo "  (read-only) ${details_cmd[*]}"; fi
  if "${details_cmd[@]}" >"$work/details.out" 2>&1; then
    devmode="$(parse_json mode "$work/details.json" 2>/dev/null || echo -)"
  fi
fi
case "$(lower "$devmode")" in
  enabled) ;;
  -) echo "  Could not read whether Developer Mode is on. Carrying on; if the install fails, turn it on (Settings, Privacy & Security, Developer Mode)." ;;
  *) die "Developer Mode is off on $dev_name. On the phone: Settings, Privacy & Security, Developer Mode, switch it on. The phone restarts; after it does, unlock it, tap Turn On, enter the passcode, and run this again." ;;
esac
echo

# 3. Build.
scheme="MidstoryiOS"; bundle_id="org.midstory.Midstory.iphone"
build_cmd=(xcodebuild -project "$apple/Midstory.xcodeproj" -scheme "$scheme" -configuration Debug
  -destination "platform=iOS,id=$dev_id" -derivedDataPath "$derived" -onlyUsePackageVersionsFromResolvedFile
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration CODE_SIGN_STYLE=Automatic "DEVELOPMENT_TEAM=$team" -quiet build)
app="$derived/Build/Products/Debug-iphoneos/Midstory.app"
install_cmd=(xcrun devicectl device install app --device "$dev_id" "$app")
launch_cmd=(xcrun devicectl device process launch --device "$dev_id" "$bundle_id")
embeds_watch=0
if grep -q "Embed Watch Content" "$apple/Midstory.xcodeproj/project.pbxproj" 2>/dev/null; then embeds_watch=1; fi

if [ "$dry" -eq 1 ]; then
  echo "Dry run: nothing below is run."
  echo "  1. build:   ${build_cmd[*]}"
  echo "  2. install: ${install_cmd[*]}"
  if [ "$launch" -eq 1 ]; then echo "  3. launch:  ${launch_cmd[*]}"; else echo "  3. launch:  skipped (--no-launch)"; fi
else
  echo "Building the app for $dev_name (the first build can take a few minutes; Xcode registers the phone with your team and makes the profile)"
  mkdir -p "$derived"
  if ! "${build_cmd[@]}" >"$work/build.log" 2>&1; then
    tail -n 25 "$work/build.log" >&2
    if grep -qiE "no accounts|no account" "$work/build.log"; then
      die "the build failed because no Apple account is signed in to Xcode. Open Xcode, Settings, Accounts, add your Apple ID (the one with your developer team), then run this again."
    fi
    die "the build failed (the end of its log is above)"
  fi
  [ -d "$app" ] || die "the build made no app at $app"

  # 4. Install and launch.
  echo "Installing on $dev_name"
  "${install_cmd[@]}" || die "the install failed. If it says the phone is locked, unlock it; if it says Developer Mode, turn it on (Settings, Privacy & Security, Developer Mode)."
  if [ "$launch" -eq 1 ]; then
    echo "Opening the app"
    "${launch_cmd[@]}" || die "the app is installed but would not open. On a first install the phone must trust you as the developer: Settings, General, VPN & Device Management, tap your Apple ID under Developer App, Trust. Then open Midstory from the home screen."
  fi
fi

echo
echo "On the phone, the first time: if it says \"Untrusted Developer\", go to Settings, General, VPN & Device Management, tap your Apple ID under Developer App, and tap Trust."
if [ "$embeds_watch" -eq 1 ]; then
  echo "The watch app rides inside the iPhone app. It installs on your paired Apple Watch from the Watch app on the phone (My Watch, scroll to Midstory, Install), or by itself if automatic app install is on. The watch needs Developer Mode too (Settings, Privacy & Security, Developer Mode on the watch; it restarts)."
fi
if [ "$dry" -eq 1 ]; then echo "That was a dry run: nothing was built or installed."; fi

#!/usr/bin/env bash
# Archive the iPhone app (the Watch app rides inside it), export it for App Store Connect, and, only with --upload, send it to
# TestFlight. For the maintainer, at the Mac, with an Apple ID in Xcode that belongs to the developer team.
#
# Usage: upload-iphone.sh [--dry-run] [--upload] [--team ID] [--out DIR]
#   --dry-run   print every command and change nothing. It still reads the team file, the git status and the version settings,
#               and stops on a problem as the real run would.
#   --upload    after the archive, send the build to App Store Connect (`destination` upload in a temporary copy of
#               ExportOptions-iphone.plist). WITHOUT it nothing is sent: the .ipa is only exported into --out for checking.
#   --team ID   the Apple team ID. Default: DEVELOPMENT_TEAM in apps/apple/Signing.local.xcconfig (signing-setup.sh makes it).
#               The team is never written into the repository: it goes into a temporary copy of the export options.
#   --out DIR   where the archive and the .ipa go. Default: apps/apple/build/iphone
# Before anything is built it refuses to start unless the checkout is exactly what git shows (`git status --porcelain` empty), and
# unless the iPhone app, the Watch app and the Mac app all carry one version and one build number in the Xcode project (the numbers
# tools/release.py sets) and that version is the package's. It signs with Xcode's automatic signing, using the Apple account Xcode
# is signed in to (-allowProvisioningUpdates), and never touches the keychain itself.
# Steps: archive the MidstoryiOS scheme for a generic iOS device in Release; export it with ExportOptions-iphone.plist
# (method app-store-connect); with --upload the export step sends the build to App Store Connect.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"
apple="$sl_apple"
repo="$(cd "$apple/../.." && pwd -P)"

die() { echo "upload-iphone: $*" >&2; exit 1; }

dry=0; upload=0; team=""; out="$apple/build/iphone"
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1; shift ;;
    --upload) upload=1; shift ;;
    --team) [ $# -ge 2 ] || die "--team needs an ID"; team="$2"; shift 2 ;;
    --out) [ $# -ge 2 ] || die "--out needs a folder"; out="$2"; shift 2 ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

command -v xcodebuild >/dev/null 2>&1 || die "xcodebuild is not installed (this needs Xcode)"

echo "1. The tree"
git -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$repo is not a git checkout, so what the build would take cannot be checked"
st="$(git -C "$repo" status --porcelain)" || die "git status failed"
[ -z "$st" ] || die "the tree is not clean, so the build would take files git does not show as committed. Commit, stash or delete these (git status --porcelain):
$(printf '%s\n' "$st" | head -10)"
echo "   clean"

echo "2. The version (iPhone, Watch and Mac must agree)"
pbx="$apple/Midstory.xcodeproj/project.pbxproj"
versions="$(sed -n 's/.*MARKETING_VERSION = \([^;[:space:]]*\);.*/\1/p' "$pbx" | sort -u)"
builds="$(sed -n 's/.*CURRENT_PROJECT_VERSION = \([^;[:space:]]*\);.*/\1/p' "$pbx" | sort -u)"
[ -n "$versions" ] && [ -n "$builds" ] || die "no MARKETING_VERSION or CURRENT_PROJECT_VERSION in the Xcode project"
[ "$(printf '%s\n' "$versions" | wc -l | tr -d ' ')" -eq 1 ] || die "the Xcode project has more than one MARKETING_VERSION ($(printf '%s' "$versions" | tr '\n' ' ')); the iPhone, Watch and Mac apps must match. tools/release.py sets them together."
[ "$(printf '%s\n' "$builds" | wc -l | tr -d ' ')" -eq 1 ] || die "the Xcode project has more than one CURRENT_PROJECT_VERSION ($(printf '%s' "$builds" | tr '\n' ' ')); the iPhone, Watch and Mac apps must match. tools/release.py sets them together."
pkg="$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' "$repo/midstory/__init__.py" | head -1)"
[ "$pkg" = "$versions" ] || die "the apps are version $versions but the Midstory package is version ${pkg:-unknown}. Run tools/release.py so they agree."
echo "   version $versions, build $builds (the Mac's, the iPhone's and the Watch's)"

echo "3. The team"
[ -n "$team" ] || team="$(sl_local_team)"
[ -n "$team" ] || die "no team ID. Run apps/apple/scripts/signing-setup.sh, or pass --team ID (it is in your Apple developer account, under Membership details)."
sl_valid_team "$team" || die "the team ID must be 10 upper-case letters or digits"
echo "   team $team"

quote() { local a; for a in "$@"; do printf '%q ' "$a"; done; }
say() { echo "+ $(quote "$@")"; }
step() { say "$@"; [ "$dry" -eq 1 ] || "$@"; }

tmp=""
if [ "$dry" -eq 1 ]; then
  echo "Dry run: nothing below is run, and nothing is created or changed."
  tmp="<a temporary folder>"
else
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/midstory-iphone.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
fi
archive="$out/Midstory-$versions.xcarchive"
export_dir="$out/export-$versions"
options="$tmp/ExportOptions.plist"

echo "4. Archive (Release, generic iOS device, automatic signing with the account Xcode is signed in to)"
[ "$dry" -eq 1 ] || mkdir -p "$out"
step xcodebuild -project "$apple/Midstory.xcodeproj" -scheme MidstoryiOS -configuration Release -destination "generic/platform=iOS" \
  -archivePath "$archive" -onlyUsePackageVersionsFromResolvedFile -allowProvisioningUpdates \
  CODE_SIGN_STYLE=Automatic "DEVELOPMENT_TEAM=$team" archive

echo "5. Export options (a temporary copy with your team in it; the one in the repository names no team)"
dest="export"; [ "$upload" -eq 0 ] || dest="upload"
step cp "$here/ExportOptions-iphone.plist" "$options"
step plutil -replace teamID -string "$team" "$options"
step plutil -replace destination -string "$dest" "$options"

if [ "$upload" -eq 1 ]; then
  echo "6. Export and UPLOAD to App Store Connect (--upload was given)"
else
  echo "6. Export the .ipa into $export_dir (no --upload: nothing is sent)"
fi
step xcodebuild -exportArchive -archivePath "$archive" -exportOptionsPlist "$options" -exportPath "$export_dir" -allowProvisioningUpdates

if [ "$dry" -eq 1 ]; then echo "Dry run done: nothing was changed."; exit 0; fi
if [ "$upload" -eq 1 ]; then
  echo "Done: version $versions ($builds) was sent to App Store Connect. It shows under TestFlight once Apple has processed it (minutes to an hour). docs/releasing.md says what to do next."
else
  echo "Done: $export_dir (nothing was sent). To send it: run this again with --upload."
fi

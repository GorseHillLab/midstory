#!/usr/bin/env bash
# Build, sign, check, notarize and zip the Mac app. For the maintainer, at the Mac, with a Developer ID certificate.
#
# Usage: release-mac.sh [--dry-run] [--team ID] [--notary-profile NAME] [--out DIR] [--runtime DIR] [--no-profile-check]
#                       [--appcast DIR [--ed-key-file FILE]]
#   --dry-run          print every command it would run and change nothing (it still reads the team file and the keychain's
#                      list of identities, and stops on a missing one, as the real run would).
#   --team ID          the Apple team ID. Default: DEVELOPMENT_TEAM in apps/apple/Signing.local.xcconfig (signing-setup.sh makes it).
#   --notary-profile   the notarytool keychain profile. Default: midstory-notary. Made once with `xcrun notarytool store-credentials`.
#   --out DIR          where Midstory.app, the zip and the build record go. Default: apps/apple/build/release
#   --runtime DIR      the runtime build-runtime.sh made, passed to build-mac.sh (its default: apps/apple/build/runtime)
#   --no-profile-check do not look for the profile in the keychain first (if signing-setup.sh cannot see a profile you made).
#   --appcast DIR      after the zip, sign it with Sparkle's sign_update and add it to DIR/appcast.xml (make-appcast.sh; the zip is
#                      copied there too). With no --ed-key-file the key comes from your keychain (made once by generate_keys).
#   --ed-key-file FILE a file holding the private EdDSA key, for the appcast step (tests; or a key kept outside the keychain).
# Steps: build the Release app as build-mac.sh does (the runtime copied in, this tree's wheel installed); find the
# "Developer ID Application" identity for the team in the keychain (read-only); sign every nested Mach-O file, then the app, with
# `--options runtime --timestamp` and the entitlements in Entitlements/entitlements.map; check-signing.sh; zip for Apple and
# `notarytool submit --wait`; `stapler staple`; `spctl --assess`; the final zip (`ditto -c -k --keepParent`); and a short build
# record beside it (version, commit, package hash, team, zip hash).
# It never imports or creates a certificate, never changes a keychain or its search list, and never passes
# -allowProvisioningUpdates. A missing team, identity or profile stops it before anything changes, naming the step that fixes it.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"
apple="$sl_apple"

die() { echo "release-mac: $*" >&2; exit 1; }

appcast=""; edkey=""
dry=0; team=""; profile="midstory-notary"; out="$apple/build/release"; runtime=""; profile_check=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1; shift ;;
    --team) [ $# -ge 2 ] || die "--team needs an ID"; team="$2"; shift 2 ;;
    --notary-profile) [ $# -ge 2 ] || die "--notary-profile needs a name"; profile="$2"; shift 2 ;;
    --out) [ $# -ge 2 ] || die "--out needs a folder"; out="$2"; shift 2 ;;
    --runtime) [ $# -ge 2 ] || die "--runtime needs a folder"; runtime="$2"; shift 2 ;;
    --no-profile-check) profile_check=0; shift ;;
    --appcast) [ $# -ge 2 ] || die "--appcast needs a folder"; appcast="$2"; shift 2 ;;
    --ed-key-file) [ $# -ge 2 ] || die "--ed-key-file needs a file"; edkey="$2"; shift 2 ;;
    -h|--help) sed -n '2,23p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ -z "$edkey" ] || [ -n "$appcast" ] || die "--ed-key-file only goes with --appcast"
[ -z "$edkey" ] || [ -f "$edkey" ] || die "no key file at $edkey"
edargs=(); [ -z "$edkey" ] || edargs=(--ed-key-file "$edkey")

# ---- before anything changes: the team, the identity and the profile ----------------------------------------------------
setup="apps/apple/scripts/signing-setup.sh"
[ -n "$team" ] || team="$(sl_local_team)"
[ -n "$team" ] || die "no team ID. Run $setup, or pass --team ID (it is in your Apple developer account, under Membership details)."
sl_valid_team "$team" || die "the team ID must be 10 upper-case letters or digits"
identity="$(sl_identity "Developer ID Application" "$team")"
[ -n "$identity" ] || die "no \"Developer ID Application\" identity for team $team in your keychain. In Xcode: Settings, Accounts, Manage Certificates, + , Developer ID Application. Then run $setup --check."
if [ "$profile_check" -eq 1 ] && ! sl_notary_profile_exists "$profile"; then
  die "no notarytool profile called $profile in your keychain. Make it once: xcrun notarytool store-credentials $profile (it asks for your Apple ID and an app-specific password). Or pass --notary-profile NAME."
fi
identity_name="$(sl_identity_name "$identity")"
echo "Team $team, identity ${identity_name:-$identity}, notary profile $profile"

# ---- commands --------------------------------------------------------------------------------------------------------------
quote() { local a; for a in "$@"; do printf '%q ' "$a"; done; }
say() { echo "+ $(quote "$@")"; }
# Print a command; run it unless this is a dry run.
step() { say "$@"; [ "$dry" -eq 1 ] || "$@"; }

build_script="${MIDSTORY_RELEASE_BUILD:-$here/build-mac.sh}"   # the environment variable is for the tests
app="$out/Midstory.app"
build_args=(--out "$out")
[ -z "$runtime" ] || build_args+=(--runtime "$runtime")

if [ "$dry" -eq 1 ]; then
  echo "Dry run: nothing below is run, and nothing is created or changed."
else
  mkdir -p "$out"
  out="$(cd "$out" && pwd -P)"
  app="$out/Midstory.app"
  build_args=(--out "$out")
  [ -z "$runtime" ] || build_args+=(--runtime "$runtime")
fi

echo "1. Build"
step "$build_script" "${build_args[@]}"

echo "2. Sign, nested files first, then the app"
if [ "$dry" -eq 1 ]; then
  say codesign --force --options runtime --timestamp --sign "$identity" "<each Mach-O file in the app, deepest first>"
  while read -r pattern file; do
    case "$pattern" in ''|'#'*) continue ;; esac
    say codesign --force --options runtime --timestamp --entitlements "$apple/Entitlements/$file" --sign "$identity" "<Mach-O files matching $pattern>"
  done <"$sl_map"
  say codesign --force --options runtime --timestamp --sign "$identity" "<each nested .framework, .xpc and .app bundle, deepest first>"
  say codesign --force --options runtime --timestamp --sign "$identity" "$app"
else
  [ -d "$app" ] || die "the build made no $app"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    rel="${f#"$app"/}"
    ents="$(sl_entitlements_for "$rel")"
    if [ -n "$ents" ]; then
      step codesign --force --options runtime --timestamp --entitlements "$ents" --sign "$identity" "$f"
    else
      step codesign --force --options runtime --timestamp --sign "$identity" "$f"
    fi
  done < <(sl_macho_files "$app")
  while IFS= read -r b; do
    [ -n "$b" ] || continue
    step codesign --force --options runtime --timestamp --sign "$identity" "$b"
  done < <(sl_nested_bundles "$app")
  step codesign --force --options runtime --timestamp --sign "$identity" "$app"
fi

echo "3. Check the signing"
step "$here/check-signing.sh" "$app" --team "$team"

tmp=""
if [ "$dry" -eq 0 ]; then tmp="$(mktemp -d "${TMPDIR:-/tmp}/midstory-release.XXXXXX")"; trap 'rm -rf "$tmp"' EXIT; fi
notary_zip="${tmp:-<a temporary folder>}/Midstory-notarize.zip"

echo "4. Notarize"
step ditto -c -k --keepParent "$app" "$notary_zip"
say xcrun notarytool submit "$notary_zip" --keychain-profile "$profile" --wait
if [ "$dry" -eq 0 ]; then
  # --wait ends when Apple has decided; the verdict is in the text, so it is checked there and not only in the exit status.
  xcrun notarytool submit "$notary_zip" --keychain-profile "$profile" --wait 2>&1 | tee "$tmp/notary.out" || true
  grep -qE '^[[:space:]]*status:[[:space:]]*Accepted' "$tmp/notary.out" \
    || die "Apple did not accept the app. Read why with: xcrun notarytool log <the id above> --keychain-profile $profile"
fi

echo "5. Staple and assess"
step xcrun stapler staple "$app"
step xcrun stapler validate "$app"
step spctl --assess --type execute --verbose=4 "$app"

echo "6. Zip and record"
if [ "$dry" -eq 1 ]; then
  version="<version>"
else
  version="$(plutil -extract CFBundleShortVersionString raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || version="unknown"
fi
zip="$out/Midstory-$version.zip"
record="$out/Midstory-$version.build.txt"
step ditto -c -k --keepParent "$app" "$zip"
if [ "$dry" -eq 1 ]; then
  echo "+ write $record (version, commit, package hash, team, zip hash)"
  if [ -n "$appcast" ]; then
    echo "7. Appcast"
    say "$here/make-appcast.sh" --zip "$zip" --dir "$appcast" --version "<version>" --build "<build>" "${edargs[@]+"${edargs[@]}"}"
  fi
  echo "Dry run done: nothing was changed."
  exit 0
fi

sha_tool() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$@"; else sha256sum "$@"; fi; }
stamp="$app/Contents/Resources/midstory-build.json"
jget() { sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" "$stamp" 2>/dev/null | head -1; }
{
  echo "Midstory $version (Mac, Developer ID, notarized)"
  echo "commit: $(jget commit)"
  echo "package_sha256: $(jget package_sha256)"
  echo "team: $team"
  echo "zip: $(basename "$zip")"
  echo "zip_sha256: $(sha_tool "$zip" | cut -d' ' -f1)"
} >"$record"
echo "Done: $zip"
echo "Record: $record"

if [ -n "$appcast" ]; then
  echo "7. Appcast"
  build_number="$(plutil -extract CFBundleVersion raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || die "the app has no CFBundleVersion"
  minos="$(plutil -extract LSMinimumSystemVersion raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || minos="14.0"
  step "$here/make-appcast.sh" --zip "$zip" --dir "$appcast" --version "$version" --build "$build_number" --min-os "$minos" "${edargs[@]+"${edargs[@]}"}"
fi

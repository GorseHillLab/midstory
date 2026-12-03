#!/usr/bin/env bash
# Build, sign, check, notarize and zip the Mac app. For the maintainer, at the Mac, with a Developer ID certificate.
#
# Usage: release-mac.sh [--dry-run] [--team ID] [--notary-profile NAME] [--out DIR] [--no-profile-check]
#                       [--appcast DIR] [--ed-key-file FILE] [--no-updates]
#   --dry-run          print every command it would run and change nothing (it still reads the team file and the keychain's
#                      list of identities, and stops on a missing one, as the real run would).
#   --team ID          the Apple team ID. Default: DEVELOPMENT_TEAM in apps/apple/Signing.local.xcconfig (signing-setup.sh makes it).
#   --notary-profile   the notarytool keychain profile. Default: midstory-notary. Made once with `xcrun notarytool store-credentials`.
#   --out DIR          where Midstory.app, the zip and the build record go. Default: apps/apple/build/release
#   --no-profile-check do not check the notary profile first (the check is one read-only `notarytool history` call to Apple).
#   --appcast DIR      after the zip, sign it with Sparkle's sign_update and add it to DIR/appcast.xml (make-appcast.sh; the zip is
#                      copied there too). With no --ed-key-file the key comes from your keychain (made once by generate_keys).
#   --ed-key-file FILE a file holding the private EdDSA key (tests; or a key kept outside the keychain). It is the key the app's
#                      public key is checked against, and the one the appcast step signs with. Without it the key comes from the
#                      keychain's `midstory` account.
#   --no-updates       sign and notarize a build that can never update itself, before there is an update key and a feed host. It
#                      is accepted only when the built app has no feed address and no public key at all (with either one set,
#                      the full check below runs instead, so the way out is the update key, not this flag), never with --appcast or
#                      --ed-key-file, and the build record says "updates: off".
# Every release with updates on proves that the signing key's public half is the app's public key (make-appcast.sh --check-app):
# a well-formed key that matches nothing is refused. The build record then says "updates: on", the feed address and the public key.
# Before anything is built it refuses to start unless the checkout is exactly what git shows: `git status --porcelain` empty, no
# ignored file under apps/apple/Mac, MidstoryKit, iOS, midstory, modules or demo (two kinds do not count: a __pycache__ folder
# under midstory/, which the wheel leaves out and the install compiles afresh, and SwiftPM's own MidstoryKit/.build, which no build
# reads as source; modules/ and demo/ hold no Python and are copied into the package whole, so a cache there is refused), and
# Signing.local.xcconfig holding nothing but comments and DEVELOPMENT_TEAM, SPARKLE_FEED_URL and SPARKLE_PUBLIC_KEY settings. The
# dry run checks and reports these too. The test overrides (MIDSTORY_RUNTIME_PIN, PYTHON, MIDSTORY_SIGNING_LOCAL, and the stand-in
# scripts) are dropped unless MIDSTORY_TESTING=1 is set, and the record says "test_overrides: on" when it was.
# Everything is built, signed, notarized and stapled inside a private temporary folder; the stapled app, the zip and the record
# are moved into --out only at the end.
# Steps: build a fresh runtime from the pinned Python archive (build-runtime.sh, its hash checked) into a temporary folder, and the
# Release app into a temporary derived-data folder (build-mac.sh: the runtime copied in, this tree's wheel installed), so that nothing
# left in the reused, git-ignored apps/apple/build folders can be signed and shipped (both temporary folders are removed at the end;
# the build resolves the pinned Sparkle package again, and the runtime step downloads the pinned archive); read the feed address
# and public key out of the built app and stop unless they are usable and the signing key matches (make-appcast.sh --check-app);
# take Sparkle's XPC services out (an app with no sandbox never uses them); find the
# "Developer ID Application" identity for the team in the keychain (read-only); sign every nested Mach-O file, then the app, with
# `--options runtime --timestamp` and the entitlements in Entitlements/entitlements.map; check-signing.sh; zip for Apple and
# `notarytool submit --wait`; `stapler staple`; `spctl --assess`; the final zip (`ditto -c -k --norsrc --noextattr --keepParent`);
# and a short build record beside it (version, commit, package hash, team, updates, zip hash).
# The zips carry no extended attributes or resource forks. With them, ditto stores macOS `._` files beside the framework's
# symlinks; Finder's unzip leaves those as stray files, which breaks Sparkle.framework's seal, and Gatekeeper then refuses the app
# ("Midstory" Not Opened). The release refuses a final zip that holds any `._` or __MACOSX entry.
# It never imports or creates a certificate, never changes a keychain or its search list, and never passes
# -allowProvisioningUpdates. A missing team, identity or profile stops it before anything changes, naming the step that fixes it.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# The test overrides count only with the test switch. Without it they are dropped here, before the library reads them.
testing=0; [ "${MIDSTORY_TESTING:-}" != "1" ] || testing=1
if [ "$testing" -eq 0 ]; then unset MIDSTORY_RUNTIME_PIN PYTHON MIDSTORY_SIGNING_LOCAL MIDSTORY_REPO_ROOT; fi
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"
apple="$sl_apple"
repo="$(cd "$apple/../.." && pwd -P)"
[ "$testing" -eq 0 ] || repo="${MIDSTORY_REPO_ROOT:-$repo}"   # tests point this at a temporary git repository

die() { echo "release-mac: $*" >&2; exit 1; }

appcast=""; edkey=""; noupdates=0
dry=0; team=""; profile="midstory-notary"; out="$apple/build/release"; profile_check=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) dry=1; shift ;;
    --team) [ $# -ge 2 ] || die "--team needs an ID"; team="$2"; shift 2 ;;
    --notary-profile) [ $# -ge 2 ] || die "--notary-profile needs a name"; profile="$2"; shift 2 ;;
    --out) [ $# -ge 2 ] || die "--out needs a folder"; out="$2"; shift 2 ;;
    --runtime) die "a release builds its own runtime from the pinned archive; --runtime is not accepted" ;;
    --no-profile-check) profile_check=0; shift ;;
    --appcast) [ $# -ge 2 ] || die "--appcast needs a folder"; appcast="$2"; shift 2 ;;
    --ed-key-file) [ $# -ge 2 ] || die "--ed-key-file needs a file"; edkey="$2"; shift 2 ;;
    --no-updates) noupdates=1; shift ;;
    -h|--help) sed -n '2,45p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ "$noupdates" -eq 0 ] || [ -z "$appcast" ] || die "--no-updates makes a build that cannot update, so it does not go with --appcast"
[ "$noupdates" -eq 0 ] || [ -z "$edkey" ] || die "--no-updates makes a build that cannot update, so it has no signing key to check and does not go with --ed-key-file"
[ -z "$edkey" ] || [ -f "$edkey" ] || die "no key file at $edkey"
edargs=(); [ -z "$edkey" ] || edargs=(--ed-key-file "$edkey")

# ---- before anything is built: the inputs git does not show --------------------------------------------------------------------
# The build takes whatever is in the tree. A release must be exactly what git shows: nothing changed, nothing untracked, no ignored
# file in a folder the build reads, and no setting in the local signing file beyond the team and the update settings.
inputs_ok() {
  local st ign bad
  git -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$repo is not a git checkout, so what the build would take cannot be checked"
  st="$(git -C "$repo" status --porcelain)" || die "git status failed"
  [ -z "$st" ] || die "the tree is not clean, so the build would take files git does not show as committed. Commit, stash or delete these (git status --porcelain):
$(printf '%s\n' "$st" | head -10)"
  ign="$(git -C "$repo" ls-files --others --ignored --exclude-standard -- apps/apple/Mac apps/apple/MidstoryKit apps/apple/iOS midstory modules demo | grep -Ev '^midstory/(.*/)?__pycache__/|^apps/apple/MidstoryKit/\.build/' | head -10 || true)"
  [ -z "$ign" ] || die "ignored files sit in folders the build reads, so the build would take files git never shows. Delete them (git clean -fdX on those folders, after looking at the list):
$ign"
  if [ -f "$sl_local_file" ]; then
    bad="$(grep -nEv '^[[:space:]]*($|//|(DEVELOPMENT_TEAM|SPARKLE_FEED_URL|SPARKLE_PUBLIC_KEY)[[:space:]]*=)' "$sl_local_file" | cut -d: -f1 | head -10 | tr '\n' ' ' || true)"
    [ -z "$bad" ] || die "$(basename "$sl_local_file") holds more than a release may take (line(s) $bad). Only comments, blank lines and DEVELOPMENT_TEAM, SPARKLE_FEED_URL and SPARKLE_PUBLIC_KEY settings are allowed, and an #include is not. Take the other lines out for the release."
  fi
  echo "Inputs: the tree is clean, no ignored file in the folders the build reads, and $(basename "$sl_local_file") holds only the team and update settings"
}
inputs_ok

# ---- before anything changes: the team, the identity and the profile ----------------------------------------------------
setup="apps/apple/scripts/signing-setup.sh"
[ -n "$team" ] || team="$(sl_local_team)"
[ -n "$team" ] || die "no team ID. Run $setup, or pass --team ID (it is in your Apple developer account, under Membership details)."
sl_valid_team "$team" || die "the team ID must be 10 upper-case letters or digits"
identity="$(sl_identity "Developer ID Application" "$team")"
[ -n "$identity" ] || die "no \"Developer ID Application\" identity for team $team in your keychain. In Xcode: Settings, Accounts, Manage Certificates, + , Developer ID Application. Then run $setup --check."
if [ "$profile_check" -eq 1 ] && ! sl_notary_profile_exists "$profile"; then
  die "notarytool cannot read a profile called $profile. If you made it already, the Mac's screen may be locked (notarytool cannot read its sign-in then): unlock it and run this again. Otherwise make it once: xcrun notarytool store-credentials $profile (it asks for your Apple ID and an app-specific password). Or pass --notary-profile NAME."
fi
identity_name="$(sl_identity_name "$identity")"
echo "Team $team, identity ${identity_name:-$identity}, notary profile $profile"

# ---- commands --------------------------------------------------------------------------------------------------------------
quote() { local a; for a in "$@"; do printf '%q ' "$a"; done; }
say() { echo "+ $(quote "$@")"; }
# Print a command; run it unless this is a dry run.
step() { say "$@"; [ "$dry" -eq 1 ] || "$@"; }

# The two scripts a release runs to build. A test may name stand-ins, but only when MIDSTORY_TESTING=1 is also set; a real release
# ignores these variables.
build_script="$here/build-mac.sh"; runtime_script="$here/build-runtime.sh"
if [ "${MIDSTORY_TESTING:-}" = "1" ]; then
  build_script="${MIDSTORY_RELEASE_BUILD:-$build_script}"; runtime_script="${MIDSTORY_RELEASE_RUNTIME:-$runtime_script}"
fi
tmp=""
if [ "$dry" -eq 1 ]; then
  echo "Dry run: nothing below is run, and nothing is created or changed."
else
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/midstory-release.XXXXXX")"
  tmp="$(cd "$tmp" && pwd -P)"
  trap 'rm -rf "$tmp"' EXIT
fi
work="${tmp:-<a temporary folder>}"
# Build, sign, notarize and staple in the private temporary folder; only the finished files are moved into --out, at the end.
stage="$work/stage"
app="$stage/Midstory.app"
[ "$dry" -eq 1 ] || mkdir -p "$stage"

echo "1. Build, from the pinned archive and in new temporary folders (the app is built and signed in $stage)"
step "$runtime_script" --out "$work/runtime"
step "$build_script" --out "$stage" --runtime "$work/runtime" --derived "$work/DerivedData"
if [ "$dry" -eq 0 ]; then [ -d "$app" ] || die "the build made no $app"; fi

echo "1b. The app's update feed and public key, and the signing key"
sparkle_args=()
if [ -z "${MIDSTORY_SPARKLE_BIN:-}" ] && [ -d "$work/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin" ]; then
  sparkle_args=(--sparkle-bin "$work/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin")
fi
if [ "$noupdates" -eq 1 ]; then
  # Updates off: allowed only for an app built with no feed address and no public key. A half-set or wrong pair is not waved
  # through here.
  if [ "$dry" -eq 1 ]; then
    say plutil -extract SUFeedURL raw "$app/Contents/Info.plist"
    say plutil -extract SUPublicEDKey raw "$app/Contents/Info.plist"
  else
    feedurl="$(plutil -extract SUFeedURL raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || feedurl=""
    pubkey="$(plutil -extract SUPublicEDKey raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || pubkey=""
    [ -z "$feedurl" ] && [ -z "$pubkey" ] \
      || die "--no-updates is only for an app built with no update feed and no public key, and this one has one set (SPARKLE_FEED_URL or SPARKLE_PUBLIC_KEY in Signing.local.xcconfig). Take both out of that file and build again, or release with updates on, which proves the update signing key matches the app's key."
  fi
  echo "Updates are OFF in this build: it will never check for or install an update. Do not hand it out widely."
else
  # Updates on (the default): the feed is https, the key is well formed, and the signing key's public half IS the app's key.
  step "$here/make-appcast.sh" --check-app "$app" "${edargs[@]+"${edargs[@]}"}" "${sparkle_args[@]+"${sparkle_args[@]}"}"
fi

echo "2. Sign, nested files first, then the app"
if [ "$dry" -eq 1 ]; then
  say rm -rf "$app/Contents/Frameworks/Sparkle.framework/Versions/<each>/XPCServices"
  say codesign --force --options runtime --timestamp --sign "$identity" "<each Mach-O file in the app, deepest first>"
  while read -r pattern file; do
    case "$pattern" in ''|'#'*) continue ;; esac
    say codesign --force --options runtime --timestamp --entitlements "$apple/Entitlements/$file" --sign "$identity" "<Mach-O files matching $pattern>"
  done <"$sl_map"
  say codesign --force --options runtime --timestamp --sign "$identity" "<each nested .framework, .xpc and .app bundle, deepest first>"
  say codesign --force --options runtime --timestamp --sign "$identity" "$app"
else
  sl_strip_sparkle_xpc "$app"
  [ -z "$(find "$app" -name '*.xpc' -path '*Sparkle.framework*' -print -quit)" ] || die "Sparkle's XPC services are still in the app"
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

notary_zip="${tmp:-<a temporary folder>}/Midstory-notarize.zip"
zipflags=(-c -k --norsrc --noextattr --keepParent)  # no ._ files: see the note at the top

echo "4. Notarize"
step ditto "${zipflags[@]}" "$app" "$notary_zip"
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

echo "6. Zip and record (in the temporary folder)"
if [ "$dry" -eq 1 ]; then
  version="<version>"
else
  version="$(plutil -extract CFBundleShortVersionString raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || version="unknown"
fi
zip="$stage/Midstory-$version.zip"
record="$stage/Midstory-$version.build.txt"
final_zip="$out/Midstory-$version.zip"; final_record="$out/Midstory-$version.build.txt"
step ditto "${zipflags[@]}" "$app" "$zip"
if [ "$dry" -eq 0 ] && { unzip -Z1 "$zip" 2>/dev/null || true; } | grep -qE '(^|/)\._|^__MACOSX/'; then
  die "the zip holds macOS ._ files; Finder's unzip would leave them in the app and Gatekeeper would refuse it"
fi
if [ "$dry" -eq 1 ]; then
  echo "+ write $record (version, commit, package hash, team, $([ "$noupdates" -eq 0 ] && echo 'updates: on, feed, public_key' || echo 'updates: off')$([ "$testing" -eq 0 ] || echo ', test_overrides: on'), zip hash)"
  echo "7. Move the stapled app, the zip and the record into $out"
  say mv "$app" "$out/Midstory.app"
  say mv "$zip" "$final_zip"
  say mv "$record" "$final_record"
  if [ -n "$appcast" ]; then
    echo "8. Appcast"
    say "$here/make-appcast.sh" --zip "$final_zip" --dir "$appcast" --version "<version>" --build "<build>" "${edargs[@]+"${edargs[@]}"}" "${sparkle_args[@]+"${sparkle_args[@]}"}"
  fi
  echo "Dry run done: nothing was changed."
  exit 0
fi

sha_tool() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$@"; else sha256sum "$@"; fi; }
stamp="$app/Contents/Resources/midstory-build.json"
jget() { sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\([^\"]*\)\".*/\1/p" "$stamp" 2>/dev/null | head -1; }
build_number="$(plutil -extract CFBundleVersion raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || build_number=""
minos="$(plutil -extract LSMinimumSystemVersion raw -o - "$app/Contents/Info.plist" 2>/dev/null)" || minos="14.0"
{
  echo "Midstory $version (Mac, Developer ID, notarized)"
  echo "commit: $(jget commit)"
  echo "package_sha256: $(jget package_sha256)"
  echo "team: $team"
  if [ "$noupdates" -eq 0 ]; then
    echo "updates: on"
    echo "feed: $(plutil -extract SUFeedURL raw -o - "$app/Contents/Info.plist" 2>/dev/null || true)"
    echo "public_key: $(plutil -extract SUPublicEDKey raw -o - "$app/Contents/Info.plist" 2>/dev/null || true)"
  else
    echo "updates: off"
  fi
  [ "$testing" -eq 0 ] || echo "test_overrides: on"
  echo "zip: $(basename "$zip")"
  echo "zip_sha256: $(sha_tool "$zip" | cut -d' ' -f1)"
} >"$record"

echo "7. Move the stapled app, the zip and the record into $out"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
final_app="$out/Midstory.app"; final_zip="$out/Midstory-$version.zip"; final_record="$out/Midstory-$version.build.txt"
if [ -e "$final_app" ]; then
  # Only an old copy of this app is replaced.
  [ -f "$final_app/Contents/Info.plist" ] && [ -x "$final_app/Contents/MacOS/Midstory" ] || die "$final_app exists and is not a Midstory app; not replacing it. The finished build is still in $stage until this script ends; move it by hand."
  rm -rf "$final_app"
fi
mv "$app" "$final_app"
mv "$zip" "$final_zip"
mv "$record" "$final_record"
echo "Done: $final_zip"
[ "$noupdates" -eq 0 ] || echo "Updates are off in this build."
echo "Record: $final_record"

if [ -n "$appcast" ]; then
  echo "8. Appcast"
  [ -n "$build_number" ] || die "the app has no CFBundleVersion"
  step "$here/make-appcast.sh" --zip "$final_zip" --dir "$appcast" --version "$version" --build "$build_number" --min-os "$minos" "${edargs[@]+"${edargs[@]}"}" "${sparkle_args[@]+"${sparkle_args[@]}"}"
fi

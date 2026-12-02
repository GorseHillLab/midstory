#!/usr/bin/env bash
# Say what is ready for signing the Mac app and what is missing. Run it in a Terminal on the Mac that has your certificates.
#
# Usage: signing-setup.sh [--check] [--notary-profile NAME]
#   --check             only look and report; never ask and never write.
#   --notary-profile    the notarytool profile name to look for. Default: midstory-notary.
# It looks, in this order, at: (1) the local team file apps/apple/Signing.local.xcconfig; (2) a "Developer ID Application"
# identity for that team; (3) an "Apple Development" certificate for that team (its subject's OU is the team ID); (4) a
# notarytool keychain profile. Everything is read-only
# (`security find-identity` and `find-certificate -p`, and `notarytool history` with the profile: one read-only call to Apple, since newer Xcode keeps
# the profile where `security` can't see it). Without --check, and only if the team file is missing, it offers to write it
# from a team ID you type (10 upper-case letters or digits). It never stores or prints a password and never imports a
# certificate. Exit status: 0 when everything is present, 1 when something is missing.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

check=0; profile="midstory-notary"
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    --notary-profile) [ $# -ge 2 ] || { echo "signing-setup: --notary-profile needs a name" >&2; exit 2; }; profile="$2"; shift 2 ;;
    -h|--help) sed -n '2,11p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "signing-setup: unknown argument: $1" >&2; exit 2 ;;
  esac
done

missing=0
have() { echo "  OK       $1"; }
lack() { echo "  MISSING  $1"; missing=$((missing + 1)); shift; local l; for l in "$@"; do echo "           $l"; done; }

echo "Signing the Mac app: what is ready"
echo

echo "1. Your team ID (kept in $(basename "$sl_local_file"), which git ignores)"
team="$(sl_local_team)"
if [ -z "$team" ] && [ "$check" -eq 0 ]; then
  echo "  There is no team file yet. Your team ID is 10 letters and digits, at developer.apple.com under Membership details."
  printf '  Type it to make the file, or press Return to skip: '
  answer=""
  read -r answer || true
  if [ -n "$answer" ]; then
    if sl_valid_team "$answer"; then
      printf '// Your own team ID. This file is not committed.\nDEVELOPMENT_TEAM = %s\n' "$answer" >"$sl_local_file"
      echo "  Wrote $(basename "$sl_local_file")."
      team="$answer"
    else
      echo "  That is not a team ID (it must be 10 upper-case letters or digits), so nothing was written."
    fi
  fi
fi
if [ -n "$team" ] && sl_valid_team "$team"; then
  have "team $team"
elif [ -n "$team" ]; then
  lack "the team in the file is not 10 upper-case letters or digits" "Fix DEVELOPMENT_TEAM in $sl_local_file."
  team=""
else
  lack "no team file" "Copy apps/apple/Signing.local.xcconfig.example to apps/apple/Signing.local.xcconfig and put your team ID in it," \
       "or run this script again without --check."
fi
echo

echo "2. A \"Developer ID Application\" certificate for that team (signs the app you give to other people)"
if [ -z "$team" ]; then
  lack "cannot look until the team is known"
else
  id="$(sl_identity "Developer ID Application" "$team")"
  if [ -n "$id" ]; then have "$(sl_identity_name "$id")"
  else lack "no such certificate in your keychain" "In Xcode: Settings, Accounts, pick your team, Manage Certificates, +, Developer ID Application."; fi
fi
echo

echo "3. An \"Apple Development\" certificate for that team (runs the iPhone and watch apps from Xcode)"
# The name of an Apple Development certificate carries a personal ID, not the team ID; the team is the OU in its subject.
if [ -z "$team" ]; then
  lack "cannot check the team until the team is known (see 1)"
else
  found=0; other=""; okid=""
  while read -r sha ou; do
    [ -n "$sha" ] || continue
    found=1
    if [ "$ou" = "$team" ]; then okid="$sha"; break; fi
    other="$other ${ou:-unknown}"
  done < <(sl_development_teams)
  if [ -n "$okid" ]; then have "$(sl_identity_name "$okid")"
  elif [ "$found" -eq 0 ]; then
    lack "no such certificate in your keychain" "In Xcode: Settings, Accounts, Manage Certificates, +, Apple Development. (Xcode also makes one the first time you run on a device.)"
  else
    lack "the Apple Development certificate(s) in your keychain are for team${other}, not for $team" \
         "In Xcode: Settings, Accounts, pick the team $team, Manage Certificates, +, Apple Development."
  fi
fi
echo

echo "4. A notarytool profile called $profile (lets the release script send the app to Apple)"
if sl_notary_profile_exists "$profile"; then
  have "profile $profile"
else
  lack "notarytool cannot read a profile of that name" \
       "If you made it already, the Mac's screen may be locked: notarytool cannot read its sign-in then. Unlock it and run this again." \
       "Otherwise make it once. This command asks for your Apple ID and an app-specific password itself:" \
       "    xcrun notarytool store-credentials $profile" \
       "(Make the password at account.apple.com, Sign-In and Security, App-Specific Passwords. This script never sees it.)"
fi
echo

if [ "$missing" -eq 0 ]; then
  echo "Everything is ready. Next: apps/apple/scripts/release-mac.sh --dry-run"
  exit 0
fi
echo "$missing thing(s) missing. Fix them in the order above, then run this again."
exit 1

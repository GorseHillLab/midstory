#!/usr/bin/env bash
# Sign a release zip with Sparkle's `sign_update` and add it to DIR/appcast.xml. release-mac.sh runs this after it makes the zip;
# you can run it alone on any zip.
#
# Usage: make-appcast.sh --zip FILE --dir DIR --version V --build N [--min-os 14.0] [--ed-key-file FILE] [--sparkle-bin DIR]
#   --zip FILE         the release zip (Midstory-<version>.zip). It is copied into DIR beside the feed.
#   --dir DIR          the folder that holds appcast.xml and the zips (made if missing).
#   --version, --build the app's CFBundleShortVersionString and CFBundleVersion. The build number must go up with every release.
#   --min-os           the oldest macOS that may install it. Default 14.0 (the app's deployment target).
#   --ed-key-file FILE a file holding the private EdDSA key (base64). Without it the key comes from the login keychain, which
#                      only the maintainer's own machine has. Tests always pass a key file.
#   --sparkle-bin DIR  the folder with sign_update. Default: the one in Sparkle's package artifact under apps/apple/build/DerivedData
#                      (made by the app build), or $MIDSTORY_SPARKLE_BIN.
# Steps: copy the zip; `sign_update` the zip (its EdDSA signature and length); add or replace the item for this build in
# appcast.xml; sign the feed itself (the app requires a signed feed) and verify both signatures. Nothing here makes, exports or
# imports a key, and the keychain is read only when no key file is given.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
apple="$(cd "$here/.." && pwd -P)"
die() { echo "make-appcast: $*" >&2; exit 1; }

zip=""; dir=""; version=""; build=""; minos="14.0"; keyfile=""; bin="${MIDSTORY_SPARKLE_BIN:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --zip) [ $# -ge 2 ] || die "--zip needs a file"; zip="$2"; shift 2 ;;
    --dir) [ $# -ge 2 ] || die "--dir needs a folder"; dir="$2"; shift 2 ;;
    --version) [ $# -ge 2 ] || die "--version needs a value"; version="$2"; shift 2 ;;
    --build) [ $# -ge 2 ] || die "--build needs a value"; build="$2"; shift 2 ;;
    --min-os) [ $# -ge 2 ] || die "--min-os needs a value"; minos="$2"; shift 2 ;;
    --ed-key-file) [ $# -ge 2 ] || die "--ed-key-file needs a file"; keyfile="$2"; shift 2 ;;
    --sparkle-bin) [ $# -ge 2 ] || die "--sparkle-bin needs a folder"; bin="$2"; shift 2 ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[ -f "$zip" ] || die "no zip at ${zip:-<--zip>}"
[ -n "$dir" ] || die "--dir is needed"
[ -n "$version" ] && [ -n "$build" ] || die "--version and --build are needed"
[[ "$version" =~ ^[0-9A-Za-z._-]+$ && "$build" =~ ^[0-9A-Za-z._-]+$ && "$minos" =~ ^[0-9.]+$ ]] || die "version, build and min-os may hold only letters, digits, dots, dashes and underscores"
[ -z "$keyfile" ] || [ -f "$keyfile" ] || die "no key file at $keyfile"

if [ -z "$bin" ]; then
  for c in "$apple/build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin"; do [ -x "$c/sign_update" ] && bin="$c"; done
fi
[ -n "$bin" ] && [ -x "$bin/sign_update" ] || die "cannot find Sparkle's sign_update. Build the app first (apps/apple/scripts/build-mac.sh resolves the pinned Sparkle package), or pass --sparkle-bin."
sign_update="$bin/sign_update"
keyargs=(); [ -z "$keyfile" ] || keyargs=(--ed-key-file "$keyfile")

mkdir -p "$dir"
dir="$(cd "$dir" && pwd -P)"
name="$(basename "$zip")"
[ "$(cd "$(dirname "$zip")" && pwd -P)/$name" = "$dir/$name" ] || cp "$zip" "$dir/$name"
feed="$dir/appcast.xml"

# 1. Sign the zip. Output: sparkle:edSignature="..." length="..."
out="$("$sign_update" "${keyargs[@]+"${keyargs[@]}"}" "$dir/$name")" || die "sign_update could not sign the zip"
sig="$(printf '%s\n' "$out" | sed -n 's/.*sparkle:edSignature="\([^"]*\)".*/\1/p')"
len="$(printf '%s\n' "$out" | sed -n 's/.*length="\([0-9]*\)".*/\1/p')"
[ -n "$sig" ] && [ -n "$len" ] || die "sign_update printed nothing I can read"

# 2. Add the item (an earlier signature on the feed is removed first: it no longer covers the changed file).
/usr/bin/env python3 -I "$here/appcast.py" add "$feed" --title "Midstory $version" --version "$version" --build "$build" \
  --length "$len" --signature "$sig" --file "$name" --min-os "$minos"

# 3. Sign the feed, then check both signatures with the same key.
"$sign_update" "${keyargs[@]+"${keyargs[@]}"}" "$feed" >/dev/null || die "sign_update could not sign the feed"
"$sign_update" --verify "${keyargs[@]+"${keyargs[@]}"}" "$dir/$name" "$sig" >/dev/null || die "the zip's signature does not verify"
"$sign_update" --verify "${keyargs[@]+"${keyargs[@]}"}" "$feed" >/dev/null || die "the feed's signature does not verify"
echo "Appcast: $feed (Midstory $version, build $build, $len bytes, signed and verified)"

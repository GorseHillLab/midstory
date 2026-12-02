#!/usr/bin/env bash
# Sign a release zip with Sparkle's `sign_update` and add it to DIR/appcast.xml. release-mac.sh runs this after it makes the zip;
# you can run it alone on any zip.
#
# Usage: make-appcast.sh --zip FILE --dir DIR --version V --build N [--min-os 14.0] [--ed-key-file FILE] [--sparkle-bin DIR]
#        make-appcast.sh --check-app APP [--plist-only] [--ed-key-file FILE] [--sparkle-bin DIR]
#   --zip FILE         the release zip (Midstory-<version>.zip). It is copied into DIR beside the feed.
#   --dir DIR          the folder that holds appcast.xml and the zips (made if missing).
#   --version, --build the app's CFBundleShortVersionString and CFBundleVersion. The build number must go up with every release.
#   --min-os           the oldest macOS that may install it. Default 14.0 (the app's deployment target).
#   --ed-key-file FILE a file holding the private EdDSA key (base64). Without it the key comes from the login keychain, which
#                      only the maintainer's own machine has. Tests always pass a key file.
#   --sparkle-bin DIR  the folder with sign_update. Default: the one in Sparkle's package artifact under apps/apple/build/DerivedData
#                      (made by the app build), or $MIDSTORY_SPARKLE_BIN.
#   --check-app APP    no signing: read SUFeedURL and SUPublicEDKey from the built APP's Info.plist and stop unless the feed is https
#                      and the key is 32 bytes of base64, and (without --plist-only) unless the signing key's public half is that
#                      key. The key is the one in --ed-key-file, or the keychain's `midstory` account. release-mac.sh runs this
#                      right after the build, before anything is signed or sent to Apple.
# Every Sparkle tool is checked against sparkle-tools.pin before it runs (a tool that does not match is refused and is never passed
# a key), and every call names the keychain account `midstory`, never Sparkle's shared default slot. A key file may not sit inside
# --dir (that folder is published). A build number that is not higher than every other item's is refused (appcast.py).
# Steps: copy the zip; `sign_update` the zip (its EdDSA signature and length); add or replace the item for this build in
# appcast.xml; sign the feed itself (the app requires a signed feed) and verify both signatures. Nothing here makes, exports or
# imports a key, and the keychain is read only when no key file is given.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
apple="$(cd "$here/.." && pwd -P)"
die() { echo "make-appcast: $*" >&2; exit 1; }

zip=""; dir=""; version=""; build=""; minos="14.0"; keyfile=""; bin="${MIDSTORY_SPARKLE_BIN:-}"; checkapp=""; plistonly=0
while [ $# -gt 0 ]; do
  case "$1" in
    --zip) [ $# -ge 2 ] || die "--zip needs a file"; zip="$2"; shift 2 ;;
    --dir) [ $# -ge 2 ] || die "--dir needs a folder"; dir="$2"; shift 2 ;;
    --version) [ $# -ge 2 ] || die "--version needs a value"; version="$2"; shift 2 ;;
    --build) [ $# -ge 2 ] || die "--build needs a value"; build="$2"; shift 2 ;;
    --min-os) [ $# -ge 2 ] || die "--min-os needs a value"; minos="$2"; shift 2 ;;
    --ed-key-file) [ $# -ge 2 ] || die "--ed-key-file needs a file"; keyfile="$2"; shift 2 ;;
    --sparkle-bin) [ $# -ge 2 ] || die "--sparkle-bin needs a folder"; bin="$2"; shift 2 ;;
    --check-app) [ $# -ge 2 ] || die "--check-app needs an app"; checkapp="$2"; shift 2 ;;
    --plist-only) plistonly=1; shift ;;
    -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[ -z "$keyfile" ] || [ -f "$keyfile" ] || die "no key file at $keyfile"
account=midstory   # the keychain account for this app's key; never Sparkle's shared default slot

# The pin file. $MIDSTORY_SPARKLE_PIN names another one, but only when the test switch MIDSTORY_TESTING=1 is also set.
pin="$here/sparkle-tools.pin"
[ "${MIDSTORY_TESTING:-}" != "1" ] || pin="${MIDSTORY_SPARKLE_PIN:-$pin}"
sha_of() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi; }
# tool NAME: print the path of Sparkle's tool NAME, only if its SHA-256 is the pinned one.
tool() {
  local name="$1" path="$bin/$1" want have
  [ -n "$bin" ] && [ -f "$path" ] && [ -x "$path" ] || die "cannot find Sparkle's $name. Build the app first (apps/apple/scripts/build-mac.sh resolves the pinned Sparkle package), or pass --sparkle-bin."
  want="$(sed -n "s/^$name\.sha256=\([0-9a-f]*\)\$/\1/p" "$pin" | head -1 2>/dev/null)"
  [ -n "$want" ] || die "$pin has no hash for $name; refusing to run it"
  have="$(sha_of "$path")"
  [ "$have" = "$want" ] || die "$path is not the pinned Sparkle $name (its SHA-256 is $have, the pin says $want). Refusing to run it: it would be handed the signing key."
  printf '%s\n' "$path"
}

b64_is_32_bytes() { [ -n "$1" ] && [ "$(printf '%s' "$1" | base64 -d 2>/dev/null | wc -c | tr -d ' ')" = 32 ]; }

# The public half (base64) of a key file. The file holds the private key's 32-byte seed in base64 (an older export appends the
# public half, 64 bytes; the seed is the first 32 either way).
public_from_key_file() {
  command -v openssl >/dev/null 2>&1 && command -v xxd >/dev/null 2>&1 || { echo "make-appcast: openssl and xxd are needed to read the key file" >&2; return 1; }
  local seed
  seed="$(tr -d '[:space:]' <"$1" | base64 -d 2>/dev/null | head -c 32 | od -An -v -tx1 | tr -d ' \n')"
  [ "${#seed}" -eq 64 ] || { echo "make-appcast: $1 is not a Sparkle private key file" >&2; return 1; }
  # An Ed25519 private key in PKCS#8 is this fixed 16-byte prefix and the seed.
  printf '302e020100300506032b657004220420%s' "$seed" | xxd -r -p | openssl pkey -inform DER -pubout -outform DER 2>/dev/null | tail -c 32 | base64
}

# check_app APP: the built app's feed settings, and that the signing key matches the public key inside it.
check_app() {
  local info="$1/Contents/Info.plist" feedurl pubkey gk derived
  [ -f "$info" ] || die "no Info.plist in $1"
  feedurl="$(plutil -extract SUFeedURL raw -o - "$info" 2>/dev/null)" || feedurl=""
  pubkey="$(plutil -extract SUPublicEDKey raw -o - "$info" 2>/dev/null)" || pubkey=""
  [[ "$feedurl" =~ ^https://[^/[:space:]]+ ]] || die "the built app's SUFeedURL is \"$feedurl\": a release needs an https feed address (SPARKLE_FEED_URL in Signing.local.xcconfig)"
  b64_is_32_bytes "$pubkey" || die "the built app's SUPublicEDKey is not 32 bytes of base64 (SPARKLE_PUBLIC_KEY in Signing.local.xcconfig)"
  [ "$plistonly" -eq 0 ] || return 0
  if [ -n "$keyfile" ]; then
    derived="$(public_from_key_file "$keyfile")" || exit 1
  else
    gk="$(tool generate_keys)" || exit 1
    derived="$("$gk" --account "$account" -p 2>/dev/null | tr -d '[:space:]')" || derived=""
    [ -n "$derived" ] || die "the keychain has no Sparkle key for the account $account. Make it once with generate_keys --account $account, then back it up (see docs/releasing.md)."
  fi
  [ "$derived" = "$pubkey" ] || die "the signing key's public half does not match the SUPublicEDKey in the built app: the app would refuse every update this key signs. Put the key's public half in SPARKLE_PUBLIC_KEY and build again."
  echo "make-appcast: the app's feed is https and its public key matches the signing key"
}

if [ -z "$bin" ]; then
  for c in "$apple/build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin"; do [ -x "$c/sign_update" ] && bin="$c"; done
fi

if [ -n "$checkapp" ]; then
  [ -d "$checkapp" ] || die "no app at $checkapp"
  check_app "$checkapp"
  exit 0
fi

[ -f "$zip" ] || die "no zip at ${zip:-<--zip>}"
[ -n "$dir" ] || die "--dir is needed"
[ -n "$version" ] && [ -n "$build" ] || die "--version and --build are needed"
[[ "$version" =~ ^[0-9A-Za-z._-]+$ && "$build" =~ ^[0-9A-Za-z._-]+$ && "$minos" =~ ^[0-9.]+$ ]] || die "version, build and min-os may hold only letters, digits, dots, dashes and underscores"

sign_update="$(tool sign_update)" || exit 1
keyargs=(--account "$account"); [ -z "$keyfile" ] || keyargs+=(--ed-key-file "$keyfile")

mkdir -p "$dir"
dir="$(cd "$dir" && pwd -P)"
if [ -n "$keyfile" ]; then
  # The feed folder is published; a key file inside it would be too. Real paths are compared.
  kreal="$(cd "$(dirname "$keyfile")" && pwd -P)/$(basename "$keyfile")"
  case "$kreal" in "$dir"/*) die "the key file $keyfile is inside the feed folder $dir, which is published. Keep it somewhere else." ;; esac
fi
name="$(basename "$zip")"
[ "$(cd "$(dirname "$zip")" && pwd -P)/$name" = "$dir/$name" ] || cp "$zip" "$dir/$name"
feed="$dir/appcast.xml"

# 1. Sign the zip. Output: sparkle:edSignature="..." length="..."
out="$("$sign_update" "${keyargs[@]}" "$dir/$name")" || die "sign_update could not sign the zip"
sig="$(printf '%s\n' "$out" | sed -n 's/.*sparkle:edSignature="\([^"]*\)".*/\1/p')"
len="$(printf '%s\n' "$out" | sed -n 's/.*length="\([0-9]*\)".*/\1/p')"
[ -n "$sig" ] && [ -n "$len" ] || die "sign_update printed nothing I can read"

# 2. Add the item (an earlier signature on the feed is removed first: it no longer covers the changed file). A build number that
#    does not rise is refused here.
/usr/bin/env python3 -I "$here/appcast.py" add "$feed" --title "Midstory $version" --version "$version" --build "$build" \
  --length "$len" --signature "$sig" --file "$name" --min-os "$minos"

# 3. Sign the feed, then check both signatures with the same key.
"$sign_update" "${keyargs[@]}" "$feed" >/dev/null || die "sign_update could not sign the feed"
"$sign_update" --verify "${keyargs[@]}" "$dir/$name" "$sig" >/dev/null || die "the zip's signature does not verify"
"$sign_update" --verify "${keyargs[@]}" "$feed" >/dev/null || die "the feed's signature does not verify"
echo "Appcast: $feed (Midstory $version, build $build, $len bytes, signed and verified)"

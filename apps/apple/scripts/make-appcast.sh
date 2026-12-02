#!/usr/bin/env bash
# Sign a release zip with Sparkle's `sign_update` and add it to DIR/appcast.xml. release-mac.sh runs this after it makes the zip;
# you can run it alone on any zip.
#
# Usage: make-appcast.sh --zip FILE --dir DIR --version V --build N [--min-os 14.0] [--zip-sha256 HASH] [--replace]
#                        [--ed-key-file FILE] [--sparkle-bin DIR]
#        make-appcast.sh --check-app APP [--plist-only] [--ed-key-file FILE] [--sparkle-bin DIR]
#   --zip FILE         the release zip (Midstory-<version>.zip). It is copied into DIR beside the feed.
#   --dir DIR          the folder that holds appcast.xml and the zips (made if missing).
#   --version, --build the app's CFBundleShortVersionString and CFBundleVersion. The build number must go up with every release.
#   --min-os           the oldest macOS that may install it. Default 14.0 (the app's deployment target).
#   --zip-sha256 HASH  the SHA-256 the source zip must have. Without it, the zip_sha256 line of the build record beside the zip
#                      (Midstory-<version>.build.txt, which release-mac.sh writes) is used; with neither the script stops. When both
#                      are there they must agree.
#   --replace          allow replacing a zip already in DIR with different bytes (the same name). Without it that is refused.
#   --ed-key-file FILE a file holding the private EdDSA key (base64). Without it the key comes from the login keychain, which
#                      only the maintainer's own machine has. Tests always pass a key file.
#   --sparkle-bin DIR  the folder with sign_update. Default: the one in Sparkle's package artifact under apps/apple/build/DerivedData
#                      (made by the app build), or $MIDSTORY_SPARKLE_BIN.
#   --check-app APP    no signing: read SUFeedURL and SUPublicEDKey from the built APP's Info.plist and stop unless the feed is https
#                      and the key is 32 bytes of base64, and (without --plist-only) unless the signing key's public half is that
#                      key. The key is the one in --ed-key-file, or the keychain's `midstory` account. release-mac.sh runs this
#                      right after the build, before anything is signed or sent to Apple.
# Every Sparkle tool is copied into a private temporary folder, the COPY is checked against sparkle-tools.pin, and the copy is what
# runs (a tool that does not match is refused and is never passed a key; sparkle-lib.sh), and every call names the keychain account
# `midstory`, never Sparkle's shared default slot. A key file may not sit inside --dir (that folder is published). A build number
# that is not higher than every other item's, or an item whose build number is not a number, is refused (appcast.py).
# Steps: if DIR/appcast.xml exists, verify its signature with the key and refuse if it fails (someone else changed the published
# feed); check the SOURCE zip's SHA-256 against the build record (or --zip-sha256); `sign_update` the source zip (its EdDSA signature
# and length); copy it into DIR (refused if a different file of that name is there, unless --replace), check the copy's hash and
# verify its signature; add or replace the item for this build in appcast.xml; sign the feed itself (the app requires a signed feed)
# and verify it. Nothing here makes, exports or imports a key, and the keychain is read only when no key file is given.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
apple="$(cd "$here/.." && pwd -P)"
die() { echo "make-appcast: $*" >&2; exit 1; }

zip=""; dir=""; version=""; build=""; minos="14.0"; keyfile=""; bin="${MIDSTORY_SPARKLE_BIN:-}"; checkapp=""; plistonly=0
zipsha=""; replace=0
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
    --zip-sha256) [ $# -ge 2 ] || die "--zip-sha256 needs a hash"; zipsha="$2"; shift 2 ;;
    --replace) replace=1; shift ;;
    -h|--help) sed -n '2,32p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[ -z "$keyfile" ] || [ -f "$keyfile" ] || die "no key file at $keyfile"
account=midstory   # the keychain account for this app's key; never Sparkle's shared default slot

# The pin file, the private copy of each tool and its hash check: sparkle-lib.sh. $MIDSTORY_SPARKLE_PIN names another pin file, but
# only when the test switch MIDSTORY_TESTING=1 is also set.
# shellcheck source=sparkle-lib.sh
. "$here/sparkle-lib.sh"
trap sp_cleanup EXIT
sha_of() { sp_sha_of "$1"; }

b64_is_32_bytes() { [ -n "$1" ] && [ "$(printf '%s' "$1" | base64 -d 2>/dev/null | wc -c | tr -d ' ')" = 32 ]; }

# The public half (base64) of a key file. The file holds the private key's 32-byte seed in base64 (an older export appends the
# public half, 64 bytes; the seed is the first 32 either way).
public_from_key_file() {
  command -v openssl >/dev/null 2>&1 || { echo "make-appcast: openssl is needed to read the key file" >&2; return 1; }
  local seed
  seed="$(tr -d '[:space:]' <"$1" | base64 -d 2>/dev/null | head -c 32 | od -An -v -tx1 | tr -d ' \n')"
  [ "${#seed}" -eq 64 ] || { echo "make-appcast: $1 is not a Sparkle private key file" >&2; return 1; }
  # An Ed25519 private key in PKCS#8 is this fixed 16-byte prefix and the seed.
  printf "$(printf '302e020100300506032b657004220420%s' "$seed" | sed 's/../\\x&/g')" | openssl pkey -inform DER -pubout -outform DER 2>/dev/null | tail -c 32 | base64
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
    sp_tool generate_keys "$bin"
    gk="$SP_TOOL"
    derived="$("$gk" --account "$account" -p 2>/dev/null | tr -d '[:space:]')" || derived=""
    [ -n "$derived" ] || die "the keychain has no Sparkle key for the account $account. Make it once with generate_keys --account $account, then back it up (see docs/releasing.md)."
  fi
  [ "$derived" = "$pubkey" ] || die "the signing key's public half does not match the SUPublicEDKey in the built app: the app would refuse every update this key signs. Put the key's public half in SPARKLE_PUBLIC_KEY and build again."
  echo "make-appcast: the app's feed is https and its public key matches the signing key"
}

if [ -z "$bin" ]; then bin="$(sp_default_bin)"; fi

if [ -n "$checkapp" ]; then
  [ -d "$checkapp" ] || die "no app at $checkapp"
  check_app "$checkapp"
  exit 0
fi

[ -f "$zip" ] || die "no zip at ${zip:-<--zip>}"
[ -n "$dir" ] || die "--dir is needed"
[ -n "$version" ] && [ -n "$build" ] || die "--version and --build are needed"
[[ "$version" =~ ^[0-9A-Za-z._-]+$ && "$build" =~ ^[0-9A-Za-z._-]+$ && "$minos" =~ ^[0-9.]+$ ]] || die "version, build and min-os may hold only letters, digits, dots, dashes and underscores"

sp_tool sign_update "$bin"
sign_update="$SP_TOOL"
keyargs=(--account "$account"); [ -z "$keyfile" ] || keyargs+=(--ed-key-file "$keyfile")

# What the source zip must hash to: the build record beside it, or --zip-sha256 (both, if both are there, must agree).
record="${zip%.zip}.build.txt"
want=""
if [ -f "$record" ]; then want="$(sed -n 's/^zip_sha256:[[:space:]]*\([0-9a-f]\{64\}\)[[:space:]]*$/\1/p' "$record" | head -1)"; fi
if [ -n "$zipsha" ]; then
  [[ "$zipsha" =~ ^[0-9a-f]{64}$ ]] || die "--zip-sha256 must be 64 lower-case hex digits"
  [ -z "$want" ] || [ "$want" = "$zipsha" ] || die "--zip-sha256 does not agree with the zip_sha256 line of $record"
  want="$zipsha"
fi
[ -n "$want" ] || die "no hash to check the zip against: there is no zip_sha256 line in $record, and no --zip-sha256 was given"
have="$(sha_of "$zip")"
[ "$have" = "$want" ] || die "the zip's SHA-256 is $have but the build record says $want: the zip is not the file the release made. Nothing was signed or published."

# A key file may not sit in the folder that is published.
dir_made=0; [ -d "$dir" ] || dir_made=1
mkdir -p "$dir"
dir="$(cd "$dir" && pwd -P)"
if [ -n "$keyfile" ]; then
  kreal="$(cd "$(dirname "$keyfile")" && pwd -P)/$(basename "$keyfile")"
  case "$kreal" in "$dir"/*) [ "$dir_made" -eq 0 ] || rmdir "$dir" 2>/dev/null || true; die "the key file $keyfile is inside the feed folder $dir, which is published. Keep it somewhere else." ;; esac
fi
name="$(basename "$zip")"
feed="$dir/appcast.xml"
dest="$dir/$name"
zreal="$(cd "$(dirname "$zip")" && pwd -P)/$name"

# 1. The feed that is already published must still carry our signature: someone else may have changed it.
if [ -f "$feed" ]; then
  "$sign_update" --verify "${keyargs[@]}" "$feed" >/dev/null 2>&1 \
    || die "the signature on the existing $feed does not verify with this key: the published feed was changed by someone else (or was signed by another key). Nothing was added. Look at the feed before going on."
fi
# A zip of this name already there, with other bytes, is not replaced without --replace.
if [ "$zreal" != "$dest" ] && [ -e "$dest" ] && [ "$(sha_of "$dest")" != "$have" ] && [ "$replace" -eq 0 ]; then
  die "$dest is already published with different bytes. A released zip is never replaced silently; pass --replace if you mean it."
fi

# 2. Sign the SOURCE zip (not a copy in the feed folder). Output: sparkle:edSignature="..." length="..."
out="$("$sign_update" "${keyargs[@]}" "$zip")" || die "sign_update could not sign the zip"
sig="$(printf '%s\n' "$out" | sed -n 's/.*sparkle:edSignature="\([^"]*\)".*/\1/p')"
len="$(printf '%s\n' "$out" | sed -n 's/.*length="\([0-9]*\)".*/\1/p')"
[ -n "$sig" ] && [ -n "$len" ] || die "sign_update printed nothing I can read"

# 3. Copy it beside the feed, then prove the copy is the zip that was signed: same hash, and the signature verifies on the copy.
if [ "$zreal" != "$dest" ]; then
  cp "$zip" "$dir/.$name.new" || die "could not copy the zip into $dir"
  if [ "$(sha_of "$dir/.$name.new")" != "$have" ] || ! "$sign_update" --verify "${keyargs[@]}" "$dir/.$name.new" "$sig" >/dev/null 2>&1; then
    rm -f "$dir/.$name.new"
    die "the copy in $dir is not the zip that was signed (its hash or signature differs). Nothing was published."
  fi
  mv -f "$dir/.$name.new" "$dest"
else
  "$sign_update" --verify "${keyargs[@]}" "$dest" "$sig" >/dev/null 2>&1 || die "the zip's signature does not verify"
fi

# 4. Add the item (an earlier signature on the feed is removed first: it no longer covers the changed file). A build number that
#    does not rise, or an item with a build number that is not a number, is refused here.
/usr/bin/env python3 -I "$here/appcast.py" add "$feed" --title "Midstory $version" --version "$version" --build "$build" \
  --length "$len" --signature "$sig" --file "$name" --min-os "$minos"

# 5. Sign the feed, then check it with the same key.
"$sign_update" "${keyargs[@]}" "$feed" >/dev/null || die "sign_update could not sign the feed"
"$sign_update" --verify "${keyargs[@]}" "$feed" >/dev/null || die "the feed's signature does not verify"
echo "Appcast: $feed (Midstory $version, build $build, $len bytes, signed and verified)"

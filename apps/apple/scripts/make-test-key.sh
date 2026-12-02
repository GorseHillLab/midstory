#!/usr/bin/env bash
# Make a throwaway TEST update key for the local update test (docs/releasing.md, "The local update test"), never the real one.
#
# Usage: make-test-key.sh [--sparkle-bin DIR]
# It uses Sparkle's generate_keys (copied to a private temporary folder, the COPY checked against sparkle-tools.pin, then run: see
# sparkle-lib.sh) with the keychain account `midstory-test`, never `midstory`. It writes the private test key to a file in a new
# private temporary folder (mode 700), and prints the file's path and the public key. Put the public key in
# Signing.local.xcconfig as SPARKLE_PUBLIC_KEY for a Debug build, and pass the file to make-appcast.sh with --ed-key-file.
# The key only ever signs a test feed. The keychain keeps an item for the account `midstory-test`; delete it in Keychain Access
# when you are done (search for midstory-test). The temporary folder with the key file stays until you delete it.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
die() { echo "make-test-key: $*" >&2; exit 1; }

bin="${MIDSTORY_SPARKLE_BIN:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --sparkle-bin) [ $# -ge 2 ] || die "--sparkle-bin needs a folder"; bin="$2"; shift 2 ;;
    -h|--help) sed -n '2,11p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

# shellcheck source=sparkle-lib.sh
. "$here/sparkle-lib.sh"
trap sp_cleanup EXIT
account=midstory-test   # never `midstory`: the real key's account
[ -n "$bin" ] || bin="$(sp_default_bin)"

sp_tool generate_keys "$bin"
keydir="$(mktemp -d "${TMPDIR:-/tmp}/midstory-test-key.XXXXXX")" || die "could not make a private temporary folder"
chmod 700 "$keydir"
keyfile="$keydir/test-update.key"

"$SP_TOOL" --account "$account" >/dev/null || die "generate_keys could not make the test key"
(umask 077; "$SP_TOOL" --account "$account" -x "$keyfile" >/dev/null) || die "generate_keys could not write the test key file"
[ -s "$keyfile" ] || die "the test key file was not written"
chmod 600 "$keyfile"
pub="$("$SP_TOOL" --account "$account" -p | tr -d '[:space:]')"
[ -n "$pub" ] || die "generate_keys printed no public key"

echo "Test key file (private; for make-appcast.sh --ed-key-file): $keyfile"
echo "Test public key (SPARKLE_PUBLIC_KEY for a Debug build): $pub"
echo "The keychain account is $account (a throwaway); the real account midstory was not touched."

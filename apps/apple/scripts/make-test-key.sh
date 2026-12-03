#!/usr/bin/env bash
# Make a throwaway TEST update key for the local update test (docs/releasing.md, "The local update test"), never the real one.
#
# Usage: make-test-key.sh
# It makes an Ed25519 key with openssl and writes its 32-byte seed in base64 (Sparkle's key-file format) to a file in a new
# private temporary folder (folder 700, file 600), then prints the file's path and the public key. No keychain and no Sparkle
# tool are used, so nothing is left behind but that folder: delete it when you are done. Put the public key in
# Signing.local.xcconfig as SPARKLE_PUBLIC_KEY for a Debug build, and pass the file to make-appcast.sh with --ed-key-file. The
# key only ever signs a test feed.
set -euo pipefail

die() { echo "make-test-key: $*" >&2; exit 1; }
case "${1:-}" in
  "") ;;
  -h|--help) sed -n '2,9p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) die "unknown argument: $1" ;;
esac
command -v openssl >/dev/null 2>&1 || die "openssl is needed to make the test key"

keydir="$(mktemp -d "${TMPDIR:-/tmp}/midstory-test-key.XXXXXX")" || die "could not make a private temporary folder"
chmod 700 "$keydir"
keyfile="$keydir/test-update.key"
pem="$keydir/private.pem"
trap 'rm -f "$pem"' EXIT

umask 077
openssl genpkey -algorithm ed25519 -out "$pem" 2>/dev/null || die "openssl could not make an Ed25519 key"
# An Ed25519 private key in DER (PKCS#8) ends with its 32-byte seed, and a public key in DER ends with its 32 bytes.
openssl pkey -in "$pem" -outform DER 2>/dev/null | tail -c 32 | base64 | tr -d '\n' >"$keyfile"
echo >>"$keyfile"
pub="$(openssl pkey -in "$pem" -pubout -outform DER 2>/dev/null | tail -c 32 | base64 | tr -d '\n')"
rm -f "$pem"
[ "$(tr -d '[:space:]' <"$keyfile" | base64 -d 2>/dev/null | wc -c | tr -d ' ')" = 32 ] || die "the test key file is not a 32-byte seed"
[ "$(printf '%s' "$pub" | base64 -d 2>/dev/null | wc -c | tr -d ' ')" = 32 ] || die "the test public key is not 32 bytes"

echo "Test key file (private; for make-appcast.sh --ed-key-file): $keyfile"
echo "Test public key (SPARKLE_PUBLIC_KEY for a Debug build): $pub"
echo "No keychain was touched. Delete $keydir when you are done."

#!/usr/bin/env bash
# Make, read or back up the REAL update signing key (the keychain account `midstory`) with Sparkle's generate_keys, never run from
# the reused build folder. For the maintainer, at the Mac. Running it is the maintainer's job: it opens the keychain.
#
# Usage: sparkle-keys.sh generate | public | export FILE   [--sparkle-bin DIR]
#   generate   make the key pair in the login keychain (account `midstory`) and print its public key. If the key exists, Sparkle
#              says so and prints the public key.
#   public     print the public key of the keychain's `midstory` key (what SPARKLE_PUBLIC_KEY holds).
#   export FILE  write the private key to FILE, for a backup. FILE must not exist and must not be inside this checkout; it is
#              made readable by you alone. Keep it in a password manager or offline. Never in the feed folder or the repo.
#   --sparkle-bin DIR  the folder with generate_keys. Default: the one in Sparkle's package artifact under apps/apple/build/DerivedData
#              (made by build-mac.sh), or $MIDSTORY_SPARKLE_BIN.
# Why this script and not `generate_keys` by hand: the build folder is reused between builds and git ignores it, so a program in it
# may not be Sparkle's. This copies the tool into a private temporary folder, checks the COPY's SHA-256 against sparkle-tools.pin,
# runs the copy, and removes it. Every call names the account `midstory`, never Sparkle's shared default slot.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
die() { echo "sparkle-keys: $*" >&2; exit 1; }

action=""; file=""; bin="${MIDSTORY_SPARKLE_BIN:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    generate|public) [ -z "$action" ] || die "one action only"; action="$1"; shift ;;
    export) [ -z "$action" ] || die "one action only"; [ $# -ge 2 ] || die "export needs a file to write the private key to"; action=export; file="$2"; shift 2 ;;
    --sparkle-bin) [ $# -ge 2 ] || die "--sparkle-bin needs a folder"; bin="$2"; shift 2 ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1 (use generate, public or export FILE)" ;;
  esac
done
[ -n "$action" ] || die "say what to do: generate, public or export FILE"

# shellcheck source=sparkle-lib.sh
. "$here/sparkle-lib.sh"
trap sp_cleanup EXIT
account=midstory
[ -n "$bin" ] || bin="$(sp_default_bin)"

if [ "$action" = export ]; then
  [ ! -e "$file" ] || die "$file exists already; this never overwrites a file"
  parent="$(cd "$(dirname "$file")" 2>/dev/null && pwd -P)" || die "the folder for $file does not exist"
  repo="$(cd "$here/../../.." && pwd -P)"
  case "$parent/" in "$repo"/*) die "$file is inside this checkout; the private key never goes in the repo. Pick a folder outside it." ;; esac
  file="$parent/$(basename "$file")"
fi

sp_tool generate_keys "$bin"
case "$action" in
  generate) "$SP_TOOL" --account "$account" ;;
  public) "$SP_TOOL" --account "$account" -p ;;
  export) (umask 077; "$SP_TOOL" --account "$account" -x "$file"); echo "The private key is in $file. Back it up somewhere safe and keep it out of the repo and the feed folder." ;;
esac

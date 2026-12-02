#!/usr/bin/env bash
# Shared by make-appcast.sh, sparkle-keys.sh and make-test-key.sh. Meant to be sourced, not run. The caller defines `die` and
# `here` (this folder), and sets `trap sp_cleanup EXIT`.
#
# A Sparkle tool is never run where it was found. The build folder it comes from is reused between builds and git ignores it, so
# anything could have been put there between the hash check and the run. sp_tool copies the one file into a private temporary
# folder (mode 700, new every run), hashes THE COPY against sparkle-tools.pin and hands back the path of the copy; the caller
# runs that copy. Nothing in the private folder can be written by anyone else.
# Environment (tests): MIDSTORY_SPARKLE_PIN names another pin file, honoured only when MIDSTORY_TESTING=1 is also set.

sp_pin="$here/sparkle-tools.pin"
[ "${MIDSTORY_TESTING:-}" != "1" ] || sp_pin="${MIDSTORY_SPARKLE_PIN:-$sp_pin}"
sp_priv=""
SP_TOOL=""

sp_sha_of() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi; }

sp_cleanup() { [ -z "$sp_priv" ] || rm -rf "$sp_priv"; }

# sp_tool NAME BINDIR: copy BINDIR/NAME into the private folder, check the copy's SHA-256 against the pin, and set SP_TOOL to the
# copy's path. It dies (never returns a path) when the tool is missing, has no pin line, or is not the pinned one. It does not
# print the path, so call it plainly (not in $( )): the private folder must be made in the calling shell, which removes it at the end.
sp_tool() {
  local name="$1" bin="$2" src="$2/$1" want have
  [ -n "$bin" ] && [ -f "$src" ] && [ -x "$src" ] || die "cannot find Sparkle's $name. Build the app first (apps/apple/scripts/build-mac.sh resolves the pinned Sparkle package), or pass --sparkle-bin."
  want="$(sed -n "s/^$name\.sha256=\([0-9a-f]*\)\$/\1/p" "$sp_pin" | head -1 2>/dev/null)"
  [ -n "$want" ] || die "$sp_pin has no hash for $name; refusing to run it"
  if [ -z "$sp_priv" ]; then
    sp_priv="$(mktemp -d "${TMPDIR:-/tmp}/midstory-sparkle.XXXXXX")" || die "could not make a private temporary folder"
    chmod 700 "$sp_priv"
  fi
  cp "$src" "$sp_priv/$name" || die "could not copy $src"
  chmod 700 "$sp_priv/$name"
  have="$(sp_sha_of "$sp_priv/$name")"
  [ "$have" = "$want" ] || die "$src is not the pinned Sparkle $name (its SHA-256 is $have, the pin says $want). Refusing to run it: it would be handed the signing key."
  SP_TOOL="$sp_priv/$name"
}

# The folder Sparkle's tools are in when the app has been built: the package artifact under the reused DerivedData folder.
sp_default_bin() {
  local c="$here/../build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin"
  [ -x "$c/sign_update" ] && (cd "$c" && pwd -P) || true
}

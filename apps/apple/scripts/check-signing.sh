#!/usr/bin/env bash
# Check that a Mac app is signed the way a release must be. Read-only.
#
# Usage: check-signing.sh APP [--team ID]
#   APP        a Midstory.app (or any .app folder).
#   --team ID  the team every file must be signed with. Without it, every file must still have a team, and the same one.
# Every Mach-O file in the app (found by content, not by name: the app itself, python3, libpython, each extension module) and every
# nested bundle (.framework, .xpc, .app) must be signed, with that team, by a "Developer ID Application" certificate (an Apple
# Development signature from the same team fails), with the hardened runtime flag and a secure timestamp, and must pass
# `codesign --verify --strict --deep --all-architectures -R=<requirement>` (its sealed files are all there and unchanged, and its
# certificate chain is Apple's root, the Developer ID Certification Authority and a Developer ID Application leaf whose OU is the
# team: see sl_designated_requirement in signing-lib.sh). None may carry get-task-allow. Only the
# files that Entitlements/entitlements.map names carry disable-library-validation (and they must carry it), and nothing carries
# any other entitlement.
# It prints one line per problem and a count, and exits 1 on any problem (2 for a bad command line). It only runs
# `codesign -d` and `codesign --verify`, which read; nothing is signed, changed or sent anywhere.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

usage() { sed -n '2,20p' "${BASH_SOURCE[0]}"; }
app=""; team=""
while [ $# -gt 0 ]; do
  case "$1" in
    --team) [ $# -ge 2 ] || { echo "check-signing: --team needs an ID" >&2; exit 2; }; team="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "check-signing: unknown argument: $1" >&2; exit 2 ;;
    *) [ -z "$app" ] || { echo "check-signing: one app only" >&2; exit 2; }; app="$1"; shift ;;
  esac
done
[ -n "$app" ] || { usage >&2; exit 2; }
[ -d "$app" ] || { echo "check-signing: not a folder: $app" >&2; exit 2; }
if [ -n "$team" ] && ! sl_valid_team "$team"; then echo "check-signing: a team ID is 10 upper-case letters or digits" >&2; exit 2; fi
app="$(cd "$app" && pwd -P)"

problems=0
problem() { echo "PROBLEM: $1"; problems=$((problems + 1)); }

# One signed thing: path, label for messages. Reads codesign's description (stderr) and its entitlements (stdout).
seen_team=""
check_one() {
  local path="$1" label="$2" rel="$3" info ents keys key allowed_file want_dlv=0 found_dlv=0
  info="$(codesign -dvvv "$path" 2>&1)" || {
    problem "$label: not signed"
    return
  }
  local t verify
  t="$(printf '%s\n' "$info" | sed -n 's/^TeamIdentifier=//p' | head -1)"
  if [ -z "$t" ] || [ "$t" = "not set" ]; then
    problem "$label: no team (ad hoc or unsigned)"
  else
    # The first Authority line is the signing certificate itself; Apple Development has a team too but may not ship.
    printf '%s\n' "$info" | sed -n 's/^Authority=//p' | head -1 | grep -q '^Developer ID Application:' \
      || problem "$label: not signed with a \"Developer ID Application\" certificate (signed as: $(printf '%s\n' "$info" | sed -n 's/^Authority=//p' | head -1 | sed 's/ ([A-Z0-9]*)$//'))"
    [ -z "$team" ] || [ "$t" = "$team" ] || problem "$label: signed with team $t, not $team"
    if [ -z "$seen_team" ]; then seen_team="$t"
    elif [ "$seen_team" != "$t" ]; then problem "$label: signed with team $t, but other files have team $seen_team"; fi
  fi
  printf '%s\n' "$info" | grep -E '^CodeDirectory .*flags=0x[0-9a-fA-F]+\(' | grep -q 'runtime' \
    || problem "$label: no hardened runtime flag"
  printf '%s\n' "$info" | grep -q '^Timestamp=' || problem "$label: no secure timestamp"
  # The designated requirement (not only the certificate's name): Apple's own root, a Developer ID Certification Authority
  # intermediate (OID ...100.6.2.6), a Developer ID Application leaf (OID ...100.6.1.13) and this team in the leaf's OU. A
  # requirement text is given to codesign as -R=TEXT. Without --team the item's own team is used (the files must agree anyway).
  verify="$(codesign --verify --strict --deep --all-architectures "-R=$(sl_designated_requirement "${team:-$t}")" "$path" 2>&1)" \
    || problem "$label: codesign --verify failed: $(printf '%s\n' "$verify" | head -1 | sed "s|^$path: ||")"

  ents="$(codesign -d --entitlements :- "$path" 2>/dev/null || true)"
  keys="$(printf '%s' "$ents" | tr '\n\t' '  ' | grep -oE '<key>[^<]*</key> *<(true|string|integer|array|dict|data|real)' | sed -E 's|<key>([^<]*)</key> *<.*|\1|' || true)"
  allowed_file="$(sl_entitlements_for "$rel")"
  [ -n "$allowed_file" ] && want_dlv=1
  while IFS= read -r key; do
    [ -n "$key" ] || continue
    case "$key" in
      com.apple.security.get-task-allow) problem "$label: has get-task-allow" ;;
      com.apple.security.cs.disable-library-validation)
        found_dlv=1
        [ "$want_dlv" -eq 1 ] || problem "$label: has disable-library-validation, which only the engines interpreter may carry" ;;
      *) problem "$label: has the entitlement $key, which nothing may carry" ;;
    esac
  done <<<"$keys"
  if [ "$want_dlv" -eq 1 ] && [ "$found_dlv" -eq 0 ]; then problem "$label: lacks disable-library-validation, which it needs"; fi
}

count=0
check_one "$app" "$(basename "$app")" ""
count=$((count + 1))
while IFS= read -r f; do
  [ -n "$f" ] || continue
  rel="${f#"$app"/}"
  # The app's own main executable is covered by the check of the app bundle above, which is what codesign signs.
  check_one "$f" "$rel" "$rel"
  count=$((count + 1))
done < <(sl_macho_files "$app")
while IFS= read -r b; do
  [ -n "$b" ] || continue
  check_one "$b" "${b#"$app"/}" "${b#"$app"/}"
  count=$((count + 1))
done < <(sl_nested_bundles "$app")

if [ "$problems" -gt 0 ]; then
  echo "check-signing: FAIL: $problems problem(s) in $count signed item(s) in $app"
  exit 1
fi
echo "check-signing: OK: $count item(s) in $app are signed with team ${seen_team:-?}, hardened, timestamped, with the expected entitlements only"

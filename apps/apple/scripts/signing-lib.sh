#!/usr/bin/env bash
# Shared by release-mac.sh, check-signing.sh and signing-setup.sh. Meant to be sourced, not run.
# Everything here only reads: the team file, the keychain's list of signing identities, and files in an app.
# Environment (for the tests): MIDSTORY_SIGNING_LOCAL, the local team file to read instead of apps/apple/Signing.local.xcconfig;
# honoured only when MIDSTORY_TESTING=1 is also set.

sl_here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
sl_apple="$(cd "$sl_here/.." && pwd -P)"
sl_map="$sl_apple/Entitlements/entitlements.map"
sl_local_file="$sl_apple/Signing.local.xcconfig"
[ "${MIDSTORY_TESTING:-}" != "1" ] || sl_local_file="${MIDSTORY_SIGNING_LOCAL:-$sl_local_file}"

# 10 upper-case letters or digits.
sl_valid_team() { [[ "$1" =~ ^[A-Z0-9]{10}$ ]]; }

# sl_designated_requirement TEAM: the code requirement every file of a release must satisfy, as text for `codesign -R=`:
# anchored in Apple's root, issued under the Developer ID Certification Authority (1.2.840.113635.100.6.2.6), a Developer ID
# Application leaf (1.2.840.113635.100.6.1.13), and the team in the leaf's subject OU.
sl_designated_requirement() {
  printf 'anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = "%s"' "$1"
}

# The team in the local file, or nothing.
sl_local_team() {
  [ -f "$sl_local_file" ] || return 0
  sed -n 's|^[[:space:]]*DEVELOPMENT_TEAM[[:space:]]*=[[:space:]]*\([^[:space:]/]*\).*$|\1|p' "$sl_local_file" | tail -1
}

# sl_identity KIND TEAM: the SHA-1 of the first valid keychain identity named "KIND: ... (TEAM)". Read-only.
# Developer ID Application certificates carry the team ID in the brackets. Apple Development ones carry a personal ID instead,
# so for those pass an empty TEAM and any Apple Development identity matches; to know the team of an Apple Development
# certificate, use sl_development_teams below.
sl_identity() {
  local kind="$1" team="$2" list
  list="$(security find-identity -v -p codesigning 2>/dev/null)" || return 0
  printf '%s\n' "$list" | awk -v kind="$kind" -v team="$team" '
    { i = index($0, "\"" kind ": "); if (i == 0) next
      if (team != "" && index($0, "(" team ")\"") == 0) next
      for (j = 1; j <= NF; j++) if ($j ~ /^[0-9A-Fa-f]{40}$/) { print $j; exit } }'
}

# sl_development_teams: one line per valid "Apple Development" identity in the keychain, "SHA1 TEAM", where TEAM is the OU
# (organizational unit) in the certificate's subject. That OU is the team ID; the ID in the name's brackets is a personal one,
# so the name cannot tell which team a certificate is for. TEAM is empty when the certificate cannot be read. Read-only:
# `security find-identity` and `security find-certificate -a -Z -p` (every certificate as PEM, each after a "SHA-1 hash:" line),
# and `openssl x509` on the text it prints.
sl_development_teams() {
  local sha pem certs ou
  certs="$(security find-certificate -a -Z -p 2>/dev/null)" || certs=""
  security find-identity -v -p codesigning 2>/dev/null | awk '
    { i = index($0, "\"Apple Development: "); if (i == 0) next
      for (j = 1; j <= NF; j++) if ($j ~ /^[0-9A-Fa-f]{40}$/) { print $j; break } }' | while IFS= read -r sha; do
    pem="$(printf '%s\n' "$certs" | awk -v sha="$sha" '
      /^SHA-1 hash:/ { on = (toupper($3) == toupper(sha)); next }
      on && /-----BEGIN CERTIFICATE-----/ { keep = 1 }
      on && keep { print }
      on && /-----END CERTIFICATE-----/ { exit }')"
    ou=""
    if [ -n "$pem" ]; then
      ou="$(printf '%s\n' "$pem" | openssl x509 -noout -subject -nameopt RFC2253 2>/dev/null \
        | sed 's/^subject=//' | tr ',' '\n' | sed -n 's/^OU=//p' | head -1)"
    fi
    printf '%s %s\n' "$sha" "$ou"
  done
}

# The name of an identity, for messages: sl_identity_name SHA1.
sl_identity_name() {
  security find-identity -v -p codesigning 2>/dev/null | grep "$1" | sed -n 's/^[^"]*"\(.*\)".*$/\1/p' | head -1
}

# Does notarytool have a working profile of this name? Newer Xcode keeps the profile where `security` can't see it, so this asks
# notarytool itself: `history` makes one read-only call to Apple with the stored sign-in and prints no secret.
sl_notary_profile_exists() {
  xcrun notarytool history --keychain-profile "$1" >/dev/null 2>&1
}

# Every Mach-O file under APP (found by content, not by name; links are skipped), one per line, deepest paths first so that
# signing in this order signs nested code before what holds it.
sl_macho_files() {
  find "$1" -type f -print0 | xargs -0 file -0 -h --mime-type 2>/dev/null \
    | while IFS= read -r -d '' path; do
        IFS= read -r rest || true
        case "$rest" in *application/x-mach-binary*) printf '%s\n' "$path" ;; esac
      done \
    | awk -F/ '{ print NF "\t" $0 }' | LC_ALL=C sort -t "$(printf '\t')" -k1,1nr -k2 | cut -f2-
}

# Every nested bundle (.framework, .xpc, .app) inside APP, real folders only (links are not followed), deepest first, one per line.
# Signing a program inside a bundle is not enough: the bundle's own signature seals its files, so each bundle is signed after what
# it holds, and the app last (Sparkle's framework holds an Updater.app and two XPC services).
sl_nested_bundles() {
  find "$1" -mindepth 1 -type d \( -name '*.framework' -o -name '*.xpc' -o -name '*.app' \) -print \
    | awk -F/ '{ print NF "\t" $0 }' | LC_ALL=C sort -t "$(printf '\t')" -k1,1nr -k2 | cut -f2-
}

# sl_entitlements_for RELPATH: the entitlements file (absolute) the map assigns to a path inside the app, or nothing.
sl_entitlements_for() {
  local rel="$1" pattern file
  [ -f "$sl_map" ] || return 0
  while read -r pattern file; do
    case "$pattern" in ''|'#'*) continue ;; esac
    # shellcheck disable=SC2254
    case "$rel" in $pattern) printf '%s\n' "$sl_apple/Entitlements/$file"; return 0 ;; esac
  done <"$sl_map"
}

# sl_strip_sparkle_xpc APP: delete the XPC services Sparkle's framework carries (an app that is not sandboxed never uses them, and
# an unused signed service is more to ship), with the link to them at the framework's top. Nothing else is touched.
sl_strip_sparkle_xpc() {
  local fw
  while IFS= read -r fw; do
    [ -n "$fw" ] || continue
    rm -rf "$fw"/Versions/*/XPCServices
    [ ! -L "$fw/XPCServices" ] || rm -f "$fw/XPCServices"
  done < <(find "$1" -type d -name Sparkle.framework -print)
}

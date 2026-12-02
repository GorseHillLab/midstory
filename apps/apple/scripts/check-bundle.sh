#!/usr/bin/env bash
# Check a built runtime the way the services will use it.
#
# Usage: check-bundle.sh RUNTIME_DIR
# It makes a temporary home with `midstory init` (an invented, empty notes folder inside a temporary folder), renders the
# launchd plists for that home with the bundled runtime (the scheduler code in the bundle, run by the bundle's own Python; no
# logic is copied here), then runs the exact ProgramArguments of the tick plist, and of the lookout plist plus `--help`, then
# `doctor`. The runtime folder is hashed before and after; any difference (a write into the bundle) fails the check.
# Everything runs with a clean environment (HOME and TMPDIR are the temporary folder, PATH is the system folders), passes
# --home, and installs nothing: no launchd job, no files in the real home folder. Doctor's own exit status is not the verdict:
# it reports the missing `claude` command as a problem on a build Mac, which is not the bundle's fault.
set -euo pipefail

die() { echo "check-bundle: FAIL: $*" >&2; exit 1; }

[ $# -eq 1 ] || { sed -n '2,11p' "${BASH_SOURCE[0]}"; exit 2; }
[ -d "$1" ] || die "not a folder: $1"
rt="$(cd "$1" && pwd -P)"
[ -x "$rt/bin/python3" ] || die "$rt/bin/python3 is missing"
py="$rt/bin/python3"

tmp="$(mktemp -d "${TMPDIR:-/tmp}/midstory-check.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/home-dir"
home="$tmp/home-dir/midstory-home"

sha_tool() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$@"; else sha256sum "$@"; fi; }

# A hash of every file's content, every link and its target, and every folder, so adding, changing or removing anything shows.
# find -exec needs a command, not a shell function, so the file-hash step is a variable.
if command -v shasum >/dev/null 2>&1; then sha256_cmd="shasum -a 256"; else sha256_cmd="sha256sum"; fi
hash_tree() {
  (
    cd "$1"
    {
      # shellcheck disable=SC2086
      find . -type f -exec $sha256_cmd {} +
      find . -type l -exec sh -c 'for f; do printf "L %s -> %s\n" "$f" "$(readlink "$f")"; done' sh {} +
      find . -type d | sed 's/^/D /'
    } | LC_ALL=C sort | sha_tool | cut -d' ' -f1
  )
}

# The bundle runs in a clean environment, with the temporary folder as HOME.
run() { env -i HOME="$tmp/home-dir" TMPDIR="$tmp/home-dir" PATH=/usr/bin:/bin "$@"; }

before="$(hash_tree "$rt")"

echo "Making a temporary home"
run "$py" -I -B -m midstory init "$home" --managed --zone UTC >"$tmp/init.out" 2>&1 || { cat "$tmp/init.out" >&2; die "midstory init failed"; }

# Render the plists with the bundle's own scheduler code, and write each ProgramArguments, NUL-separated, to a file.
echo "Rendering the launchd plist"
run "$py" -I -B - "$home" "$tmp" <<'PYEOF' || die "could not render the plist with the bundled runtime"
import plistlib, sys
from pathlib import Path
from midstory import scheduler
from midstory.cli.common import scheduler_args
home, out = Path(sys.argv[1]), Path(sys.argv[2])
a = scheduler_args(home, "launchd")
files = scheduler.render("launchd", home=a["home"], command=a["command"], path_env=a["path_env"], lookout=True)
for name, text in files.items():
    data = plistlib.loads(text.encode("utf-8"))
    which = "tick" if data["Label"] == scheduler.label(home) else "lookout"
    (out / (which + ".args")).write_bytes(b"\0".join(x.encode("utf-8") for x in data["ProgramArguments"]) + b"\0")
PYEOF
[ -s "$tmp/tick.args" ] && [ -s "$tmp/lookout.args" ] || die "the plist has no tick or lookout ProgramArguments"

read_args() { # FILE -> the global array ARGS
  ARGS=()
  while IFS= read -r -d '' a; do ARGS+=("$a"); done <"$1"
}

read_args "$tmp/tick.args"
case "${ARGS[0]}" in
  "$rt"/*) ;;
  *) die "the plist runs ${ARGS[0]}, which is not inside the bundle $rt" ;;
esac
echo "tick:    ${ARGS[*]}"
run "${ARGS[@]}" >"$tmp/tick.out" 2>&1 || { cat "$tmp/tick.out" >&2; die "tick failed"; }

read_args "$tmp/lookout.args"
case "${ARGS[0]}" in
  "$rt"/*) ;;
  *) die "the lookout plist runs ${ARGS[0]}, which is not inside the bundle $rt" ;;
esac
echo "lookout: ${ARGS[*]} --help"
run "${ARGS[@]}" --help >"$tmp/lookout.out" 2>&1 || { cat "$tmp/lookout.out" >&2; die "lookout --help failed"; }

echo "doctor"
set +e
run "$py" -I -B -m midstory doctor --home "$home" >"$tmp/doctor.out" 2>&1
rc=$?
set -e
[ "$rc" -le 1 ] || { cat "$tmp/doctor.out" >&2; die "doctor exited with status $rc"; }
grep -q "Traceback" "$tmp/doctor.out" && { cat "$tmp/doctor.out" >&2; die "doctor crashed"; }
# A missing `claude` command is the build Mac's state, not the bundle's. Any other problem is a failure.
if grep '^PROBLEM' "$tmp/doctor.out" | grep -v '`claude`' | grep -q .; then
  cat "$tmp/doctor.out" >&2
  die "doctor reported a problem"
fi

after="$(hash_tree "$rt")"
if [ "$before" != "$after" ]; then
  die "the bundle changed while it ran (before $before, after $after): something wrote into $rt"
fi
echo "OK: the bundle ran tick, lookout --help and doctor, and was not changed ($after)"

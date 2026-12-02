#!/usr/bin/env bash
# Report the size of a built runtime: the kernel interpreter, the engines copy (engines-python/) and their sum, and the PATH a
# Finder-opened app gets on this Mac.
#
# Usage: sizes.sh [RUNTIME_DIR]   (default: apps/apple/build/runtime, beside this script)
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
rt="${1:-$here/../build/runtime}"
[ -d "$rt" ] || { echo "sizes: not a folder: $rt" >&2; exit 1; }
rt="$(cd "$rt" && pwd -P)"

kb() { du -sk "$1" | cut -f1; }
mb() { awk -v k="$1" 'BEGIN { printf "%.1f MB", k / 1024 }'; }

total="$(kb "$rt")"
if [ -d "$rt/engines-python" ]; then engines="$(kb "$rt/engines-python")"; else engines=0; fi
kernel=$((total - engines))
echo "runtime (kernel interpreter and the Midstory package): $(mb "$kernel")"
echo "engines-python (second interpreter for the engines venv): $(mb "$engines")"
echo "both: $(mb "$total")"

echo
if [ "$(uname -s)" = "Darwin" ]; then
  p="$(/bin/launchctl getenv PATH 2>/dev/null || true)"
  if [ -n "$p" ]; then
    echo "PATH a Finder-opened app gets (launchctl getenv PATH, set in this login session): $p"
  else
    echo "PATH a Finder-opened app gets: launchctl getenv PATH is unset here, so apps get launchd's user-domain default: /usr/bin:/bin:/usr/sbin:/sbin"
  fi
else
  echo "PATH a Finder-opened app gets: not measured (this is not macOS)"
fi

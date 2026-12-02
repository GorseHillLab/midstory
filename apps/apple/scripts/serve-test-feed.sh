#!/usr/bin/env bash
# Serve a folder (an appcast.xml and the zips it names) on 127.0.0.1 for the hands-on update test. Nothing else is reachable.
#
# Usage: serve-test-feed.sh DIR [--port N]
#   DIR       the folder release-mac.sh --appcast wrote. Only this folder is served; no listing, GET and HEAD only.
#   --port N  default 8123. 0 picks a free port. The address is printed first.
# A Debug build with SPARKLE_FEED_URL = http://127.0.0.1:N/appcast.xml accepts it (and only a Debug build does). Stop with Ctrl-C.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
die() { echo "serve-test-feed: $*" >&2; exit 1; }
dir=""; port=8123
while [ $# -gt 0 ]; do
  case "$1" in
    --port) [ $# -ge 2 ] || die "--port needs a number"; port="$2"; shift 2 ;;
    -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;;
    -*) die "unknown argument: $1" ;;
    *) [ -z "$dir" ] || die "one folder only"; dir="$1"; shift ;;
  esac
done
[ -n "$dir" ] || die "give the folder to serve"
[ -d "$dir" ] || die "$dir is not a folder"
[[ "$port" =~ ^[0-9]+$ ]] || die "the port must be a number"
exec /usr/bin/env python3 -I "$here/serve_feed.py" "$dir" --port "$port"

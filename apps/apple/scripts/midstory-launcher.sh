#!/bin/sh
# Runs the Midstory inside this app. Installed as ~/.local/bin/midstory by the app's "Install the midstory command".
self="$0"
while [ -L "$self" ]; do
  dir="$(cd "$(dirname "$self")" && pwd -P)"
  self="$(readlink "$self")"
  case "$self" in /*) ;; *) self="$dir/$self" ;; esac
done
here="$(cd "$(dirname "$self")" && pwd -P)"
exec "$here/runtime/bin/python3" -I -B -m midstory "$@"

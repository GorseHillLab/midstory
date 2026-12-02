#!/bin/sh
# One-time (and safe to repeat) setup for working on this repo: turns on the pre-push leak
# scanner and records which commit email is allowed to be published.
set -e
root=$(git rev-parse --show-toplevel)
cd "$root"

if [ "$(git config --get core.hooksPath || true)" = ".githooks" ]; then
  echo "core.hooksPath already .githooks"
else
  git config core.hooksPath .githooks
  echo "set core.hooksPath to .githooks"
fi
if [ -f .githooks/pre-push ]; then chmod +x .githooks/pre-push; fi

email=$(git config --get user.email || true)
if [ -z "$email" ]; then
  echo "no user.email set in this repo; set it, then run this script again" >&2
  exit 1
fi
if git config --get-all leakscan.allowedEmail | grep -qxF "$email"; then
  echo "leakscan.allowedEmail already lists this repo's user.email"
else
  git config --add leakscan.allowedEmail "$email"
  echo "added this repo's user.email to leakscan.allowedEmail"
fi

#!/usr/bin/env bash
# Run the test suite on another machine over ssh (for example a Linux box, so a change is tested on macOS and Linux
# before it is merged). The host comes from the command line; nothing about any machine is kept in this file.
set -euo pipefail

UV_VERSION=0.9.22

usage() {
  cat <<'EOF'
usage: tools/test-remote.sh [--check | --setup] HOST [REF]

  HOST     an ssh destination; an alias from your ssh config works
  REF      the git ref to test (default HEAD); that commit is sent as a git bundle, not your working folder

  (none)   check REF out in a fresh temporary folder on HOST, run `uv run pytest -q` there, delete the
           folder, and exit with pytest's exit code
  --check  say whether HOST can run the tests (uv reachable from a non-interactive ssh shell, git, Python);
           changes nothing
  --setup  install uv on HOST for that user if it is missing (uv's official installer, into ~/.local/bin,
           shell profiles left alone), then run --check
EOF
}

mode=test
case "${1:-}" in
  --check) mode=check; shift ;;
  --setup) mode=setup; shift ;;
  -h|--help) usage; exit 0 ;;
esac
[ $# -ge 1 ] && [ $# -le 2 ] || { usage >&2; exit 2; }
host=$1
ref=${2:-HEAD}

# Finds uv on the remote side: a non-interactive ssh shell often has no ~/.local/bin on its PATH.
find_uv='uv=$(command -v uv || true)
for c in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do [ -n "$uv" ] || { [ -x "$c" ] && uv=$c; } || true; done
'

remote() { ssh -o BatchMode=yes -o ConnectTimeout=15 "$host" "$@"; }

check() {
  remote "$find_uv"'
ok=0
if [ -n "$uv" ]; then echo "uv: $("$uv" --version)"; else echo "uv: missing; run tools/test-remote.sh --setup HOST"; ok=1; fi
if command -v git >/dev/null; then echo "git: found"; else echo "git: missing"; ok=1; fi
py=$(command -v python3 || true)
if [ -n "$py" ] && "$py" -c "import sys; sys.exit(sys.version_info < (3, 10))"; then
  echo "python: $("$py" --version 2>&1)"
else
  echo "python: no 3.10 or newer on PATH; uv will download one"
fi
exit $ok'
}

setup() {
  remote "$find_uv"'
if [ -n "$uv" ]; then echo "uv already installed: $uv"; exit 0; fi
command -v curl >/dev/null || { echo "curl is missing; install uv by hand (docs.astral.sh/uv)"; exit 1; }
curl -LsSf "https://astral.sh/uv/'"$UV_VERSION"'/install.sh" | env UV_NO_MODIFY_PATH=1 sh'
  check
}

run_tests() {
  sha=$(git rev-parse --verify -q "$ref^{commit}") || { echo "test-remote: $ref is not a commit here" >&2; exit 2; }
  echo "testing $(git rev-parse --short "$sha") on $host"
  # A bundle, not a bare tree, so tests that read the repo's own history get a real checkout.
  # git bundle needs a ref name, so a temporary ref points at the commit while the bundle is made.
  tmpref=refs/test-remote/$$
  git update-ref "$tmpref" "$sha"
  trap 'git update-ref -d "$tmpref"' EXIT
  git bundle create - "$tmpref" 2>/dev/null | remote "$find_uv"'
set -e
[ -n "$uv" ] || { echo "uv is missing on this host; run tools/test-remote.sh --setup HOST" >&2; exit 2; }
d=$(mktemp -d)
trap "rm -rf \"$d\"" EXIT
cat > "$d/repo.bundle"
git init -q "$d/repo"
cd "$d/repo"
git fetch -q "$d/repo.bundle" '"$tmpref"'
git checkout -q --detach '"$sha"'
"$uv" run --quiet pytest -q'
}

cd "$(git rev-parse --show-toplevel)"
case $mode in
  check) check ;;
  setup) setup ;;
  test) run_tests ;;
esac

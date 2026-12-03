#!/usr/bin/env bash
# Check a built runtime the way the services will use it.
#
# Usage: check-bundle.sh RUNTIME_DIR
# It makes a temporary home with `midstory init` (an invented, empty notes folder inside a temporary folder), renders the
# launchd plists for that home with the bundled runtime (the scheduler code in the bundle, run by the bundle's own Python; no
# logic is copied here), then runs the exact ProgramArguments of the tick plist, and of the lookout plist plus `--help`, then
# `doctor`; then it starts the Lookout for real (the plist's own arguments, on a free loopback port set in the temporary
# home's config.toml), waits for it, pairs an app through the API with a code minted by the bundled runtime, checks /hello,
# /summary and /proof, checks an Origin header is refused, and stops it with SIGTERM (it must exit 0).
# The runtime folder is hashed before and after; any difference (a write into the bundle) fails the check.
# Everything runs with a clean environment (HOME and TMPDIR are the temporary folder, PATH is the system folders), passes
# --home, and installs nothing: no launchd job, no files in the real home folder. Doctor's own exit status is not the verdict:
# it reports the missing `claude` command as a problem on a build Mac, which is not the bundle's fault.
set -euo pipefail

die() { echo "check-bundle: FAIL: $*" >&2; exit 1; }

[ $# -eq 1 ] || { sed -n '2,14p' "${BASH_SOURCE[0]}"; exit 2; }
[ -d "$1" ] || die "not a folder: $1"
rt="$(cd "$1" && pwd -P)"
[ -x "$rt/bin/python3" ] || die "$rt/bin/python3 is missing"
py="$rt/bin/python3"

tmp="$(mktemp -d "${TMPDIR:-/tmp}/midstory-check.XXXXXX")"
lookout_pid=""
# Always stop a Lookout this script started (SIGTERM, then SIGKILL if it will not go), then remove the temporary folder.
cleanup() {
  if [ -n "$lookout_pid" ] && kill -0 "$lookout_pid" 2>/dev/null; then
    kill -TERM "$lookout_pid" 2>/dev/null || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$lookout_pid" 2>/dev/null || break; sleep 0.2; done
    kill -KILL "$lookout_pid" 2>/dev/null || true
    wait "$lookout_pid" 2>/dev/null || true
  fi
  rm -rf "$tmp"
}
trap cleanup EXIT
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

# ---- the Lookout, for real ----------------------------------------------------------------------------------------------
# A small client run by the bundled Python (isolated mode): `wait PORT PID SECONDS` until the server answers or the process
# dies; `verify PORT CODE` pairs and checks the API. One line per check; "FAIL: why" and exit 1 on a failure.
cat >"$tmp/client.py" <<'PYEOF'
import hashlib, hmac, http.client, json, os, sys, time


def fail(msg):
    print("FAIL: " + msg)
    sys.exit(1)


def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = {}
    return r.status, parsed


if sys.argv[1] == "wait":
    port, pid, secs = int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
    end = time.time() + secs
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            fail("the Lookout stopped before it answered")
        try:
            call(port, "GET", "/api/v1/hello")
            sys.exit(0)
        except OSError:
            time.sleep(0.2)
    fail("the Lookout did not answer within %g seconds" % secs)

port, code = int(sys.argv[2]), sys.argv[3]
st, body = call(port, "POST", "/api/v1/pair", {"code": code, "kind": "app", "name": "Bundle check", "platform": "other"})
if st != 200 or body.get("schema") != "midstory.api.paired/1" or not body.get("token"):
    fail("pairing answered %s %s" % (st, body))
token, device = body["token"], body["device_id"]
print("paired an app through /api/v1/pair")
auth = {"Authorization": "Bearer " + token}
for name in ("hello", "summary"):
    st, body = call(port, "GET", "/api/v1/" + name, headers=auth)
    if st != 200 or body.get("schema") != "midstory.api.%s/1" % name:
        fail("/api/v1/%s answered %s %s" % (name, st, body))
    print("/api/v1/%s answered 200 with its schema" % name)
challenge = "bundle-check-0123456789"
st, body = call(port, "GET", "/api/v1/proof?c=%s&d=%s" % (challenge, device))
key = hashlib.sha256(token.encode()).hexdigest()
want = hmac.new(key.encode(), challenge.encode(), hashlib.sha256).hexdigest()
if st != 200 or body.get("schema") != "midstory.api.proof/1" or not hmac.compare_digest(str(body.get("proof")), want):
    fail("/api/v1/proof answered %s and did not match the HMAC computed here" % st)
print("/api/v1/proof matched the HMAC computed here")
st, _ = call(port, "GET", "/api/v1/hello", headers=dict(auth, Origin="http://example.com"))
if st != 403:
    fail("a request with an Origin header answered %s, not 403" % st)
print("a request with an Origin header was refused (403)")
PYEOF

echo "Choosing a free loopback port for the Lookout"
port="$(run "$py" -I -B -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')" \
  || die "could not find a free port"
case "$port" in ''|*[!0-9]*) die "no usable port ($port)" ;; esac
printf '\n[lookout]\nhost = "127.0.0.1"\nport = %s\n' "$port" >>"$home/config.toml"

# The Lookout itself: the plist's exact arguments (with --service), a clean environment, in the background. Not through the
# run() function, so $! is the Python process itself (env replaces itself with it).
read_args "$tmp/lookout.args"
echo "starting the Lookout on 127.0.0.1:$port: ${ARGS[*]}"
env -i HOME="$tmp/home-dir" TMPDIR="$tmp/home-dir" PATH=/usr/bin:/bin "${ARGS[@]}" >"$tmp/lookout-run.out" 2>&1 &
lookout_pid=$!

# On failure, show the Lookout's own output. If it is still running, SIGUSR1 first makes it add every thread's stack (it
# registers Python's fault handler for that signal), so a Lookout that hangs says where; a stand-in without the handler just ends.
lookout_fail() {
  if [ -n "$lookout_pid" ] && kill -0 "$lookout_pid" 2>/dev/null; then
    kill -USR1 "$lookout_pid" 2>/dev/null || true
    sleep 1
  fi
  echo "--- the last 60 lines of the Lookout's own output:" >&2; tail -n 60 "$tmp/lookout-run.out" >&2; die "$1"
}
wait_secs="${MIDSTORY_CHECK_WAIT:-30}"
out="$(run "$py" -I -B "$tmp/client.py" wait "$port" "$lookout_pid" "$wait_secs")" || lookout_fail "lookout start: ${out#FAIL: }"
echo "the Lookout answered"

pair_json="$(run "$py" -I -B -m midstory lookout pair --home "$home" --json --kind app 2>"$tmp/pair.err")" \
  || { cat "$tmp/pair.err" >&2; lookout_fail "lookout pair --json failed"; }
code="$(printf '%s' "$pair_json" | run "$py" -I -B -c 'import json, sys; print(json.load(sys.stdin)["code"])')" \
  || lookout_fail "lookout pair --json printed no code"
echo "minted a pairing code with the bundled runtime"

vrc=0
run "$py" -I -B "$tmp/client.py" verify "$port" "$code" >"$tmp/verify.out" 2>&1 || vrc=$?
cat "$tmp/verify.out"
[ "$vrc" -eq 0 ] || lookout_fail "lookout API check: $(grep '^FAIL' "$tmp/verify.out" | sed 's/^FAIL: //' | head -1)"

kill -TERM "$lookout_pid"
for _ in $(seq 1 75); do kill -0 "$lookout_pid" 2>/dev/null || break; sleep 0.2; done
if kill -0 "$lookout_pid" 2>/dev/null; then lookout_fail "lookout stop: still running 15 seconds after SIGTERM"; fi
lrc=0
wait "$lookout_pid" || lrc=$?
lookout_pid=""
[ "$lrc" -eq 0 ] || { lookout_fail "lookout stop: exited with status $lrc after SIGTERM, not 0"; }
echo "SIGTERM stopped the Lookout with exit status 0"

after="$(hash_tree "$rt")"
if [ "$before" != "$after" ]; then
  die "the bundle changed while it ran (before $before, after $after): something wrote into $rt"
fi
echo "OK: the bundle ran tick, lookout --help, doctor and a real Lookout (pair, hello, summary, proof, Origin refused, SIGTERM), and was not changed ($after)"

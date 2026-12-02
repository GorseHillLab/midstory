#!/usr/bin/env bash
# Put THIS tree's Midstory package into a runtime folder (a copy inside the app, never apps/apple/build/runtime itself), or
# check that what is installed there matches this tree.
#
# Usage: install-package.sh --runtime DIR --stamp FILE [--wheel FILE] [--repo DIR] [--verify] [--allow-any-runtime]
#   --runtime DIR  the runtime folder inside an app (<name>.app/Contents/Resources/runtime; it has bin/python3 and
#                  lib/pythonX.Y/site-packages). Anything else is refused, so a wrong path can't make this delete elsewhere.
#   --allow-any-runtime  accept a runtime folder anywhere (for the tests, which use a fake one).
#   --stamp FILE   where the build record goes (install) or is read from (--verify): the commit and the package hash, as JSON.
#   --wheel FILE   install this wheel; default: `uv build --wheel` on --repo.
#   --repo DIR     the Midstory checkout. Default: the one this script is in.
#   --verify       install nothing: fail unless the installed package and the build record match this tree.
# Install replaces only site-packages/midstory and its dist-info (old bytecode goes with them), then compiles the new files the
# way build-runtime.sh does. The hash covers every file under the installed midstory/ (never __pycache__); the tree's side of the
# comparison reads the same file names from the checkout, so a stale wheel fails; and every file git tracks under midstory/,
# modules/ and demo/ must be in the installed copy (a stylesheet, font or module file the wheel left out fails).
# Environment: PYTHON, the Python that unpacks the wheel and hashes (default: python3); it runs with -I. Honoured only when
# MIDSTORY_TESTING=1 is also set.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo="$(cd "$here/../../.." && pwd -P)"
py="python3"
[ "${MIDSTORY_TESTING:-}" != "1" ] || py="${PYTHON:-$py}"   # the override counts only with the test switch

die() { echo "install-package: $*" >&2; exit 1; }

runtime=""; stamp=""; wheel=""; verify=0; any_runtime=0
while [ $# -gt 0 ]; do
  case "$1" in
    --runtime) [ $# -ge 2 ] || die "--runtime needs a folder"; runtime="$2"; shift 2 ;;
    --stamp)   [ $# -ge 2 ] || die "--stamp needs a file"; stamp="$2"; shift 2 ;;
    --wheel)   [ $# -ge 2 ] || die "--wheel needs a file"; wheel="$2"; shift 2 ;;
    --repo)    [ $# -ge 2 ] || die "--repo needs a folder"; repo="$(cd "$2" && pwd -P)"; shift 2 ;;
    --verify)  verify=1; shift ;;
    --allow-any-runtime) any_runtime=1; shift ;;
    -h|--help) sed -n '2,20p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[ -n "$runtime" ] && [ -d "$runtime" ] || die "--runtime needs an existing folder"
[ -n "$stamp" ] || die "--stamp is required"
runtime="$(cd "$runtime" && pwd -P)"
case "$runtime" in
  *.app/Contents/Resources/runtime) ;;
  *) [ "$any_runtime" -eq 1 ] || die "$runtime is not <name>.app/Contents/Resources/runtime; refusing to write there" ;;
esac
[ -x "$runtime/bin/python3" ] || die "$runtime/bin/python3 is missing: that is not a runtime"

# Where site-packages is: exactly one lib/python3.* (not engines-python's).
sites=("$runtime"/lib/python3.*/site-packages)
[ "${#sites[@]}" -eq 1 ] && [ -d "${sites[0]}" ] || die "expected exactly one lib/python3.*/site-packages in $runtime"
# Resolve every link: what is written and deleted below must really be inside the runtime.
site="$(cd "${sites[0]}" && pwd -P)"
case "$site" in
  "$runtime"/*) ;;
  *) die "site-packages resolves to $site, outside $runtime; refusing to write there" ;;
esac

# The commit this tree is at, "-dirty" when anything is uncommitted.
commit="unknown"
if command -v git >/dev/null 2>&1 && git -C "$repo" rev-parse --git-dir >/dev/null 2>&1; then
  commit="$(git -C "$repo" rev-parse HEAD)"
  if [ -n "$(git -C "$repo" status --porcelain --untracked-files=normal 2>/dev/null)" ]; then commit="$commit-dirty"; fi
fi

if [ "$verify" -eq 0 ]; then
  work="$(mktemp -d "${TMPDIR:-/tmp}/midstory-package.XXXXXX")"
  trap 'rm -rf "$work"' EXIT
  if [ -z "$wheel" ]; then
    mkdir "$work/wheel"
    command -v uv >/dev/null 2>&1 || die "uv is not installed (it builds the wheel); or pass --wheel FILE"
    uv build --wheel --out-dir "$work/wheel" "$repo" >&2 || die "uv build failed"
    wheel="$(ls "$work/wheel"/*.whl | head -n 1)"
  fi
  [ -f "$wheel" ] || die "wheel not found: $wheel"
  # Unpack into a scratch folder first, so a bad wheel changes nothing in the runtime.
  mkdir "$work/new"
  "$py" -I - "$wheel" "$work/new" <<'PYEOF' || die "could not unpack the wheel; the runtime was not changed"
import re, sys, zipfile
wheel, out = sys.argv[1], sys.argv[2]
z = zipfile.ZipFile(wheel)
names = z.namelist()
for n in names:
    top = n.split("/")[0]
    if n.startswith("/") or ".." in n.split("/") or "\\" in n:
        sys.exit("refusing wheel member %r" % n)
    if not (top == "midstory" or re.fullmatch(r"midstory-[^/]+\.dist-info", top)):
        sys.exit("the wheel holds something besides the midstory package: %r" % n)
meta = [n for n in names if n.endswith(".dist-info/METADATA")]
if len(meta) != 1:
    sys.exit("the wheel has no single METADATA file")
needed = []
for line in z.read(meta[0]).decode("utf-8").splitlines():
    if line.startswith("Requires-Dist:"):
        spec = line.split(":", 1)[1].strip()
        marker = spec.partition(";")[2].strip()
        if marker:  # a marker (python_version < 3.11 for tomli) never applies to the bundled Python; extras are not installed
            continue
        needed.append(spec)
if needed:
    sys.exit("the wheel has runtime dependencies, which the bundle does not download:\n  " + "\n  ".join(needed))
z.extractall(out)
PYEOF
  # Replace only the package and its dist-info (with any old bytecode inside them).
  rm -rf "$site/midstory" "$site"/midstory-*.dist-info
  mv "$work/new/midstory" "$site/midstory"
  for d in "$work/new"/midstory-*.dist-info; do mv "$d" "$site/"; done
  "$runtime/bin/python3" -I -B -m compileall -q -j 1 --invalidation-mode unchecked-hash "$site/midstory" >/dev/null \
    || die "compileall failed"
fi

# The hash of the installed package, and the same files read from the tree.
"$py" -I - "$site" "$repo" "$commit" "$stamp" "$verify" <<'PYEOF'
import hashlib, json, os, sys
site, repo, commit, stamp, verify = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] == "1"

def files(root):
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for n in names:
            out.append(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
    return sorted(out)

# pyproject's wheel force-includes two folders of the checkout into the package.
FORCED = {"_data/modules/": "modules/", "_data/demo/": "demo/"}

def tree_path(n):
    for inside, outside in FORCED.items():
        if n.startswith(inside):
            return os.path.join(repo, outside + n[len(inside):])
    return os.path.join(repo, "midstory", n)

def digest(path_of, names):
    h = hashlib.sha256()
    for n in names:
        with open(path_of(n), "rb") as f:
            h.update(n.encode() + b"\0" + hashlib.sha256(f.read()).digest())
    return h.hexdigest()

installed_root = os.path.join(site, "midstory")
if not os.path.isdir(installed_root):
    sys.exit("install-package: FAIL: no midstory package in the runtime")
names = files(installed_root)
got = digest(lambda n: os.path.join(installed_root, n), names)
tree_root = os.path.join(repo, "midstory")
missing = [n for n in names if not os.path.isfile(tree_path(n))]
if missing:
    sys.exit("install-package: FAIL: the installed package has files this tree does not: %s" % ", ".join(missing[:5]))
if got != digest(tree_path, names):
    sys.exit("install-package: FAIL: the installed midstory package differs from this tree's midstory/")
# Every file of the tree that git tracks under midstory/, modules/ and demo/ must be in the package: nothing left out.
import subprocess

def tracked():
    try:
        out = subprocess.run(["git", "-C", repo, "ls-files", "-z", "--", "midstory", "modules", "demo"],
                             capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    found = []
    for n in out.decode("utf-8").split("\0"):
        if not n or not os.path.isfile(os.path.join(repo, n)):  # a tracked file deleted in the working tree is not expected
            continue
        for outside, inside in (("modules/", "_data/modules/"), ("demo/", "_data/demo/")):
            if n.startswith(outside):
                found.append(inside + n[len(outside):])
                break
        else:
            found.append(n[len("midstory/"):])
    return found

expected = tracked()
if expected is None:  # no git here: every file of the tree's midstory/ (never bytecode)
    expected = files(tree_root)
have = set(names)
absent = [n for n in expected if n not in have]
if absent:
    sys.exit("install-package: FAIL: files this tree tracks are missing from the installed package: %s" % ", ".join(absent[:5]))
if verify:
    try:
        with open(stamp, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        sys.exit("install-package: FAIL: the build record %s is missing or unreadable" % stamp)
    if rec.get("commit") != commit:
        sys.exit("install-package: FAIL: the app was built from %s but this tree is at %s" % (rec.get("commit"), commit))
    if rec.get("package_sha256") != got:
        sys.exit("install-package: FAIL: the build record's package hash is not the installed package's")
    print("The installed package matches this tree (%s)" % commit)
else:
    with open(stamp, "w", encoding="utf-8") as f:
        json.dump({"commit": commit, "package_sha256": got}, f, indent=2)
        f.write("\n")
    print("Installed this tree's package (%s, %s...)" % (commit, got[:12]))
PYEOF

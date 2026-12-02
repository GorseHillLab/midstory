#!/usr/bin/env bash
# Build the Mac app's bundled Python runtime: a pinned python-build-standalone CPython, trimmed, with the Midstory wheel
# installed and bytecode compiled, plus a second pristine copy of the interpreter (engines-python/) for the speech engines venv.
#
# Usage: build-runtime.sh [--from ARCHIVE] [--out DIR] [--wheel FILE]
#   --from ARCHIVE  use this archive; works offline. Without it, the pinned archive is downloaded (the only network step).
#   --out DIR       output folder; must not exist or must be empty. Default: apps/apple/build/runtime
#   --wheel FILE    install this wheel instead of running `uv build --wheel` on this tree.
# Environment:
#   MIDSTORY_RUNTIME_PIN  path of a pin file to use instead of runtime.pin (the tests use this).
#   PYTHON                the Python that checks archive members and the wheel (default: python3); it runs with -I.
#   Both are honoured only when MIDSTORY_TESTING=1 is also set; without that switch they are ignored.
# The archive's SHA-256 is checked against the pin BEFORE anything is extracted. Nothing is ever deleted except folders this
# script made itself.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo="$(cd "$here/../../.." && pwd -P)"
# The two test overrides count only with the test switch MIDSTORY_TESTING=1; otherwise the real pin and python3 are used.
pin="$here/runtime.pin"; py="python3"
if [ "${MIDSTORY_TESTING:-}" = "1" ]; then pin="${MIDSTORY_RUNTIME_PIN:-$pin}"; py="${PYTHON:-$py}"; fi

die() { echo "build-runtime: $*" >&2; exit 1; }

from=""; out="$here/../build/runtime"; wheel=""
while [ $# -gt 0 ]; do
  case "$1" in
    --from)  [ $# -ge 2 ] || die "--from needs a file"; from="$2"; shift 2 ;;
    --out)   [ $# -ge 2 ] || die "--out needs a folder"; out="$2"; shift 2 ;;
    --wheel) [ $# -ge 2 ] || die "--wheel needs a file"; wheel="$2"; shift 2 ;;
    -h|--help) sed -n '2,15p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

pinval() { grep -E "^$1=" "$pin" | head -n 1 | cut -d= -f2- || true; }
[ -f "$pin" ] || die "pin file not found: $pin"
want_sha="$(pinval sha256)"; archive_name="$(pinval archive)"; release="$(pinval release)"; minor="$(pinval python_minor)"
case "$want_sha" in *[!0-9a-f]*|"") die "the pin has no valid sha256" ;; esac
[ "${#want_sha}" -eq 64 ] || die "the pin has no valid sha256"
[ -n "$minor" ] || die "the pin has no python_minor"
minor_re='^3\.[0-9]{1,2}$'  # it goes into rm -rf paths below, so it must be exactly this shape
[[ "$minor" =~ $minor_re ]] || die "the pin's python_minor is not like 3.12"

sha256_of() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi
}

# The output folder: new, or empty.
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
[ -z "$(ls -A "$out")" ] || die "$out is not empty; give --out a new folder"

work="$(mktemp -d "${TMPDIR:-/tmp}/midstory-runtime.XXXXXX")"
trap 'rm -rf "$work"' EXIT

# 1. The archive: given, or downloaded (the only network step).
if [ -z "$from" ]; then
  [ -n "$release" ] && [ -n "$archive_name" ] || die "the pin has no release or archive"
  # The one download address: the pinned release on python-build-standalone's public release page ("+" written as %2B).
  url="https://github.com/astral-sh/python-build-standalone/releases/download/$release/${archive_name//+/%2B}"
  echo "Downloading $archive_name"
  curl --fail --location --silent --show-error --output "$work/archive.tar.gz" "$url"
  from="$work/archive.tar.gz"
fi
[ -f "$from" ] || die "archive not found: $from"

# 2. The hash, before anything is extracted.
got_sha="$(sha256_of "$from")"
[ "$got_sha" = "$want_sha" ] || die "SHA-256 mismatch: the archive is $got_sha but the pin says $want_sha. Nothing was extracted."

# 3. The members, before anything is extracted: no absolute paths, no "..", no links that leave the folder.
"$py" -I - "$from" <<'PYEOF' || die "the archive has an unsafe member. Nothing was extracted."
import posixpath, sys, tarfile
def bad(p):
    return p.startswith("/") or ".." in p.split("/") or "\\" in p
links = []  # the names of the links seen so far; nothing may be placed under one (a chain of links can climb out)
with tarfile.open(sys.argv[1], "r:*") as t:
    for m in t:
        if bad(m.name):
            sys.exit("refusing member %r" % m.name)
        if m.isdev() or m.isfifo():
            sys.exit("refusing device member %r" % m.name)
        here = posixpath.normpath(m.name)
        if any(here.startswith(l + "/") for l in links):
            sys.exit("refusing member %r under a link" % m.name)
        if m.issym() or m.islnk():
            if bad(m.linkname):
                sys.exit("refusing link %r -> %r" % (m.name, m.linkname))
            target = m.linkname
            if m.issym():
                target = posixpath.normpath(posixpath.join(posixpath.dirname(m.name), target))
            if target.startswith("/") or target == ".." or target.startswith("../"):
                sys.exit("refusing link %r -> %r" % (m.name, m.linkname))
            links.append(here)
PYEOF

# 4. Extract into a new empty folder.
mkdir "$work/x"
tar -xzf "$from" -C "$work/x" --no-same-owner
[ -d "$work/x/python" ] || die "the archive has no python/ folder"
src="$work/x/python"
lib="lib/python$minor"
[ -d "$src/$lib" ] || die "the archive has no $lib"

# 5. The engines copy first, while the interpreter is untouched: trimmed of tests, Tk and IDLE only. It keeps ensurepip's
#    bundled wheels, because `python -m venv` needs them.
trim_common() {
  local r="$1"
  rm -rf "$r/$lib/test" "$r/$lib/idlelib" "$r/$lib/tkinter" "$r/$lib/turtledemo" "$r/$lib/turtle.py" \
         "$r/$lib"/lib-dynload/_tkinter*.so "$r/lib"/tcl* "$r/lib"/tk* "$r/lib"/itcl* "$r/lib"/thread* "$r/lib"/libtcl* "$r/lib"/libtk* \
         "$r/bin"/idle3* "$r/bin/idle"
}
mkdir "$work/engines"
cp -RP "$src/." "$work/engines/"
trim_common "$work/engines"

# 6. The kernel runtime: the same, plus no pip, setuptools or ensurepip wheels (the kernel never installs anything).
rt="$work/rt"
mkdir "$rt"
cp -RP "$src/." "$rt/"
trim_common "$rt"
rm -rf "$rt/$lib/ensurepip/_bundled" "$rt/$lib/site-packages"/pip "$rt/$lib/site-packages"/pip-*.dist-info \
       "$rt/$lib/site-packages"/setuptools "$rt/$lib/site-packages"/setuptools-*.dist-info \
       "$rt/$lib/site-packages"/pkg_resources "$rt/$lib/site-packages"/_distutils_hack \
       "$rt/$lib/site-packages"/distutils-precedence.pth "$rt/bin"/pip* "$rt/include" "$rt/share"
[ -e "$rt/bin/python3" ] || die "the runtime has no bin/python3"

# 7. The wheel, from this tree unless one is given.
if [ -z "$wheel" ]; then
  mkdir "$work/wheel"
  uv build --wheel --out-dir "$work/wheel" "$repo" >&2
  wheel="$(ls "$work/wheel"/*.whl | head -n 1)"
fi
[ -f "$wheel" ] || die "wheel not found: $wheel"

# 8. Install the wheel into site-packages without the network: no pip, no downloads. The runtime dependencies are checked
#    first; if any apply to this Python, stop and say which.
site="$rt/$lib/site-packages"
mkdir -p "$site"
"$py" -I - "$wheel" "$site" "$minor" <<'PYEOF' || die "could not install the wheel. Nothing was downloaded."
import re, sys, zipfile
wheel, site, minor = sys.argv[1], sys.argv[2], sys.argv[3]
maj, mnr = (int(x) for x in minor.split("."))
z = zipfile.ZipFile(wheel)
names = z.namelist()
for n in names:
    if n.startswith("/") or ".." in n.split("/"):
        sys.exit("refusing wheel member %r" % n)
    if ".data/" in n:
        sys.exit("the wheel has a .data folder (scripts or data outside the package); not supported: %r" % n)
meta = [n for n in names if n.endswith(".dist-info/METADATA")]
if len(meta) != 1:
    sys.exit("the wheel has no single METADATA file")
needed = []
for line in z.read(meta[0]).decode("utf-8").splitlines():
    if not line.startswith("Requires-Dist:"):
        continue
    spec = line.split(":", 1)[1].strip()
    _req, _, marker = spec.partition(";")
    marker = marker.strip()
    if "extra" in marker:
        continue
    if marker:
        m = re.fullmatch(r"python_version\s*(<|<=|>|>=|==|!=)\s*['\"](\d+)\.(\d+)['\"]", marker)
        if m:
            op, a, b = m.group(1), int(m.group(2)), int(m.group(3))
            have, wantv = (maj, mnr), (a, b)
            ok = {"<": have < wantv, "<=": have <= wantv, ">": have > wantv, ">=": have >= wantv,
                  "==": have == wantv, "!=": have != wantv}[op]
            if not ok:
                continue
    needed.append(spec)
if needed:
    sys.exit("the wheel has runtime dependencies, which this script does not download:\n  " + "\n  ".join(needed)
             + "\nVendor them into the build first.")
z.extractall(site)
PYEOF

# 9. Compile every .py; the bytecode stays valid after an update changes file times.
"$rt/bin/python3" -I -B -m compileall -q -j 1 --invalidation-mode unchecked-hash "$rt/$lib" >/dev/null \
  || die "compileall failed"

# 10. Lay it out: the engines copy sits inside the runtime folder as engines-python/. Then move it all into the empty output.
mv "$work/engines" "$rt/engines-python"
for f in "$rt"/* "$rt"/.[!.]*; do [ -e "$f" ] && mv "$f" "$out/"; done
echo "Built $out"

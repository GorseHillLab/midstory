#!/usr/bin/env bash
# Build the Mac app, unsigned for distribution: Midstory.app under apps/apple/build/ with the bundled runtime inside it.
#
# Usage: build-mac.sh [--runtime DIR] [--out DIR] [--derived DIR] [--no-check] [--no-runtime]
#   --runtime DIR  the runtime that build-runtime.sh made. Default: apps/apple/build/runtime. It is not built here (that step
#                  can download the pinned Python); build it first with build-runtime.sh.
#   --out DIR      where Midstory.app goes. Default: apps/apple/build
#   --derived DIR  xcodebuild's -derivedDataPath. Default: apps/apple/build/DerivedData, which is reused between builds. release-mac.sh
#                  passes a new temporary folder, so that nothing left in a reused folder can end up in a release.
#   --no-check     skip check-bundle.sh on the runtime inside the finished app.
#   --no-runtime   build the app without a runtime (for checking that the Swift builds; the app then says it has no runtime).
#                  Implies --no-check.
# What it does: `xcodebuild -project Midstory.xcodeproj -scheme Midstory -onlyUsePackageVersionsFromResolvedFile
# CODE_SIGNING_ALLOWED=NO build` (packages only at the versions in the committed Package.resolved) into build/DerivedData,
# copies the app to OUT/Midstory.app, copies the runtime to Contents/Resources/runtime (links kept as links), replaces the
# runtime copy's `midstory` package with one built from THIS checkout (install-package.sh: `uv build --wheel`; the shared
# runtime folder is never touched) and writes the commit and the package's hash to Contents/Resources/midstory-build.json, adds the
# `midstory` launcher at Contents/Resources/midstory, signs the whole bundle ad hoc with the hardened runtime on (no identity, no Apple account:
# it only gives Apple silicon a valid signature to run), then runs check-bundle.sh on the runtime inside the app.
# Nothing is installed, no launchd job is touched and nothing is written outside the build folders.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
apple="$(cd "$here/.." && pwd -P)"

# shellcheck source=signing-lib.sh
. "$here/signing-lib.sh"

die() { echo "build-mac: $*" >&2; exit 1; }

runtime="$apple/build/runtime"; out="$apple/build"; derived="$apple/build/DerivedData"; check=1; withruntime=1
while [ $# -gt 0 ]; do
  case "$1" in
    --runtime) [ $# -ge 2 ] || die "--runtime needs a folder"; runtime="$2"; shift 2 ;;
    --out)     [ $# -ge 2 ] || die "--out needs a folder"; out="$2"; shift 2 ;;
    --derived) [ $# -ge 2 ] || die "--derived needs a folder"; derived="$2"; shift 2 ;;
    --no-check) check=0; shift ;;
    --no-runtime) withruntime=0; check=0; shift ;;
    -h|--help) sed -n "2,22p" "${BASH_SOURCE[0]}"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

if [ "$withruntime" -eq 1 ]; then
  [ -d "$runtime" ] || die "no runtime at $runtime. Build it first: apps/apple/scripts/build-runtime.sh (add --from ARCHIVE to work offline), or add --no-runtime."
  runtime="$(cd "$runtime" && pwd -P)"
  [ -x "$runtime/bin/python3" ] || die "$runtime/bin/python3 is missing: that is not a built runtime"
fi
command -v xcodebuild >/dev/null 2>&1 || die "xcodebuild is not installed (this needs Xcode)"

mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
mkdir -p "$derived"
derived="$(cd "$derived" && pwd -P)"

echo "Building the app"
xcodebuild -project "$apple/Midstory.xcodeproj" -scheme Midstory -configuration Release \
  -destination "platform=macOS,arch=arm64" -derivedDataPath "$derived" -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO -quiet build \
  || die "xcodebuild failed"
product="$derived/Build/Products/Release/Midstory.app"
[ -d "$product" ] || die "the build made no Midstory.app at $product"

app="$out/Midstory.app"
if [ -e "$app" ]; then
  # Only an old copy of this app is replaced.
  [ -f "$app/Contents/Info.plist" ] && [ -x "$app/Contents/MacOS/Midstory" ] || die "$app exists and is not a Midstory app; not replacing it"
  rm -rf "$app"
fi
cp -RP "$product" "$app"

mkdir -p "$app/Contents/Resources"
if [ "$withruntime" -eq 1 ]; then
  echo "Copying the runtime"
  cp -RP "$runtime" "$app/Contents/Resources/runtime"
  echo "Installing this tree's midstory package into the app's runtime copy"
  "$here/install-package.sh" --runtime "$app/Contents/Resources/runtime" --stamp "$app/Contents/Resources/midstory-build.json" \
    || die "could not install this tree's package into the app"
else
  echo "No runtime (--no-runtime): the app will say it has none"
fi
cp "$here/midstory-launcher.sh" "$app/Contents/Resources/midstory"
chmod 755 "$app/Contents/Resources/midstory"

sl_strip_sparkle_xpc "$app"   # an app with no sandbox never uses Sparkle's XPC services
echo "Signing ad hoc"
# Code that came signed by someone else (Sparkle's framework) must carry this app's own (ad hoc) signature, or the hardened
# runtime's library validation refuses to load it: nested bundles first, deepest first, then the app.
while IFS= read -r b; do
  [ -n "$b" ] || continue
  codesign --force --options runtime --sign - "$b" >/dev/null 2>&1 || die "ad-hoc signing of $b failed"
done < <(sl_nested_bundles "$app")
codesign --force --options runtime --entitlements "$here/adhoc-app.entitlements" --sign - "$app" >/dev/null 2>&1 || die "ad-hoc signing failed"

if [ "$withruntime" -eq 1 ]; then
  # Not skipped by --no-check: an app that runs another tree's Python is the thing this build must never ship.
  "$here/install-package.sh" --verify --runtime "$app/Contents/Resources/runtime" --stamp "$app/Contents/Resources/midstory-build.json" \
    || die "the app's package does not match this tree"
fi

if [ "$check" -eq 1 ]; then
  echo "Checking the runtime inside the app"
  "$here/check-bundle.sh" "$app/Contents/Resources/runtime"
fi

echo "Built $app ($(du -sh "$app" | cut -f1))"

"""The Mac app's signing scripts (apps/apple/scripts: check-signing.sh, release-mac.sh, signing-setup.sh) and the settings
around them. Headless. The tools that need certificates or Apple (codesign signing, security, xcrun, ditto, spctl) are PATH
shims in a temporary folder that return invented output for an invented team (ABCDE12345, Pat Example). The one real tool is
`codesign` on an ad hoc test build in a temporary folder. Nothing touches the real keychain, the real home or the network."""

import base64
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APPLE = ROOT / "apps" / "apple"
SCRIPTS = APPLE / "scripts"
TEAM = "ABCDE12345"
IDENTITY_NAME = f"Developer ID Application: Pat Example ({TEAM})"
SHA = "A" * 40
MACHO = b"\xcf\xfa\xed\xfe\x07\x00\x00\x01\x03\x00\x00\x00\x02\x00\x00\x00" + b"\0" * 64
DLV = "com.apple.security.cs.disable-library-validation"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or any(shutil.which(t) is None for t in ("bash", "file", "find", "xargs", "awk")),
    reason="needs bash, file, find, xargs and awk",
)

GOOD_DV = """Executable=/x/@NAME@
Identifier=org.midstory.Midstory
Format=Mach-O thin (arm64)
CodeDirectory v=20500 size=900 flags=@FLAGS@ hashes=20+7 location=embedded
Signature size=9000
Authority=Developer ID Application: Pat Example (@TEAM@)
Authority=Developer ID Certification Authority
Authority=Apple Root CA
@TIMESTAMP@TeamIdentifier=@TEAM@
Info.plist entries=22
"""


def dv(team=TEAM, runtime=True, timestamp=True, adhoc=False, authority="Developer ID Application: Pat Example"):
    flags = "0x10000(runtime)" if runtime else "0x0(none)"
    if adhoc:
        flags = "0x10002(adhoc,runtime)" if runtime else "0x2(adhoc)"
    text = GOOD_DV.replace("@FLAGS@", flags).replace("@NAME@", "file")
    text = text.replace("@TIMESTAMP@", "Timestamp=Dec 2, 2026 at 10:00:00\n" if timestamp else "")
    if adhoc or team is None:
        text = text.replace(f"Authority=Developer ID Application: Pat Example (@TEAM@)\n", "")
        text = text.replace("Authority=Developer ID Certification Authority\nAuthority=Apple Root CA\n", "")
        text = text.replace("TeamIdentifier=@TEAM@", "TeamIdentifier=not set")
        text = text.replace("Signature size=9000", "Signature=adhoc")
    text = text.replace("Authority=Developer ID Application: Pat Example (@TEAM@)", f"Authority={authority} (@TEAM@)")
    return text.replace("@TEAM@", team or "")


def ents(*keys):
    body = "".join(f"\t<key>{k}</key>\n\t<true/>\n" for k in keys)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n' + body + "</dict>\n</plist>\n"
    )


SHIMS = {
    "codesign": r"""#!/bin/bash
echo "codesign $*" >> "$SHIM_LOG"
last="${@: -1}"
key="$(printf '%s' "$last" | tr '/' '_')"
mode=d; want_ents=0; ents_file=""; prev=""
for a in "$@"; do
  [ "$a" = "--verify" ] && mode=verify
  [ "$a" = "--sign" ] && mode=sign
  [ "$a" = ":-" ] && want_ents=1
  [ "$prev" = "--entitlements" ] && [ "$a" != ":-" ] && ents_file="$a"
  prev="$a"
done
if [ "$mode" = verify ]; then
  if [ -f "$SHIM_STATE/$key.verifyfail" ]; then echo "$last: a sealed resource is missing or invalid" >&2; exit 1; fi
  [ -f "$SHIM_STATE/$key.dv" ] && exit 0
  echo "$last: code object is not signed at all" >&2; exit 1
fi
if [ "$mode" = sign ]; then
  sed "s/@TEAM@/$SHIM_TEAM/g" "$SHIM_GOOD_DV" > "$SHIM_STATE/$key.dv"
  if [ -n "$ents_file" ]; then cp "$ents_file" "$SHIM_STATE/$key.ents"; else rm -f "$SHIM_STATE/$key.ents"; fi
  exit 0
fi
if [ "$want_ents" = 1 ]; then cat "$SHIM_STATE/$key.ents" 2>/dev/null; exit 0; fi
if [ -f "$SHIM_STATE/$key.dv" ]; then cat "$SHIM_STATE/$key.dv" >&2; exit 0; fi
echo "$last: code object is not signed at all" >&2
exit 1
""",
    "security": r"""#!/bin/bash
echo "security $*" >> "$SHIM_LOG"
case "$1" in
  find-identity) cat "$SHIM_STATE/identities" 2>/dev/null; exit 0 ;;
  find-certificate) cat "$SHIM_STATE/certs" 2>/dev/null; exit 0 ;;  # `-a -Z -p`: "SHA-1 hash: X", then the PEM
esac
exit 99
""",
    "xcrun": r"""#!/bin/bash
echo "xcrun $*" >> "$SHIM_LOG"
if [ "$1 $2" = "notarytool history" ]; then
  grep -qxF "$4" "$SHIM_STATE/profiles" 2>/dev/null && { echo "No submission history."; exit 0; }
  echo "Error: No Keychain password item found for profile: $4" >&2; exit 1
fi
if [ "$1 $2" = "notarytool submit" ]; then
  echo "Conducting pre-submission checks for Midstory-notarize.zip"
  echo "  id: 00000000-0000-0000-0000-000000000000"
  echo "  status: ${SHIM_NOTARY:-Accepted}"
fi
exit 0
""",
    "ditto": r"""#!/bin/bash
echo "ditto $*" >> "$SHIM_LOG"
echo "zip of $(basename "${@: -2:1}")" > "${@: -1}"
""",
    "spctl": r"""#!/bin/bash
echo "spctl $*" >> "$SHIM_LOG"
exit 0
""",
    "plutil": r"""#!/bin/bash
echo "plutil $*" >> "$SHIM_LOG"
# plutil -extract KEY raw -o - FILE
exec python3 -I -c 'import plistlib, sys
d = plistlib.load(open(sys.argv[2], "rb"))
v = d.get(sys.argv[1])
if v is None: sys.exit(1)
print(v)' "$2" "$6"
""",
    # stands in for build-runtime.sh and for build-mac.sh in a release test (MIDSTORY_TESTING=1 lets the script use them)
    "fake-runtime.sh": r"""#!/bin/bash
echo "runtime-build $*" >> "$SHIM_LOG"
out=""; while [ $# -gt 0 ]; do [ "$1" = --out ] && out="$2"; shift; done
mkdir -p "$out/bin" && echo runtime > "$out/bin/python3" && chmod 755 "$out/bin/python3"
""",
}


class Env:
    def __init__(self, tmp: Path):
        self.tmp = tmp.resolve()
        self.bin = self.tmp / "shims"
        self.state = self.tmp / "state"
        self.bin.mkdir()
        self.state.mkdir()
        for name, body in SHIMS.items():
            p = self.bin / name
            p.write_text(body)
            p.chmod(0o755)
        self.log = self.tmp / "log.txt"
        self.log.write_text("")
        (self.tmp / "good.dv").write_text(GOOD_DV.replace("@NAME@", "file").replace("@TIMESTAMP@", "Timestamp=Dec 2, 2026 at 10:00:00\n").replace("@FLAGS@", "0x10000(runtime)"))
        self.local = self.tmp / "Signing.local.xcconfig"
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "SHIM_LOG": str(self.log),
            "SHIM_STATE": str(self.state),
            "SHIM_GOOD_DV": str(self.tmp / "good.dv"),
            "SHIM_TEAM": TEAM,
            "MIDSTORY_TESTING": "1",
            "MIDSTORY_RELEASE_RUNTIME": str(self.bin / "fake-runtime.sh"),
            "MIDSTORY_SIGNING_LOCAL": str(self.local),
            "HOME": str(self.tmp / "home"),
        }
        self.env.pop("SHIM_NOTARY", None)

    # the keychain
    def identities(self, *lines):
        (self.state / "identities").write_text("".join(lines) + "     0 valid identities found\n")

    def developer_id(self, team=TEAM):
        return f'  1) {SHA} "Developer ID Application: Pat Example ({team})"\n'

    def development(self, team=TEAM, sha="B" * 40, certificate=True):
        """An Apple Development identity line. Its certificate (an invented one, subject OU = the team) is added to the shim's
        `find-certificate` answer unless `certificate` is False."""
        if certificate:
            with open(self.state / "certs", "a") as f:
                f.write(f"SHA-1 hash: {sha}\n{self.pem(team)}")
        return f'  2) {sha} "Apple Development: Pat Example (ZZZZZ99999)"\n'

    def pem(self, team):
        """A throwaway self-signed certificate for an invented person, with the team as its OU; the key is never kept."""
        key = self.tmp / "throwaway.key"
        subject = f"/CN=Apple Development: Pat Example (ZZZZZ99999)/OU={team}/O=Pat Example/C=US"
        out = subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
             "-keyout", str(key), "-subj", subject],
            capture_output=True, text=True, check=True,
        ).stdout
        key.unlink()
        return out

    def profile(self, name="midstory-notary"):
        with open(self.state / "profiles", "a") as f:
            f.write(f"{name}\n")

    def team_file(self, team=TEAM):
        self.local.write_text(f"// invented\nDEVELOPMENT_TEAM = {team}\n")

    # a fake signed state for one file
    def signed(self, path: Path, dvtext=None, entitlements=None):
        key = str(path.resolve()).replace("/", "_")
        (self.state / f"{key}.dv").write_text(dvtext if dvtext is not None else dv())
        if entitlements is not None:
            (self.state / f"{key}.ents").write_text(entitlements)
        else:
            (self.state / f"{key}.ents").unlink(missing_ok=True)

    def calls(self):
        return self.log.read_text().splitlines()

    def run(self, script, *args, stdin="", extra_env=None):
        return subprocess.run(
            ["bash", str(SCRIPTS / script), *map(str, args)],
            env={**self.env, **(extra_env or {})},
            input=stdin,
            capture_output=True,
            text=True,
            cwd=self.tmp,
            timeout=120,
        )


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


PUBKEY = base64.b64encode(bytes(range(32))).decode()  # an invented public key: 32 bytes
FEED = "https://updates.example.com/appcast.xml"
NESTED = {  # a release bundle's nested code: Sparkle's framework with an Updater.app and XPC services, and an app XPC service
    "Contents/Frameworks/Sparkle.framework/Versions/B/Sparkle": MACHO,
    "Contents/Frameworks/Sparkle.framework/Versions/B/Updater.app/Contents/MacOS/Updater": MACHO,
    "Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Installer.xpc/Contents/MacOS/Installer": MACHO,
    "Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Downloader.xpc/Contents/MacOS/Downloader": MACHO,
    "Contents/XPCServices/Helper.xpc/Contents/MacOS/Helper": MACHO,
    "Contents/Frameworks/Tools.framework/Versions/A/Tools": MACHO,
}


def nested_bundles(app: Path):
    return sorted(
        (p for p in app.rglob("*") if p.is_dir() and not p.is_symlink() and p.suffix in (".framework", ".xpc", ".app") and p != app),
        key=lambda p: -len(p.parts),
    )


def make_app(root: Path, pubkey: str | None = PUBKEY, nested: bool = False, feed: str | None = FEED) -> Path:
    """An invented app: Mach-O files (by content), a link, a text file named like a library, and the engines interpreter.
    With nested=True also the nested bundles of a release (see NESTED). A feed or key of None leaves that key out of Info.plist."""
    app = root / "Midstory.app"
    shutil.rmtree(app, ignore_errors=True)
    for rel, data in {
        "Contents/Info.plist": plistlib.dumps(
            {
                "CFBundleShortVersionString": "0.1.0",
                "CFBundleVersion": "5",
                **({} if feed is None else {"SUFeedURL": feed}),
                **({} if pubkey is None else {"SUPublicEDKey": pubkey}),
            }
        ),
        **(NESTED if nested else {}),
        "Contents/MacOS/Midstory": MACHO,
        "Contents/Resources/runtime/bin/python3.12": MACHO,
        "Contents/Resources/runtime/lib/libpython3.12.dylib": MACHO,
        "Contents/Resources/runtime/lib/python3.12/lib-dynload/_ssl.cpython-312-darwin.so": MACHO,
        "Contents/Resources/runtime/engines-python/bin/python3.12": MACHO,
        "Contents/Resources/runtime/lib/python3.12/notes.dylib": b"just text, not a library\n",
        "Contents/Resources/runtime/lib/python3.12/odd name.bin": MACHO,  # a Mach-O file whose name says nothing
        "Contents/Resources/midstory-build.json": b'{\n  "commit": "abc1234",\n  "package_sha256": "' + b"d" * 64 + b'"\n}\n',
    }.items():
        p = app / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    os.symlink("python3.12", app / "Contents/Resources/runtime/bin/python3")
    if nested:
        os.symlink("Versions/B/Sparkle", app / "Contents/Frameworks/Sparkle.framework/Sparkle")
        os.symlink("Versions/B/XPCServices", app / "Contents/Frameworks/Sparkle.framework/XPCServices")
    return app


def macho_files(app: Path):
    return sorted(p for p in app.rglob("*") if p.is_file() and not p.is_symlink() and p.read_bytes()[:4] == MACHO[:4])


def sign_all_good(env: Env, app: Path):
    env.signed(app)
    for b in nested_bundles(app):
        env.signed(b)
    for f in macho_files(app):
        if "engines-python/bin" in str(f):
            env.signed(f, entitlements=ents(DLV))
        else:
            env.signed(f)


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_symlink():
            h.update(os.readlink(p).encode())
        elif p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


# ---- the settings -----------------------------------------------------------------------------------------------------------


def test_project_uses_the_xcconfig_and_holds_no_team():
    pbx = (APPLE / "Midstory.xcodeproj" / "project.pbxproj").read_text()
    assert "DEVELOPMENT_TEAM" not in pbx
    assert pbx.count("baseConfigurationReference") == 2  # the project's Debug and Release
    assert "Signing.xcconfig" in pbx
    # both base configurations are the project's own, so every target inherits them
    for name in ("A1000000000000000000000C", "A1000000000000000000000D"):
        assert re.search(name + r" /\* \w+ \*/ = \{\n\t\t\tisa = XCBuildConfiguration;\n\t\t\tbaseConfigurationReference", pbx)


def test_xcconfig_files_and_gitignore():
    shared = (APPLE / "Signing.xcconfig").read_text()
    assert "DEVELOPMENT_TEAM" not in re.sub(r"//.*", "", shared)
    assert shared.rstrip().endswith('#include? "Signing.local.xcconfig"')
    example = (APPLE / "Signing.local.xcconfig.example").read_text()
    assert f"DEVELOPMENT_TEAM = {TEAM}" in example
    assert example.splitlines()[0].startswith("//")
    assert not [ln for ln in example.splitlines() if re.match(r"\s*(SPARKLE_\w+|DEVELOPMENT_TEAM)\s*=", ln) and not ln.startswith("DEVELOPMENT_TEAM")]  # Sparkle's lines are examples in comments
    assert "apps/apple/Signing.local.xcconfig" in (ROOT / ".gitignore").read_text().splitlines()
    assert not (APPLE / "Signing.local.xcconfig").is_file() or True  # the maintainer's own file may exist; it is ignored


def test_entitlements_only_disable_library_validation_for_the_engines_interpreter():
    data = plistlib.loads((APPLE / "Entitlements" / "engines-python.entitlements").read_bytes())
    assert data == {DLV: True}
    lines = [ln.split() for ln in (APPLE / "Entitlements" / "entitlements.map").read_text().splitlines() if ln and not ln.startswith("#")]
    minor = re.search(r"^python_minor=(\S+)$", (SCRIPTS / "runtime.pin").read_text(), re.M).group(1)
    # the interpreter is named exactly, never a pattern that another program in that folder could match
    assert lines == [[f"Contents/Resources/runtime/engines-python/bin/python{minor}", "engines-python.entitlements"]]
    # the app and the kernel's interpreter have no entitlements file
    assert sorted(p.name for p in (APPLE / "Entitlements").iterdir()) == ["engines-python.entitlements", "entitlements.map"]


# ---- check-signing.sh ------------------------------------------------------------------------------------------------------


def test_check_signing_passes_a_good_bundle(env):
    app = make_app(env.tmp)
    sign_all_good(env, app)
    r = env.run("check-signing.sh", app, "--team", TEAM)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK" in r.stdout and "PROBLEM" not in r.stdout
    # found by content: the file with an odd name was looked at, the text file called .dylib was not
    looked = "\n".join(env.calls())
    assert "odd name.bin" in looked and "notes.dylib" not in looked
    # only reads: no signing call
    assert not any("--sign" in c or "--force" in c for c in env.calls())


def test_check_signing_without_team_accepts_any_single_team(env):
    app = make_app(env.tmp)
    sign_all_good(env, app)
    assert env.run("check-signing.sh", app).returncode == 0


def run_bad(env, mutate):
    app = make_app(env.tmp)
    sign_all_good(env, app)
    mutate(app)
    r = env.run("check-signing.sh", app, "--team", TEAM)
    assert r.returncode == 1, r.stdout
    problems = [ln for ln in r.stdout.splitlines() if ln.startswith("PROBLEM")]
    assert re.search(rf"FAIL: {len(problems)} problem", r.stdout)
    return problems


def test_check_signing_unsigned_file(env):
    def m(app):
        key = str((app / "Contents/Resources/runtime/lib/libpython3.12.dylib").resolve()).replace("/", "_")
        (env.state / f"{key}.dv").unlink()

    problems = run_bad(env, m)
    assert problems == ["PROBLEM: Contents/Resources/runtime/lib/libpython3.12.dylib: not signed"]


def test_check_signing_wrong_team_and_mixed_teams(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/MacOS/Midstory", dv(team="ZZZZZ99999")))
    assert any("signed with team ZZZZZ99999, not ABCDE12345" in p for p in problems)


def test_check_signing_ad_hoc_has_no_team_and_no_timestamp(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/Resources/runtime/bin/python3.12", dv(adhoc=True, timestamp=False)))
    assert len(problems) == 2
    assert any("no team" in p for p in problems) and any("no secure timestamp" in p for p in problems)


def test_check_signing_no_hardened_runtime(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/MacOS/Midstory", dv(runtime=False)))
    assert problems == ["PROBLEM: Contents/MacOS/Midstory: no hardened runtime flag"]


def test_check_signing_no_timestamp(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/MacOS/Midstory", dv(timestamp=False)))
    assert problems == ["PROBLEM: Contents/MacOS/Midstory: no secure timestamp"]


def test_check_signing_get_task_allow(env):
    problems = run_bad(
        env, lambda app: env.signed(app / "Contents/Resources/runtime/bin/python3.12", entitlements=ents("com.apple.security.get-task-allow"))
    )
    assert problems == ["PROBLEM: Contents/Resources/runtime/bin/python3.12: has get-task-allow"]


def test_check_signing_dlv_only_on_the_engines_interpreter(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/Resources/runtime/bin/python3.12", entitlements=ents(DLV)))
    assert len(problems) == 1 and "which only the engines interpreter may carry" in problems[0]


def test_check_signing_engines_interpreter_must_carry_dlv(env):
    problems = run_bad(env, lambda app: env.signed(app / "Contents/Resources/runtime/engines-python/bin/python3.12"))
    assert problems == ["PROBLEM: Contents/Resources/runtime/engines-python/bin/python3.12: lacks disable-library-validation, which it needs"]


def test_check_signing_no_other_entitlements(env):
    problems = run_bad(
        env,
        lambda app: env.signed(
            app / "Contents/Resources/runtime/engines-python/bin/python3.12",
            entitlements=ents(DLV, "com.apple.security.cs.allow-jit"),
        ),
    )
    assert problems == [
        "PROBLEM: Contents/Resources/runtime/engines-python/bin/python3.12: has the entitlement com.apple.security.cs.allow-jit, which nothing may carry"
    ]


def test_check_signing_bad_command_lines(env):
    assert env.run("check-signing.sh").returncode == 2
    assert env.run("check-signing.sh", env.tmp / "nope").returncode == 2
    assert env.run("check-signing.sh", env.tmp, "--team", "abc").returncode == 2


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("codesign") is None, reason="needs macOS codesign")
def test_check_signing_on_a_real_ad_hoc_build(tmp_path):
    """The one real run: a small ad hoc signed app in a temporary folder (no identity, no keychain, no Apple). The real
    codesign is only asked to describe it here."""
    app = tmp_path / "Midstory.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": "Midstory", "CFBundleIdentifier": "org.example.test", "CFBundlePackageType": "APPL"})
    )
    shutil.copy("/usr/bin/true", app / "Contents" / "MacOS" / "Midstory")
    signed = subprocess.run(["codesign", "--force", "--options", "runtime", "--sign", "-", str(app)], capture_output=True, text=True)
    if signed.returncode != 0:
        pytest.skip("could not sign an ad hoc test app here: " + signed.stderr)
    r = subprocess.run(["bash", str(SCRIPTS / "check-signing.sh"), str(app)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1
    assert "PROBLEM: Midstory.app: no team (ad hoc or unsigned)" in r.stdout
    assert "PROBLEM: Midstory.app: no secure timestamp" in r.stdout
    assert "no hardened runtime flag" not in r.stdout  # the build is hardened
    assert re.search(r"FAIL: \d+ problem", r.stdout)


# ---- release-mac.sh --------------------------------------------------------------------------------------------------------


def ready(env: Env):
    env.team_file()
    env.identities(env.developer_id(), env.development())
    env.profile()


def fake_build(env: Env, pubkey: str | None = PUBKEY, nested: bool = False, feed: str | None = FEED) -> Path:
    """A stand-in for build-mac.sh: makes the invented app at --out."""
    script = env.tmp / "fake-build.sh"
    script.write_text(
        "#!/bin/bash\n"
        'echo "build $*" >> "$SHIM_LOG"\n'
        'out=""; rt=""; dd=""; while [ $# -gt 0 ]; do case "$1" in --out) out="$2";; --runtime) rt="$2";; --derived) dd="$2";; esac; shift; done\n'
        '[ -x "$rt/bin/python3" ] || exit 9\n'   # the runtime must be the one the release just built
        'mkdir -p "$dd/SourcePackages"\n'
        f'mkdir -p "$out" && cp -RP "{make_app(env.tmp / "built", pubkey, nested, feed)}" "$out/Midstory.app"\n'
    )
    script.chmod(0o755)
    return script


def test_release_dry_run_prints_everything_and_changes_nothing(env):
    ready(env)
    out = env.tmp / "out"
    out.mkdir()
    app = make_app(out)
    before = tree_hash(out)
    r = env.run("release-mac.sh", "--dry-run", "--out", out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert tree_hash(out) == before
    assert sorted(p.name for p in out.iterdir()) == ["Midstory.app"] and app.is_dir()
    for needle in (
        "build-mac.sh",
        "codesign --force --options runtime --timestamp --sign " + SHA,
        "--entitlements",
        "engines-python.entitlements",
        "check-signing.sh",
        "xcrun notarytool submit",
        "--keychain-profile midstory-notary --wait",
        "xcrun stapler staple",
        "spctl --assess",
        "ditto -c -k --keepParent",
    ):
        assert needle in r.stdout, needle
    # the keychain was only read: nothing but find-identity and a look for the profile; nothing else ran at all
    calls = env.calls()
    assert calls and all(c.startswith(("security find-identity -v -p codesigning", "xcrun notarytool history --keychain-profile ")) for c in calls)
    assert not any(w in " ".join(calls) for w in ("import", "create-keychain", "list-keychains", "default-keychain", "add-"))


def test_release_dry_run_does_not_create_the_output_folder(env):
    ready(env)
    out = env.tmp / "never-made"
    assert env.run("release-mac.sh", "--dry-run", "--out", out).returncode == 0
    assert not out.exists()


def test_release_stops_before_anything_changes_when_something_is_missing(env):
    out = env.tmp / "out"
    # no team
    r = env.run("release-mac.sh", "--out", out)
    assert r.returncode == 1 and "no team ID" in r.stderr and "signing-setup.sh" in r.stderr
    # team, but no identity
    env.team_file()
    env.identities(env.development())
    r = env.run("release-mac.sh", "--out", out)
    assert r.returncode == 1 and f"no \"Developer ID Application\" identity for team {TEAM}" in r.stderr
    # an identity for another team does not count
    env.identities(env.developer_id("ZZZZZ99999"))
    assert env.run("release-mac.sh", "--out", out).returncode == 1
    # identity, but no profile
    env.identities(env.developer_id())
    r = env.run("release-mac.sh", "--out", out)
    assert r.returncode == 1 and "xcrun notarytool store-credentials midstory-notary" in r.stderr
    assert "screen may be locked" in r.stderr  # a locked screen hides a sign-in that exists; say so before "make it"
    # a bad team
    assert env.run("release-mac.sh", "--team", "abc", "--out", out).returncode == 1
    assert not out.exists()
    assert not any(c.startswith(("codesign", "xcrun", "ditto", "spctl", "build")) and not c.startswith("xcrun notarytool history") for c in env.calls())


def test_release_team_option_beats_the_file_and_profile_option_is_used(env):
    env.identities(env.developer_id("QWERTY1234"))
    env.profile("other-profile")
    env.team_file("ABCDE12345")
    r = env.run("release-mac.sh", "--dry-run", "--team", "QWERTY1234", "--notary-profile", "other-profile", "--out", env.tmp / "o")
    assert r.returncode == 0, r.stderr
    assert "--keychain-profile other-profile" in r.stdout


def test_release_signs_inside_out_checks_notarizes_and_zips(env):
    ready(env)
    out = env.tmp / "out"
    r = env.run("release-mac.sh", "--out", out, extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env))})
    assert r.returncode == 0, r.stdout + r.stderr
    calls = env.calls()
    sign = [c for c in calls if c.startswith("codesign") and "--sign" in c]
    app = (out / "Midstory.app").resolve()
    # every Mach-O file, then the app last
    assert len(sign) == len(macho_files(app)) + 1
    assert sign[-1].endswith(f"--sign {SHA} {app}")
    nested = [c.split(f"--sign {SHA} ", 1)[1] for c in sign[:-1]]
    assert sorted(nested) == sorted(str(p) for p in macho_files(app))
    depth = [n.count("/") for n in nested]
    assert depth == sorted(depth, reverse=True)  # deepest first
    for c in sign:
        assert "--force --options runtime --timestamp" in c and f"--sign {SHA}" in c
    with_ents = [c for c in sign if "--entitlements" in c]
    assert len(with_ents) == 1 and "engines-python/bin/python3.12" in with_ents[0] and "engines-python.entitlements" in with_ents[0]
    # the order of the rest
    def first(prefix):
        return next(i for i, c in enumerate(calls) if c.startswith(prefix))

    last_sign = max(i for i, c in enumerate(calls) if c.startswith("codesign") and "--sign" in c)
    check = first("codesign -dvvv")
    assert last_sign < check < first("ditto -c -k --keepParent") < first("xcrun notarytool submit") < first("xcrun stapler staple")
    assert first("xcrun stapler staple") < first("spctl --assess")
    assert calls[-1].startswith("ditto -c -k --keepParent")  # the final zip is made after stapling
    # outputs
    zip_ = out / "Midstory-0.1.0.zip"
    record = out / "Midstory-0.1.0.build.txt"
    assert zip_.is_file() and record.is_file()
    text = record.read_text()
    assert f"team: {TEAM}" in text and "commit: abc1234" in text and "package_sha256: " + "d" * 64 in text
    assert hashlib.sha256(zip_.read_bytes()).hexdigest() in text
    assert "Pat Example" not in text and IDENTITY_NAME not in text
    # nothing but reads against the keychain
    assert all(c.startswith("security find-identity") for c in calls if c.startswith("security"))
    assert "-allowProvisioningUpdates" not in " ".join(calls)


def test_release_stops_when_apple_does_not_accept(env):
    ready(env)
    r = env.run(
        "release-mac.sh", "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env)), "SHIM_NOTARY": "Invalid"}
    )
    assert r.returncode == 1 and "did not accept" in r.stderr
    assert not any(c.startswith("xcrun stapler") for c in env.calls())


def test_release_stops_when_the_signing_check_fails(env):
    ready(env)
    r = env.run("release-mac.sh", "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env)), "SHIM_TEAM": "ZZZZZ99999"})
    assert r.returncode == 1 and "PROBLEM" in r.stdout
    assert not any(c.startswith("xcrun") and not c.startswith("xcrun notarytool history") for c in env.calls())


# ---- signing-setup.sh ------------------------------------------------------------------------------------------------------


def test_setup_check_reports_everything_missing_in_order(env):
    r = env.run("signing-setup.sh", "--check")
    assert r.returncode == 1
    out = r.stdout
    pos = [out.index(s) for s in ("1. Your team ID", "2. A \"Developer ID Application\"", "3. An \"Apple Development\"", "4. A notarytool profile")]
    assert pos == sorted(pos)
    assert out.count("MISSING") == 4
    assert "xcrun notarytool store-credentials midstory-notary" in out
    assert out.index("screen may be locked") < out.index("xcrun notarytool store-credentials")
    assert "4 thing(s) missing" in out
    assert not env.local.exists()  # --check writes nothing
    assert not any(c.startswith("xcrun") and not c.startswith("xcrun notarytool history") for c in env.calls())  # only the read-only profile check; it prints the store-credentials command


def test_setup_check_all_present(env):
    ready(env)
    r = env.run("signing-setup.sh", "--check")
    assert r.returncode == 0, r.stdout
    assert "MISSING" not in r.stdout and r.stdout.count("OK") == 4
    assert f"team {TEAM}" in r.stdout and "Everything is ready" in r.stdout


def item3(r):
    return r.stdout.split("3. An")[1].split("4. A notarytool")[0]


def test_setup_apple_development_certificate_for_the_team_is_ok(env):
    env.team_file()
    env.identities(env.development(team="QWERTY1234", sha="C" * 40), env.development())  # another team's first, then this team's
    r = env.run("signing-setup.sh", "--check")
    assert "OK       Apple Development: Pat Example (ZZZZZ99999)" in item3(r) and "MISSING" not in item3(r)
    assert all(c.startswith(("security find-identity", "security find-certificate", "xcrun notarytool history")) for c in env.calls())


def test_setup_apple_development_certificate_of_another_team_says_which_team_and_fails(env):
    env.team_file()
    env.identities(env.development(team="QWERTY1234"))
    r = env.run("signing-setup.sh", "--check")
    assert r.returncode == 1 and "MISSING" in item3(r) and "OK" not in item3(r)
    assert "for team QWERTY1234, not for ABCDE12345" in item3(r) and "Manage Certificates" in item3(r) and "team ABCDE12345" in item3(r)


def test_setup_no_apple_development_certificate_still_fails(env):
    env.team_file()
    env.identities(env.developer_id())
    r = env.run("signing-setup.sh", "--check")
    assert "MISSING  no such certificate in your keychain" in item3(r) and "Manage Certificates" in item3(r)


def test_setup_an_apple_development_certificate_that_cannot_be_read_is_not_ok(env):
    env.team_file()
    env.identities(env.development(certificate=False))
    r = env.run("signing-setup.sh", "--check")
    assert "MISSING" in item3(r) and "OK" not in item3(r) and "unknown" in item3(r)


def test_setup_without_a_team_cannot_check_the_apple_development_team(env):
    env.identities(env.development(certificate=False))
    r = env.run("signing-setup.sh", "--check")
    assert "MISSING  cannot check the team until the team is known" in item3(r) and "OK" not in item3(r)
    assert not any(c.startswith("security find-certificate") for c in env.calls())


def test_setup_writes_the_team_file_from_a_typed_id(env):
    env.identities()
    r = env.run("signing-setup.sh", stdin=f"{TEAM}\n")
    assert f"Wrote {env.local.name}" in r.stdout
    assert env.local.read_text().splitlines()[-1] == f"DEVELOPMENT_TEAM = {TEAM}"
    assert "1. Your team ID" in r.stdout and f"OK       team {TEAM}" in r.stdout
    assert sl_team_from(env) == TEAM


def sl_team_from(env):
    m = re.search(r"^DEVELOPMENT_TEAM = (\S+)$", env.local.read_text(), re.M)
    return m.group(1)


@pytest.mark.parametrize("typed", ["abcde12345", "ABCDE1234", "ABCDE123456", "ABCDE-2345", "ABCDE 2345"])
def test_setup_refuses_a_bad_team_id(env, typed):
    r = env.run("signing-setup.sh", stdin=typed + "\n")
    assert not env.local.exists()
    assert "not a team ID" in r.stdout


def test_setup_skips_when_nothing_is_typed_and_never_overwrites(env):
    assert not env.run("signing-setup.sh", stdin="\n").returncode == 0 and not env.local.exists()
    env.team_file("QWERTY1234")
    env.run("signing-setup.sh", stdin=f"{TEAM}\n")
    assert "QWERTY1234" in env.local.read_text() and TEAM not in env.local.read_text()


def test_setup_never_runs_notarytool_or_asks_for_a_password(env):
    r = env.run("signing-setup.sh", stdin="\n")
    assert "app-specific password" in r.stdout  # it names it, and says the command asks for it itself
    assert not any(c.startswith(("xcrun", "codesign")) and not c.startswith("xcrun notarytool history") for c in env.calls())
    script = (SCRIPTS / "signing-setup.sh").read_text()
    assert "read -rs" not in script and "read -s" not in script


# ---- fixes from the signing review -----------------------------------------------------------------------------------------


def test_check_signing_verifies_not_only_describes(env):
    app = make_app(env.tmp)
    sign_all_good(env, app)
    assert env.run("check-signing.sh", app, "--team", TEAM).returncode == 0
    assert any(c.startswith("codesign --verify --strict --deep --all-architectures ") for c in env.calls())
    # a signature whose sealed files do not verify fails, though describing it looks fine
    (env.state / (str((app / "Contents/MacOS/Midstory").resolve()).replace("/", "_") + ".verifyfail")).write_text("")
    r = env.run("check-signing.sh", app, "--team", TEAM)
    assert r.returncode == 1
    assert "PROBLEM: Contents/MacOS/Midstory: codesign --verify failed: a sealed resource is missing or invalid" in r.stdout


def test_check_signing_requires_developer_id_not_apple_development(env):
    problems = run_bad(env, lambda app: env.signed(app, dv(authority="Apple Development: pat@example.com")))
    assert len(problems) == 1
    assert problems[0].startswith('PROBLEM: Midstory.app: not signed with a "Developer ID Application" certificate')
    assert "Apple Development: pat@example.com" in problems[0]


def test_nested_bundle_executables_are_found_by_content(tmp_path):
    app = make_app(tmp_path, nested=True)
    r = subprocess.run(["bash", "-c", f'. "{SCRIPTS}/signing-lib.sh"; sl_macho_files "{app}"'], capture_output=True, text=True)
    found = [Path(p).relative_to(app).as_posix() for p in r.stdout.splitlines()]
    for rel in NESTED:
        assert rel in found, rel
    assert "Contents/Frameworks/Sparkle.framework/Sparkle" not in found  # the link is not a second file
    assert sorted(found) == sorted(p.relative_to(app).as_posix() for p in macho_files(app))
    deeper = [p.count("/") for p in found]
    assert deeper == sorted(deeper, reverse=True)
    bundles = subprocess.run(["bash", "-c", f'. "{SCRIPTS}/signing-lib.sh"; sl_nested_bundles "{app}"'], capture_output=True, text=True)
    assert sorted(bundles.stdout.splitlines()) == sorted(str(b) for b in nested_bundles(app))


def test_check_signing_covers_nested_bundles(env):
    app = make_app(env.tmp, nested=True)
    sign_all_good(env, app)
    assert env.run("check-signing.sh", app, "--team", TEAM).returncode == 0
    looked = "\n".join(c for c in env.calls() if c.startswith("codesign -dvvv"))
    for rel in ("Sparkle.framework", "Updater.app", "Installer.xpc", "Helper.xpc", "Tools.framework"):
        assert re.search(rf"codesign -dvvv \S*{rel}$", looked, re.M), rel
    # an unsigned bundle (its files signed, its own seal missing) is a problem
    key = str(nested_bundles(app)[0].resolve()).replace("/", "_")
    (env.state / f"{key}.dv").unlink()
    r = env.run("check-signing.sh", app, "--team", TEAM)
    assert r.returncode == 1 and ": not signed" in r.stdout


def test_release_signs_every_nested_bundle_after_its_files_and_the_app_last(env):
    ready(env)
    out = env.tmp / "out"
    r = env.run("release-mac.sh", "--out", out, extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, nested=True))})
    assert r.returncode == 0, r.stdout + r.stderr
    app = (out / "Midstory.app").resolve()
    sign = [c.split(f"--sign {SHA} ", 1)[1] for c in env.calls() if c.startswith("codesign") and "--sign" in c]
    files = [str(p) for p in macho_files(app)]
    bundles = [str(b) for b in nested_bundles(app)]
    assert len(bundles) >= 4 and not any("XPCServices/Installer.xpc" in b for b in bundles)  # Sparkle's services are gone
    assert sorted(sign) == sorted(files + bundles + [str(app)]) and sign[-1] == str(app)
    # every file before the bundles, and a bundle after everything inside it
    last_file = max(sign.index(f) for f in files)
    assert last_file < min(sign.index(b) for b in bundles)
    for b in bundles:
        for f in files + bundles:
            if f != b and f.startswith(b + "/"):
                assert sign.index(f) < sign.index(b), (f, b)
    # the checker ran over all of it
    assert "check-signing: OK" in r.stdout and f"{len(files) + len(bundles) + 1} item(s)" in r.stdout


def test_release_removes_sparkles_xpc_services_before_signing(env):
    ready(env)
    out = env.tmp / "out"
    r = env.run("release-mac.sh", "--out", out, extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, nested=True))})
    assert r.returncode == 0, r.stdout + r.stderr
    fw = out / "Midstory.app/Contents/Frameworks/Sparkle.framework"
    assert not list(fw.rglob("*.xpc")) and not (fw / "Versions/B/XPCServices").exists() and not os.path.lexists(fw / "XPCServices")
    assert (fw / "Versions/B/Updater.app").is_dir() and (out / "Midstory.app/Contents/XPCServices/Helper.xpc").is_dir()  # nothing else went
    assert not any("XPCServices/Installer" in c or "Downloader" in c for c in env.calls())  # never signed, never checked


def test_build_script_removes_sparkles_xpc_services_too():
    text = (SCRIPTS / "build-mac.sh").read_text()
    assert text.index("sl_strip_sparkle_xpc") < text.index("Signing ad hoc")


def test_release_builds_from_new_temporary_folders_and_removes_them(env):
    ready(env)
    out = env.tmp / "out"
    tmp_root = env.tmp / "tmproot"
    tmp_root.mkdir()
    r = env.run("release-mac.sh", "--out", out, extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env)), "TMPDIR": str(tmp_root)})
    assert r.returncode == 0, r.stdout + r.stderr
    calls = env.calls()
    runtime_call = next(c for c in calls if c.startswith("runtime-build "))
    build_call = next(c for c in calls if c.startswith("build "))
    assert calls.index(runtime_call) < calls.index(build_call) < calls.index(next(c for c in calls if c.startswith("codesign")))
    rt = runtime_call.split("--out ", 1)[1]
    assert build_call.split("--runtime ", 1)[1].split(" ")[0] == rt
    derived = build_call.split("--derived ", 1)[1].strip()
    # new temporary folders, not the reused ones under apps/apple/build
    for path in (rt, derived):
        assert path.startswith(str(tmp_root.resolve()) + "/") or path.startswith(str(tmp_root) + "/"), path
        assert "/apps/apple/build" not in path
    assert "midstory-release." in rt and rt.endswith("/runtime") and derived.endswith("/DerivedData")
    # and they are gone afterwards, while the app, the zip and the record stay
    assert not Path(rt).exists() and not Path(derived).exists() and not list(tmp_root.iterdir())
    assert (out / "Midstory.app").is_dir() and (out / "Midstory-0.1.0.zip").is_file()


def test_release_cleans_up_when_the_build_fails(env):
    ready(env)
    tmp_root = env.tmp / "tmproot"
    tmp_root.mkdir()
    bad = env.tmp / "bad-build.sh"
    bad.write_text("#!/bin/bash\nexit 3\n")
    bad.chmod(0o755)
    r = env.run("release-mac.sh", "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(bad), "TMPDIR": str(tmp_root)})
    assert r.returncode != 0 and not list(tmp_root.iterdir())
    assert not any(c.startswith("codesign") for c in env.calls())


def test_release_no_longer_takes_a_runtime_folder(env):
    ready(env)
    r = env.run("release-mac.sh", "--dry-run", "--out", env.tmp / "o", "--runtime", env.tmp)
    assert r.returncode == 1 and "builds its own runtime" in r.stderr


def test_release_dry_run_prints_the_fresh_build_and_creates_no_folder(env):
    ready(env)
    tmp_root = env.tmp / "tmproot"
    tmp_root.mkdir()
    r = env.run("release-mac.sh", "--dry-run", "--out", env.tmp / "o", extra_env={"TMPDIR": str(tmp_root), "MIDSTORY_TESTING": ""})
    assert r.returncode == 0, r.stderr
    assert "build-runtime.sh --out" in r.stdout and "temporary" in r.stdout and "/runtime" in r.stdout
    assert "--derived" in r.stdout and "DerivedData" in r.stdout and "--runtime" in r.stdout
    assert "rm -rf" in r.stdout and "XPCServices" in r.stdout
    assert "make-appcast.sh --check-app" in r.stdout
    assert not list(tmp_root.iterdir())


def test_release_ignores_the_build_override_unless_the_test_switch_is_set(env):
    ready(env)
    stand_in = fake_build(env)
    # a dry run only prints; it shows which scripts a real run would use
    on = env.run("release-mac.sh", "--dry-run", "--out", env.tmp / "o", extra_env={"MIDSTORY_RELEASE_BUILD": str(stand_in)})
    assert str(stand_in) in on.stdout
    for switch in ("", "0", "yes"):
        off = env.run("release-mac.sh", "--dry-run", "--out", env.tmp / "o", extra_env={"MIDSTORY_RELEASE_BUILD": str(stand_in), "MIDSTORY_TESTING": switch})
        assert str(stand_in) not in off.stdout and str(SCRIPTS / "build-mac.sh") in off.stdout
        assert str(env.bin / "fake-runtime.sh") not in off.stdout and str(SCRIPTS / "build-runtime.sh") in off.stdout


def test_release_stops_on_a_built_app_with_an_unusable_key(env):
    ready(env)
    for pubkey in ("", "not base64!", base64.b64encode(b"short").decode()):
        r = env.run("release-mac.sh", "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pubkey))})
        assert r.returncode == 1 and "SUPublicEDKey" in r.stderr, pubkey
        assert not any(c.startswith(("codesign", "xcrun")) and not c.startswith("xcrun notarytool history") for c in env.calls())


def test_release_without_updates_signs_an_app_with_no_feed_and_no_key(env):
    ready(env)
    out = env.tmp / "out"
    for feed, pubkey in (("", ""), (None, None)):  # the settings unset (empty strings in Info.plist), or the keys absent
        shutil.rmtree(out, ignore_errors=True)
        r = env.run("release-mac.sh", "--no-updates", "--out", out, extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pubkey, feed=feed))})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "Updates are OFF" in r.stdout and "Updates are off in this build." in r.stdout
        calls = env.calls()
        assert not any("make-appcast" in c for c in calls)
        assert any(c.startswith("codesign") and c.endswith(f"--sign {SHA} {(out / 'Midstory.app').resolve()}") for c in calls)
        assert any(c.startswith("xcrun notarytool submit") for c in calls) and any(c.startswith("xcrun stapler staple") for c in calls)
        assert "updates: off" in (out / "Midstory-0.1.0.build.txt").read_text()


def test_release_without_updates_refuses_an_app_with_a_feed_or_a_key(env):
    ready(env)
    for feed, pubkey in ((FEED, PUBKEY), (FEED, ""), ("", PUBKEY), ("http://127.0.0.1:8123/appcast.xml", None)):
        r = env.run("release-mac.sh", "--no-updates", "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pubkey, feed=feed))})
        assert r.returncode == 1 and "--no-updates is only for an app built with no update feed" in r.stderr, (feed, pubkey)
        assert not any(c.startswith(("codesign", "xcrun")) and not c.startswith("xcrun notarytool history") for c in env.calls())


def test_release_without_updates_does_not_go_with_an_appcast(env):
    ready(env)
    for extra in (["--appcast", str(env.tmp / "feed")], ["--appcast", str(env.tmp / "feed"), "--ed-key-file", str(env.tmp / "k")]):
        (env.tmp / "k").write_text("invented\n")
        r = env.run("release-mac.sh", "--no-updates", *extra, "--out", env.tmp / "out", extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env))})
        assert r.returncode == 1 and "does not go with --appcast" in r.stderr
        assert not (env.tmp / "out").exists() and not (env.tmp / "feed").exists()
        assert not any(c.startswith(("build", "codesign", "xcrun")) and not c.startswith("xcrun notarytool history") for c in env.calls())


def test_release_without_updates_dry_run_says_so_and_changes_nothing(env):
    ready(env)
    r = env.run("release-mac.sh", "--dry-run", "--no-updates", "--out", env.tmp / "o")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Updates are OFF" in r.stdout and "updates: off" in r.stdout and "make-appcast.sh" not in r.stdout
    assert not (env.tmp / "o").exists()

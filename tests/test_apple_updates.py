"""The Mac app's updates (Sparkle 2): the appcast scripts, the local feed server, and how the project wires Sparkle in. Headless.
Everything is invented (Pat Example, example.com). The signing key is a throwaway Ed25519 key made in a temporary file with
`openssl`; Sparkle's own `sign_update` (from the pinned package's artifact) is the real tool, and the tests that need it are
skipped, with the reason, when the package has not been resolved. Nothing touches the network, a keychain or the real home."""

import base64
import http.client
import os
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APPLE = ROOT / "apps" / "apple"
SCRIPTS = APPLE / "scripts"
PBX = APPLE / "Midstory.xcodeproj" / "project.pbxproj"
NS = {"sparkle": "http://www.andymatuschak.org/xml-namespaces/sparkle"}

sys.path.insert(0, str(SCRIPTS))
import serve_feed  # noqa: E402

needs_bash = pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")


def sparkle_bin():
    candidates = [os.environ.get("MIDSTORY_SPARKLE_BIN", ""), str(APPLE / "build/DerivedData/SourcePackages/artifacts/sparkle/Sparkle/bin")]
    for c in candidates:
        if c and (Path(c) / "sign_update").is_file():
            return Path(c)
    return None


needs_sparkle = pytest.mark.skipif(
    sparkle_bin() is None or shutil.which("openssl") is None,
    reason="Sparkle's sign_update is not here (resolve the pinned package: apps/apple/scripts/build-mac.sh), or openssl is missing",
)


def make_key(path: Path) -> Path:
    """A throwaway Ed25519 key as Sparkle's key-file format: the 32-byte seed in base64. Never a real key."""
    pem = subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519"], capture_output=True, check=True).stdout
    der = subprocess.run(["openssl", "pkey", "-outform", "DER"], input=pem, capture_output=True, check=True).stdout
    path.write_text(base64.b64encode(der[-32:]).decode() + "\n")
    return path


def appcast(tmp: Path, zip_: Path, key: Path, version: str, build: str, feed_dir: Path):
    return subprocess.run(
        ["bash", str(SCRIPTS / "make-appcast.sh"), "--zip", str(zip_), "--dir", str(feed_dir), "--version", version, "--build", build,
         "--ed-key-file", str(key), "--sparkle-bin", str(sparkle_bin())],
        capture_output=True, text=True, cwd=tmp, timeout=60,
    )


def fake_zip(tmp: Path, name: str, body: bytes) -> Path:
    p = tmp / "in" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"PK\x03\x04 invented zip " + body)
    return p


def verify(args: list, key: Path):
    return subprocess.run([str(sparkle_bin() / "sign_update"), "--verify", "--ed-key-file", str(key), *map(str, args)], capture_output=True, text=True)


# ---- the appcast --------------------------------------------------------------------------------------------------------

@needs_bash
@needs_sparkle
def test_appcast_item_verifies_with_the_key_and_fails_with_another(tmp_path):
    key, other = make_key(tmp_path / "k.b64"), make_key(tmp_path / "other.b64")
    feed = tmp_path / "feed"
    r = appcast(tmp_path, fake_zip(tmp_path, "Midstory-0.2.0.zip", b"one"), key, "0.2.0", "7", feed)
    assert r.returncode == 0, r.stdout + r.stderr
    item = ET.parse(feed / "appcast.xml").getroot().find("channel/item")
    enc = item.find("enclosure")
    sig = enc.get("{%s}edSignature" % NS["sparkle"])
    assert enc.get("url") == "Midstory-0.2.0.zip" and enc.get("length") == str((feed / "Midstory-0.2.0.zip").stat().st_size)
    assert item.findtext("sparkle:version", namespaces=NS) == "7"
    assert item.findtext("sparkle:shortVersionString", namespaces=NS) == "0.2.0"
    assert item.findtext("sparkle:minimumSystemVersion", namespaces=NS) == "14.0"
    assert verify([feed / "Midstory-0.2.0.zip", sig], key).returncode == 0
    assert verify([feed / "Midstory-0.2.0.zip", sig], other).returncode != 0
    assert verify([feed / "appcast.xml"], key).returncode == 0  # the feed itself is signed, which the app requires
    assert verify([feed / "appcast.xml"], other).returncode != 0


@needs_bash
@needs_sparkle
def test_appcast_stays_well_formed_across_two_releases(tmp_path):
    key = make_key(tmp_path / "k.b64")
    feed = tmp_path / "feed"
    assert appcast(tmp_path, fake_zip(tmp_path, "Midstory-0.2.0.zip", b"one"), key, "0.2.0", "7", feed).returncode == 0
    assert appcast(tmp_path, fake_zip(tmp_path, "Midstory-0.3.0.zip", b"two two"), key, "0.3.0", "8", feed).returncode == 0
    items = ET.parse(feed / "appcast.xml").getroot().findall("channel/item")
    assert [i.findtext("sparkle:version", namespaces=NS) for i in items] == ["8", "7"]  # newest first, each once
    assert verify([feed / "appcast.xml"], key).returncode == 0
    for i in items:
        sig = i.find("enclosure").get("{%s}edSignature" % NS["sparkle"])
        assert verify([feed / i.find("enclosure").get("url"), sig], key).returncode == 0
    # a release run again replaces its item, and the feed still verifies
    assert appcast(tmp_path, fake_zip(tmp_path, "Midstory-0.3.0.zip", b"two again"), key, "0.3.0", "8", feed).returncode == 0
    items = ET.parse(feed / "appcast.xml").getroot().findall("channel/item")
    assert [i.findtext("sparkle:version", namespaces=NS) for i in items] == ["8", "7"]
    assert verify([feed / "appcast.xml"], key).returncode == 0
    assert "Pat Example" not in (feed / "appcast.xml").read_text()


@needs_bash
def test_appcast_refuses_bad_input_without_writing(tmp_path):
    zip_ = fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x")
    for extra in (["--version", "1 2", "--build", "7"], ["--version", "0.2.0"], ["--version", "0.2.0", "--build", "7", "--ed-key-file", str(tmp_path / "missing")]):
        r = subprocess.run(["bash", str(SCRIPTS / "make-appcast.sh"), "--zip", str(zip_), "--dir", str(tmp_path / "feed"), "--sparkle-bin", str(tmp_path), *extra],
                           capture_output=True, text=True, cwd=tmp_path, timeout=30)
        assert r.returncode != 0
    assert not (tmp_path / "feed").exists()


def add_item(feed: Path, version: str, build: str):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / "appcast.py"), "add", str(feed), "--title", f"Midstory {version}", "--version", version,
         "--build", build, "--length", "10", "--signature", "c2ln", "--file", f"Midstory-{version}.zip"],
        capture_output=True, text=True, timeout=30,
    )


def builds(feed: Path):
    return [i.findtext("sparkle:version", namespaces=NS) for i in ET.parse(feed).getroot().findall("channel/item")]


def test_appcast_build_number_must_rise(tmp_path):
    feed = tmp_path / "appcast.xml"
    assert add_item(feed, "0.2.0", "7").returncode == 0
    assert add_item(feed, "0.3.0", "9").returncode == 0
    for version, build in (("0.2.5", "8"), ("0.4.0", "9"), ("0.4.0", "3"), ("0.4.0", "7"), ("0.4.0", "x1")):  # lower, equal (other version), old, bad
        r = add_item(feed, version, build)
        assert r.returncode != 0 and "appcast:" in r.stderr, (version, build)
        assert builds(feed) == ["9", "7"], (version, build)  # the feed is untouched
    # numbers are compared as numbers, not as text
    assert add_item(feed, "0.5.0", "10").returncode == 0
    assert builds(feed) == ["10", "9", "7"]
    # the same version and build again replaces its own item
    assert add_item(feed, "0.5.0", "10").returncode == 0
    assert builds(feed) == ["10", "9", "7"]


# ---- the release script's appcast step ----------------------------------------------------------------------------------

@needs_bash
def test_release_dry_run_prints_the_appcast_step_and_changes_nothing(tmp_path):
    from test_apple_signing import Env, ready, tree_hash

    env = Env(tmp_path)
    ready(env)
    feed = tmp_path / "never-made-feed"
    key = tmp_path / "k.b64"
    key.write_text("invented\n")
    out = tmp_path / "out"
    out.mkdir()
    before = tree_hash(out)
    r = env.run("release-mac.sh", "--dry-run", "--out", out, "--appcast", feed, "--ed-key-file", key)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "7. Appcast" in r.stdout and "make-appcast.sh" in r.stdout and str(feed) in r.stdout and "--ed-key-file" in r.stdout
    assert not feed.exists() and tree_hash(out) == before
    assert not any(c.startswith("sign_update") for c in env.calls())
    # without --appcast there is no such step, and a key file alone is refused
    plain = env.run("release-mac.sh", "--dry-run", "--out", out)
    assert "Appcast" not in plain.stdout
    assert env.run("release-mac.sh", "--dry-run", "--out", out, "--ed-key-file", key).returncode != 0


# ---- the local feed server ----------------------------------------------------------------------------------------------

def get(server, path, method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    c.request(method, path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, body


def test_feed_server_serves_only_its_folder_on_loopback(tmp_path):
    root = tmp_path / "feed"
    (root / "sub").mkdir(parents=True)
    (root / "appcast.xml").write_text("<rss/>")
    (root / "sub" / "a.txt").write_text("a")
    secret = tmp_path / "secret.txt"
    secret.write_text("not for the feed")
    (root / "link.txt").symlink_to(secret)
    server = serve_feed.make_server(root, 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        assert server.server_address[0] == "127.0.0.1" and server.server_address[1] != 0
        assert get(server, "/appcast.xml") == (200, b"<rss/>")
        assert get(server, "/sub/a.txt")[0] == 200
        assert get(server, "/appcast.xml", "HEAD")[0] == 200
        assert get(server, "/")[0] == 404 and get(server, "/sub/")[0] == 404  # no listing
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/sub/../../secret.txt", "/link.txt", "/missing"):
            status, body = get(server, path)
            assert status == 404 and b"not for the feed" not in body, path
        assert get(server, "/appcast.xml", "POST")[0] in (501, 405)
    finally:
        server.shutdown()
        server.server_close()


@needs_bash
def test_feed_script_refuses_what_is_not_a_folder(tmp_path):
    r = subprocess.run(["bash", str(SCRIPTS / "serve-test-feed.sh"), str(tmp_path / "nope")], capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and "not a folder" in r.stderr
    r = subprocess.run(["bash", str(SCRIPTS / "serve-test-feed.sh")], capture_output=True, text=True, timeout=30)
    assert r.returncode != 0


# ---- how the project wires Sparkle in -----------------------------------------------------------------------------------

def target_block(name: str) -> str:
    pbx = PBX.read_text()
    m = re.search(r"/\* %s \*/ = \{\n\t\t\tisa = PBXNativeTarget;.*?\n\t\t\};" % re.escape(name), pbx, re.S)
    assert m, name
    return m.group(0)


def test_only_the_mac_target_links_sparkle():
    pbx = PBX.read_text()
    assert len(re.findall(r"XCRemoteSwiftPackageReference \"Sparkle\"", pbx)) >= 2
    assert re.search(r"kind = exactVersion;\n\t\t\t\tversion = 2\.\d+\.\d+;", pbx)  # one exact 2.x release, no range
    assert "upToNextMajor" not in pbx and "upToNextMinor" not in pbx
    assert "Sparkle" in target_block("Midstory")
    for other in ("MidstoryiOS", "MidstoryWatch"):
        assert "Sparkle" not in target_block(other)
    # the build-file entries for Sparkle sit in the Mac target's frameworks phase only
    phases = dict(re.findall(r"(\w+) /\* Frameworks \*/ = \{\n\t\t\tisa = PBXFrameworksBuildPhase;.*?files = \((.*?)\);", pbx, re.S))
    assert sum("Sparkle" in v for v in phases.values()) == 1
    for sources in (APPLE / "iOS", APPLE / "Watch"):
        assert not any("Sparkle" in p.read_text(errors="ignore") for p in sources.rglob("*.swift"))


def test_package_resolved_pins_the_same_exact_release():
    pbx = PBX.read_text()
    version = re.search(r"kind = exactVersion;\n\t\t\t\tversion = (2\.\d+\.\d+);", pbx).group(1)
    resolved = (PBX.parent / "project.xcworkspace/xcshareddata/swiftpm/Package.resolved").read_text()
    assert f'"version" : "{version}"' in resolved and "sparkle-project/Sparkle" in resolved


def test_build_settings_reach_the_info_plist_and_default_to_off():
    plist = plistlib.loads((APPLE / "MacInfo.plist").read_bytes())
    assert plist["SUFeedURL"] == "$(SPARKLE_FEED_URL)" and plist["SUPublicEDKey"] == "$(SPARKLE_PUBLIC_KEY)"
    assert plist["SURequireSignedFeed"] is True and plist["SUVerifyUpdateBeforeExtraction"] is True
    assert plist["SUSignedFeedFailureExpirationInterval"] == 0  # no fallback to an unsigned feed
    assert plist["SUAutomaticallyUpdate"] is False and plist["SUAllowsAutomaticUpdates"] is False
    pbx = PBX.read_text()
    mac = [m for m in re.findall(r"INFOPLIST_FILE = ([^;]+);", pbx)]
    assert mac.count("MacInfo.plist") == 2  # Debug and Release of the Mac target only
    shared = re.sub(r"//.*", "", (APPLE / "Signing.xcconfig").read_text())
    assert re.search(r"^SPARKLE_FEED_URL\s*=\s*$", shared, re.M) and re.search(r"^SPARKLE_PUBLIC_KEY\s*=\s*$", shared, re.M)
    example = (APPLE / "Signing.local.xcconfig.example").read_text()
    assert "SPARKLE_FEED_URL" in example and "SPARKLE_PUBLIC_KEY" in example and "https:/$()/" in example


@pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("xcodebuild") is None or not (APPLE / "build/DerivedData/SourcePackages/checkouts/Sparkle").is_dir(),
    reason="needs a Mac with Xcode and the pinned Sparkle package already resolved in apps/apple/build/DerivedData",
)
def test_a_real_build_writes_the_settings_into_the_app(tmp_path):
    key = base64.b64encode(bytes(range(32))).decode()
    r = subprocess.run(
        ["xcodebuild", "-project", str(APPLE / "Midstory.xcodeproj"), "-scheme", "Midstory", "-configuration", "Debug",
         "-destination", "platform=macOS,arch=arm64", "-derivedDataPath", str(tmp_path / "dd"),
         "-clonedSourcePackagesDirPath", str(APPLE / "build/DerivedData/SourcePackages"), "-disableAutomaticPackageResolution",
         "-skipPackagePluginValidation", "CODE_SIGNING_ALLOWED=NO", "-quiet", "build",
         "SPARKLE_FEED_URL=http://127.0.0.1:9/appcast.xml", f"SPARKLE_PUBLIC_KEY={key}"],
        capture_output=True, text=True, timeout=900,
    )
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    app = tmp_path / "dd/Build/Products/Debug/Midstory.app"
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    assert info["SUFeedURL"] == "http://127.0.0.1:9/appcast.xml" and info["SUPublicEDKey"] == key
    assert info["SURequireSignedFeed"] is True and info["CFBundleShortVersionString"]
    assert (app / "Contents/Frameworks/Sparkle.framework").is_dir()


@needs_bash
def test_nested_bundles_are_found_deepest_first_and_the_adhoc_entitlement_is_only_for_adhoc(tmp_path):
    app = tmp_path / "Midstory.app"
    for rel in ("Contents/Frameworks/Sparkle.framework/Versions/B/Updater.app/Contents/MacOS",
                "Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices/Installer.xpc/Contents/MacOS",
                "Contents/Resources/other"):
        (app / rel).mkdir(parents=True)
    r = subprocess.run(["bash", "-c", f'. "{SCRIPTS}/signing-lib.sh"; sl_nested_bundles "{app}"'], capture_output=True, text=True)
    found = [Path(p).name for p in r.stdout.split()]
    assert sorted(found) == ["Installer.xpc", "Sparkle.framework", "Updater.app"] and found[-1] == "Sparkle.framework"
    # the ad hoc entitlement lives outside the release entitlements folder, so check-signing never sees it as allowed
    assert not (APPLE / "Entitlements" / "adhoc-app.entitlements").exists()
    assert "adhoc-app.entitlements" in (SCRIPTS / "build-mac.sh").read_text()
    assert "adhoc-app" not in (SCRIPTS / "release-mac.sh").read_text()


@needs_bash
@needs_sparkle
def test_release_script_adds_the_zip_to_the_appcast(tmp_path):
    from test_apple_signing import Env, fake_build, ready

    env = Env(tmp_path)
    ready(env)
    key = make_key(tmp_path / "k.b64")
    feed = tmp_path / "feed"
    out = tmp_path / "out"
    r = env.run("release-mac.sh", "--out", out, "--appcast", feed, "--ed-key-file", key,
                extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pub_of(key))), "MIDSTORY_SPARKLE_BIN": str(sparkle_bin())})
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.index("Record:") < r.stdout.index("7. Appcast")  # after the final zip
    item = ET.parse(feed / "appcast.xml").getroot().find("channel/item")
    sig = item.find("enclosure").get("{%s}edSignature" % NS["sparkle"])
    assert item.find("enclosure").get("url") == "Midstory-0.1.0.zip"
    assert (feed / "Midstory-0.1.0.zip").read_bytes() == (out / "Midstory-0.1.0.zip").read_bytes()
    assert verify([feed / "Midstory-0.1.0.zip", sig], key).returncode == 0
    assert verify([feed / "appcast.xml"], key).returncode == 0


# ---- Sparkle's tools are pinned, the key stays out of the feed, the app and the key must match ---------------------------------

needs_openssl = pytest.mark.skipif(shutil.which("openssl") is None or shutil.which("xxd") is None, reason="needs openssl and xxd")

FAKE_SIGN = """#!/bin/bash
echo "sign_update $*" >> "$FAKE_TOOL_LOG"
case " $* " in *" --verify "*) exit 0 ;; esac
echo 'sparkle:edSignature="c2lnbmF0dXJl" length="21"'
"""
FAKE_KEYS = """#!/bin/bash
echo "generate_keys $*" >> "$FAKE_TOOL_LOG"
[ "$FAKE_KEYS_PUB" = none ] && exit 0
echo "$FAKE_KEYS_PUB"
"""


def pub_of(keyfile: Path) -> str:
    """The public half (base64) of a throwaway key file, derived with openssl."""
    seed = base64.b64decode(keyfile.read_text().strip())[:32]
    der = bytes.fromhex("302e020100300506032b657004220420") + seed
    pub = subprocess.run(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"], input=der, capture_output=True, check=True).stdout
    return base64.b64encode(pub[-32:]).decode()


class FakeSparkle:
    """A folder with fake sign_update and generate_keys, and a pin file for them (used only with MIDSTORY_TESTING=1)."""

    def __init__(self, tmp: Path, pubkey: str = "none"):
        import hashlib

        self.bin = tmp / "sparkle-bin"
        self.bin.mkdir()
        self.log = tmp / "fake-tool.log"
        self.pin = tmp / "tools.pin"
        lines = []
        for name, body in (("sign_update", FAKE_SIGN), ("generate_keys", FAKE_KEYS)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
            lines.append(f"{name}.sha256={hashlib.sha256(body.encode()).hexdigest()}")
        self.pin.write_text("# invented pin for the fake tools\n" + "\n".join(lines) + "\n")
        self.env = {
            "MIDSTORY_TESTING": "1",
            "MIDSTORY_SPARKLE_PIN": str(self.pin),
            "MIDSTORY_SPARKLE_BIN": str(self.bin),
            "FAKE_TOOL_LOG": str(self.log),
            "FAKE_KEYS_PUB": pubkey,
        }

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


def run_appcast(tmp: Path, fake: FakeSparkle, *args, extra_env=None):
    return subprocess.run(
        ["bash", str(SCRIPTS / "make-appcast.sh"), *map(str, args)],
        capture_output=True, text=True, cwd=tmp, timeout=60, env={**os.environ, **fake.env, **(extra_env or {})},
    )


def appcast_args(zip_: Path, feed: Path, key: Path, build="7"):
    return ["--zip", zip_, "--dir", feed, "--version", "0.2.0", "--build", build, "--ed-key-file", key]


def test_the_pin_file_names_both_tools_with_real_looking_hashes():
    lines = [ln.split(".sha256=") for ln in (SCRIPTS / "sparkle-tools.pin").read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    assert sorted(n for n, _ in lines) == ["generate_keys", "sign_update"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for _, h in lines)


@needs_sparkle
def test_the_pinned_hashes_match_the_pinned_sparkle_package():
    import hashlib

    for line in (SCRIPTS / "sparkle-tools.pin").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, want = line.split(".sha256=")
            assert hashlib.sha256((sparkle_bin() / name).read_bytes()).hexdigest() == want, name


@needs_bash
def test_a_tool_with_the_wrong_hash_is_refused_before_any_key_is_passed(tmp_path):
    key = tmp_path / "k.b64"
    key.write_text("invented-not-a-real-key\n")
    fake = FakeSparkle(tmp_path)
    (fake.bin / "sign_update").write_text(FAKE_SIGN + "# planted\n")  # no longer what the pin names
    zip_ = fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x")
    for via in ("--sparkle-bin", "MIDSTORY_SPARKLE_BIN"):
        if via == "--sparkle-bin":
            r = run_appcast(tmp_path, fake, *appcast_args(zip_, tmp_path / "feed", key), "--sparkle-bin", fake.bin, extra_env={"MIDSTORY_SPARKLE_BIN": ""})
        else:
            r = run_appcast(tmp_path, fake, *appcast_args(zip_, tmp_path / "feed", key))
        assert r.returncode == 1 and "not the pinned Sparkle sign_update" in r.stderr and "Refusing to run it" in r.stderr, via
        assert fake.calls() == [], via  # the tool never ran, so it never saw the key file's name or its contents
        assert not (tmp_path / "feed").exists(), via


@needs_bash
def test_the_pin_override_is_ignored_without_the_test_switch(tmp_path):
    key = tmp_path / "k.b64"
    key.write_text("invented\n")
    fake = FakeSparkle(tmp_path)
    for switch in ("", "0"):
        r = run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), tmp_path / "feed", key), extra_env={"MIDSTORY_TESTING": switch})
        assert r.returncode == 1 and "not the pinned Sparkle sign_update" in r.stderr
        assert fake.calls() == []


@needs_bash
def test_a_tool_with_the_right_hash_runs_and_every_call_names_the_midstory_account(tmp_path):
    key = tmp_path / "k.b64"
    key.write_text("invented\n")
    fake = FakeSparkle(tmp_path)
    r = run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), tmp_path / "feed", key))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = fake.calls()
    assert len(calls) == 4  # sign the zip, sign the feed, verify both
    assert all(" --account midstory " in c and "--ed-key-file " in c for c in calls), calls


@needs_bash
def test_a_key_file_inside_the_feed_folder_is_refused(tmp_path):
    feed = tmp_path / "feed"
    feed.mkdir()
    fake = FakeSparkle(tmp_path)
    for key in (feed / "k.b64", feed / "sub" / "k.b64"):
        key.parent.mkdir(exist_ok=True)
        key.write_text("invented\n")
        r = run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), feed, key))
        assert r.returncode == 1 and "inside the feed folder" in r.stderr
    # also through a relative path and a link
    link = tmp_path / "link"
    link.symlink_to(feed)
    r = run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), tmp_path / "link", feed / "k.b64"))
    assert r.returncode == 1 and "inside the feed folder" in r.stderr
    assert fake.calls() == [] and not (feed / "Midstory-0.2.0.zip").exists() and not (feed / "appcast.xml").exists()
    # a key beside the feed folder is fine
    outside = tmp_path / "keys" / "k.b64"
    outside.parent.mkdir()
    outside.write_text("invented\n")
    assert run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), feed, outside)).returncode == 0


@needs_bash
def test_the_appcast_refuses_a_build_number_that_does_not_rise(tmp_path):
    key = tmp_path / "k.b64"
    key.write_text("invented\n")
    fake = FakeSparkle(tmp_path)
    feed = tmp_path / "feed"
    assert run_appcast(tmp_path, fake, *appcast_args(fake_zip(tmp_path, "Midstory-0.2.0.zip", b"x"), feed, key, build="7")).returncode == 0
    before = (feed / "appcast.xml").read_text()
    r = run_appcast(tmp_path, fake, "--zip", fake_zip(tmp_path, "Midstory-0.1.0.zip", b"old"), "--dir", feed, "--version", "0.1.0", "--build", "6", "--ed-key-file", key)
    assert r.returncode != 0 and "must rise" in r.stderr
    assert "6" not in [i.findtext("sparkle:version", namespaces=NS) for i in ET.parse(feed / "appcast.xml").getroot().findall("channel/item")]
    assert before == (feed / "appcast.xml").read_text()  # the feed is untouched


def check_app_run(env, app: Path, fake: FakeSparkle, *args):
    return subprocess.run(
        ["bash", str(SCRIPTS / "make-appcast.sh"), "--check-app", str(app), *map(str, args)],
        capture_output=True, text=True, cwd=env.tmp, timeout=60, env={**env.env, **fake.env},
    )


@needs_bash
@needs_openssl
def test_check_app_accepts_a_matching_key_file_and_names_the_mismatch(tmp_path):
    from test_apple_signing import Env, make_app

    env = Env(tmp_path)
    key, other = make_key(tmp_path / "k.b64"), make_key(tmp_path / "other.b64")
    fake = FakeSparkle(tmp_path)
    app = make_app(tmp_path / "ok", pubkey=pub_of(key))
    r = check_app_run(env, app, fake, "--ed-key-file", key)
    assert r.returncode == 0 and "matches the signing key" in r.stdout, r.stdout + r.stderr
    r = check_app_run(env, app, fake, "--ed-key-file", other)
    assert r.returncode == 1 and "does not match the SUPublicEDKey" in r.stderr
    assert fake.calls() == []  # a key file is read, no Sparkle tool is run for it


@needs_bash
def test_check_app_stops_on_a_bad_feed_or_key(tmp_path):
    from test_apple_signing import Env, make_app, PUBKEY

    env = Env(tmp_path)
    fake = FakeSparkle(tmp_path, pubkey=PUBKEY)
    key = tmp_path / "k.b64"
    key.write_text("invented\n")
    app = make_app(tmp_path / "a", pubkey=PUBKEY)
    for feed in ("http://updates.example.com/appcast.xml", "", "file:///tmp/appcast.xml", "ftp://example.com/a.xml", "https://"):
        info = app / "Contents/Info.plist"
        data = plistlib.loads(info.read_bytes())
        data["SUFeedURL"] = feed
        info.write_bytes(plistlib.dumps(data))
        r = check_app_run(env, app, fake, "--plist-only")
        assert r.returncode == 1 and "https feed address" in r.stderr, feed
    for pubkey in ("", "!!!", "c2hvcnQ=", base64.b64encode(bytes(33)).decode()):
        app = make_app(tmp_path / "b", pubkey=pubkey)
        r = check_app_run(env, app, fake, "--plist-only")
        assert r.returncode == 1 and "32 bytes of base64" in r.stderr, pubkey
    # a good one passes the plist-only check, which never looks at a key
    good = make_app(tmp_path / "c", pubkey=PUBKEY)
    assert check_app_run(env, good, fake, "--plist-only").returncode == 0 and fake.calls() == []


@needs_bash
def test_check_app_reads_the_keychain_key_through_the_midstory_account(tmp_path):
    from test_apple_signing import Env, make_app, PUBKEY

    env = Env(tmp_path)
    app = make_app(tmp_path / "a", pubkey=PUBKEY)
    fake = FakeSparkle(tmp_path, pubkey=PUBKEY)
    r = check_app_run(env, app, fake)
    assert r.returncode == 0, r.stderr
    assert fake.calls() == ["generate_keys --account midstory -p"]
    (tmp_path / "x").mkdir()
    other = FakeSparkle(tmp_path / "x", pubkey=base64.b64encode(bytes(32)).decode())
    r = check_app_run(env, app, other)
    assert r.returncode == 1 and "does not match" in r.stderr
    (tmp_path / "y").mkdir()
    none = FakeSparkle(tmp_path / "y", pubkey="none")
    r = check_app_run(env, app, none)
    assert r.returncode == 1 and "no Sparkle key for the account midstory" in r.stderr
    # a generate_keys that is not the pinned one is never run
    (fake.bin / "generate_keys").write_text(FAKE_KEYS + "# planted\n")
    fake.log.unlink()
    r = check_app_run(env, app, fake)
    assert r.returncode == 1 and "not the pinned Sparkle generate_keys" in r.stderr and fake.calls() == []


@needs_bash
@needs_openssl
def test_release_stops_before_signing_when_the_key_does_not_match_the_app(tmp_path):
    from test_apple_signing import Env, fake_build, ready

    env = Env(tmp_path)
    ready(env)
    key, other = make_key(tmp_path / "k.b64"), make_key(tmp_path / "other.b64")
    fake = FakeSparkle(tmp_path)
    r = env.run("release-mac.sh", "--out", tmp_path / "out", "--appcast", tmp_path / "feed", "--ed-key-file", other,
                extra_env={**fake.env, "MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pub_of(key)))})
    assert r.returncode == 1 and "does not match the SUPublicEDKey" in r.stderr
    assert not any(c.startswith(("codesign", "xcrun", "ditto")) and not c.startswith("xcrun notarytool history") for c in env.calls())
    assert not (tmp_path / "feed").exists()
    # the right key goes through the whole release with the fake tools
    r = env.run("release-mac.sh", "--out", tmp_path / "out", "--appcast", tmp_path / "feed", "--ed-key-file", key,
                extra_env={**fake.env, "MIDSTORY_RELEASE_BUILD": str(fake_build(env, pubkey=pub_of(key)))})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "matches the signing key" in r.stdout and "7. Appcast" in r.stdout
    assert fake.calls() and all(" --account midstory " in c for c in fake.calls())


def test_the_release_docs_name_the_midstory_key_account_and_the_backup():
    text = (ROOT / "docs" / "releasing.md").read_text()
    assert "generate_keys --account midstory" in text and "-x" in text


def test_the_updater_takes_its_feed_address_only_from_the_app():
    text = (APPLE / "Mac" / "Updater.swift").read_text()
    assert "SPUUpdaterDelegate" in text and "feedURLString(for updater: SPUUpdater)" in text
    assert "settings.feedURLString" in text  # the decision lives in MidstoryKit (UpdateSettings), tested in UpdateTests.swift
    # the stored value is cleared before the updater starts
    assert text.index("clearFeedURLFromUserDefaults") < text.index("startUpdater()")
    assert "startingUpdater: false" in text and "updaterDelegate: feedAddress" in text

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
                extra_env={"MIDSTORY_RELEASE_BUILD": str(fake_build(env)), "MIDSTORY_SPARKLE_BIN": str(sparkle_bin())})
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.index("Record:") < r.stdout.index("7. Appcast")  # after the final zip
    item = ET.parse(feed / "appcast.xml").getroot().find("channel/item")
    sig = item.find("enclosure").get("{%s}edSignature" % NS["sparkle"])
    assert item.find("enclosure").get("url") == "Midstory-0.1.0.zip"
    assert (feed / "Midstory-0.1.0.zip").read_bytes() == (out / "Midstory-0.1.0.zip").read_bytes()
    assert verify([feed / "Midstory-0.1.0.zip", sig], key).returncode == 0
    assert verify([feed / "appcast.xml"], key).returncode == 0

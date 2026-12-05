"""The files the iPhone app needs for TestFlight: privacy manifests, Info.plists, export options and the upload script.

Plain Python, no Xcode. Nothing here runs the script or touches an Apple account.
"""

import plistlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APPLE = ROOT / "apps" / "apple"
MANIFESTS = [APPLE / "iOS" / "App" / "PrivacyInfo.xcprivacy", APPLE / "Watch" / "App" / "PrivacyInfo.xcprivacy"]
INFO_PLISTS = [APPLE / "iOS" / "Info.plist", APPLE / "Watch" / "Info.plist"]
EXPORT = APPLE / "scripts" / "ExportOptions-iphone.plist"
SCRIPT = APPLE / "scripts" / "upload-iphone.sh"


def load(path: Path) -> dict:
    with path.open("rb") as f:
        return plistlib.load(f)


@pytest.mark.parametrize("path", MANIFESTS, ids=lambda p: p.parts[-3])
def test_privacy_manifest_has_the_four_keys_and_no_tracking(path):
    data = load(path)
    assert {"NSPrivacyTracking", "NSPrivacyTrackingDomains", "NSPrivacyCollectedDataTypes", "NSPrivacyAccessedAPITypes"} <= set(data)
    assert data["NSPrivacyTracking"] is False
    assert data["NSPrivacyTrackingDomains"] == []
    assert data["NSPrivacyCollectedDataTypes"] == []
    for entry in data["NSPrivacyAccessedAPITypes"]:
        assert entry["NSPrivacyAccessedAPIType"].startswith("NSPrivacyAccessedAPICategory")
        assert entry["NSPrivacyAccessedAPITypeReasons"], "every declared API needs a reason code"


@pytest.mark.parametrize("path", INFO_PLISTS, ids=lambda p: p.parts[-2])
def test_info_plist_parses_and_declares_exempt_encryption(path):
    data = load(path)
    assert data["ITSAppUsesNonExemptEncryption"] is False


def test_the_watch_info_plist_names_its_companion():
    assert load(APPLE / "Watch" / "Info.plist")["WKCompanionAppBundleIdentifier"] == "org.midstory.Midstory.iphone"


def test_export_options_name_no_team_and_use_app_store_connect():
    data = load(EXPORT)
    assert data["method"] == "app-store-connect"
    assert data["signingStyle"] == "automatic"
    assert "teamID" not in data
    assert data["destination"] == "export", "the committed options never upload; the script switches it for --upload"
    assert not re.search(rb"\b[A-Z0-9]{10}\b", EXPORT.read_bytes().replace(b"app-store-connect", b"")), "no team-like value"


def test_the_upload_script_does_not_upload_by_default():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "upload=0" in text
    assert re.search(r"^dry=0; upload=0;", text, flags=re.M)
    assert re.search(r"--upload\) upload=1;", text)
    assert text.count("upload=1") == 1, "only the --upload flag turns the upload on"
    assert 'dest="export"; [ "$upload" -eq 0 ] ||' in text


def test_the_upload_script_refuses_a_dirty_tree_and_mismatched_versions():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "status --porcelain" in text
    assert "more than one MARKETING_VERSION" in text and "more than one CURRENT_PROJECT_VERSION" in text
    assert "bash" in text.splitlines()[0]


def test_every_target_carries_one_version_and_build():
    pbx = (APPLE / "Midstory.xcodeproj" / "project.pbxproj").read_text(encoding="utf-8")
    versions = set(re.findall(r"MARKETING_VERSION = ([^;\s]+);", pbx))
    builds = set(re.findall(r"CURRENT_PROJECT_VERSION = ([^;\s]+);", pbx))
    assert len(versions) == 1 and len(builds) == 1, (versions, builds)

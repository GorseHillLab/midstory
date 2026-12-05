"""The apps' icon: tools/app_icon.py draws it, and the committed icon files are exactly what it draws."""

import importlib.util
import json
import re
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APPLE = ROOT / "apps" / "apple"
TOOL = ROOT / "tools" / "app_icon.py"
SETS = {"iOS/App": "ios", "Watch/App": "watchos", "Mac": "mac"}


def load_tool():
    spec = importlib.util.spec_from_file_location("app_icon_under_test", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def png_header(path):
    """(width, height, colour type) from a PNG's IHDR chunk."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR", path
    width, height, _depth, colour = struct.unpack(">IIBB", data[16:26])
    return width, height, colour


def icon_set(folder):
    return APPLE / folder / "Assets.xcassets" / "AppIcon.appiconset"


def test_the_committed_icons_are_what_the_tool_draws(tmp_path):
    load_tool().main(["--out", str(tmp_path)])
    for folder in SETS:
        drawn = tmp_path / folder / "Assets.xcassets"
        committed = APPLE / folder / "Assets.xcassets"
        drawn_files = sorted(p.relative_to(drawn) for p in drawn.rglob("*") if p.is_file())
        committed_files = sorted(p.relative_to(committed) for p in committed.rglob("*") if p.is_file())
        assert drawn_files == committed_files, f"{folder}: run uv run python tools/app_icon.py"
        for rel in drawn_files:
            assert (drawn / rel).read_bytes() == (committed / rel).read_bytes(), \
                f"{folder}/{rel} differs from what tools/app_icon.py draws; run it again"


@pytest.mark.parametrize("folder", ["iOS/App", "Watch/App"])
def test_phone_and_watch_icons_are_opaque_1024_squares(folder):
    contents = json.loads((icon_set(folder) / "Contents.json").read_text())
    [image] = contents["images"]
    assert image["platform"] == SETS[folder] and image["size"] == "1024x1024"
    # Apple refuses an App Store icon with an alpha channel: colour type 2 is RGB without one
    assert png_header(icon_set(folder) / image["filename"]) == (1024, 1024, 2)


def test_the_mac_icon_has_every_size_the_mac_asks_for():
    contents = json.loads((icon_set("Mac") / "Contents.json").read_text())
    slots = {(i["size"], i["scale"]) for i in contents["images"]}
    assert slots == {("%dx%d" % (s, s), k) for s in (16, 32, 128, 256, 512) for k in ("1x", "2x")}
    for image in contents["images"]:
        points = int(image["size"].split("x")[0])
        pixels = points * int(image["scale"][0])
        assert image["idiom"] == "mac"
        assert png_header(icon_set("Mac") / image["filename"]) == (pixels, pixels, 6)  # RGBA: rounded, with a clear margin


def test_every_app_target_uses_the_icon():
    project = (APPLE / "Midstory.xcodeproj" / "project.pbxproj").read_text()
    configs = re.findall(r"isa = XCBuildConfiguration;.*?name = (?:Debug|Release);", project, flags=re.S)
    apps = [c for c in configs if "INFOPLIST_FILE" in c]
    assert len(apps) == 6  # the Mac, iPhone and Watch apps, Debug and Release each
    for config in apps:
        assert "ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;" in config

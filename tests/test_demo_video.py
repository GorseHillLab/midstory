"""tools/demo_video.py: the storyboard walks on invented data through the page's own form posts, pages that show a path or a
name from this computer are refused, the ffmpeg command is built right, and (with a Chrome) one scene really renders.

Headless and fast. The only sockets are the test Lookout's own 127.0.0.1 port. The full video is never rendered here.
"""

import importlib.util
import os
import re
import socket
import stat
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from midstory import asks

SPEC = importlib.util.spec_from_file_location("demo_video", Path(__file__).resolve().parent.parent / "tools" / "demo_video.py")
dv = importlib.util.module_from_spec(SPEC)
sys.modules["demo_video"] = dv  # dataclasses look their module up by name
SPEC.loader.exec_module(dv)


# ---------------------------------------------------------------- the storyboard as data

def test_storyboard_is_well_formed():
    ids = [s.id for s in dv.STORYBOARD]
    assert len(ids) == len(set(ids))
    assert dv.STORYBOARD[0].card is not None and dv.STORYBOARD[-1].card is not None  # a title card and a closing card
    made = set()
    for scene in dv.STORYBOARD:
        for step in scene.steps:
            if isinstance(step, dv.Run):
                made.add(step.key)
            if isinstance(step, dv.Open):
                for key in ("meeting", "brief"):
                    if "{%s}" % key in step.url:
                        assert key in made, f"{scene.id} opens a card before its job ran"
        assert scene.caption.strip()


def test_durations_follow_caption_length():
    short = dv.Scene("a", "Two words.")
    long = dv.Scene("b", " ".join(["word"] * 60))
    assert dv.scene_seconds(short) == dv.MIN_SECONDS
    assert dv.scene_seconds(long) == pytest.approx(60 / dv.WORDS_PER_SECOND)
    assert dv.scene_seconds(dv.Scene("c", "Two words.", hold=2)) == dv.MIN_SECONDS + 2


def test_video_is_about_three_minutes():
    low, high = dv.TOTAL_RANGE
    assert low <= dv.video_seconds() <= high


# ---------------------------------------------------------------- walking it on a test Lookout, through the page's forms

def test_storyboard_walks_through_the_pages_forms(tmp_path, monkeypatch):
    vias = []
    real_answer = asks.answer

    def recording(*args, **kwargs):
        vias.append(kwargs.get("via"))
        return real_answer(*args, **kwargs)

    monkeypatch.setattr(asks, "answer", recording)
    with dv.Rig(tmp_path) as rig:
        driver = dv.HttpDriver(rig.base)
        driver.pair(rig.pair_url())
        before = rig.snapshot()
        seen = {}
        for scene in dv.STORYBOARD:
            if scene.card is not None:
                continue
            page = dv.walk_scene(scene, rig, driver)
            assert "Midstory" in page, scene.id  # every scene's page loaded
            seen[scene.id] = (page, rig.snapshot())
        # the first yes changed the notes, and the page then lists the new meeting notes in the daily note
        assert seen["yes-pressed"][1] != before
        assert "Budget review" in seen["note"][0]
        assert seen["note"][1] != before
        assert "Morning brief" in seen["brief-note"][0] or "Brief" in seen["brief-note"][0]
        assert seen["brief-pressed"][1] != seen["yes-pressed"][1]
        # the undo through the page puts the notes back exactly as they were
        assert seen["undo-pressed"][1] == before
        assert seen["note-back"][1] == before
        assert "Undone." in seen["undo-pressed"][0]
        # every change is stamped with the demo's clock (08:30 onwards), so the Changes page agrees with its own title bar
        changed = re.findall(r"Changed (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", seen["changes"][0])
        assert changed and all(c.startswith("2026-12-02 08:") for c in changed), changed
    # and the real clock is back once the rig is gone
    from midstory.storage import files as storage_files
    assert storage_files.FileStorage.__init__.__qualname__ == "FileStorage.__init__"
    # the module approvals at setup are the demo's own (as `midstory demo` does them); both cards were answered through the
    # Lookout's form post, none behind its back
    assert [v for v in vias if v != "demo"] == ["lookout", "lookout"]


def test_a_press_with_no_such_button_fails_loudly(tmp_path):
    with dv.Rig(tmp_path) as rig:
        driver = dv.HttpDriver(rig.base)
        driver.pair(rig.pair_url())
        driver.open("/today")
        with pytest.raises(RuntimeError, match="no form"):
            driver.press(dv.Press(r"/asks/[^/]+/answer$", "option", "yes"))


# ---------------------------------------------------------------- the leak check

@pytest.fixture
def names(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "pat-laptop.example")
    monkeypatch.setattr(dv.getpass, "getuser", lambda: "patexample")


S = "/"  # the paths are put together here so this file itself holds no path-like text for the leak scanner to flag
USERS, HOME, TAIL = f"{S}Users{S}pat", f"{S}home{S}pat", "box.tail1234." + "ts.net"


@pytest.mark.parametrize("bad", [
    USERS + "/notes", HOME + "/notes", "/var/folders/ab/cd", "/private/var/x", "/tmp/midstory-demo", TAIL,
    "PAT-LAPTOP.example", "pat-laptop", "PatExample", "signed in as patexample.",
])
def test_leak_check_refuses_each_forbidden_string(bad, names):
    with pytest.raises(dv.LeakError):
        dv.check_page(f"<p>some text {bad} more text</p>", "scene x")


def test_leak_check_passes_a_clean_page(names):
    dv.check_page("<p>Pat Example, Sam Sample and Example Corp meet in Room 2 about the Notes/ folder.</p>")


def test_leak_check_matches_names_as_whole_words(names):
    dv.check_page("<p>patexamples and apatexample are other words</p>")


def test_the_stage_pages_are_clean(names):
    for n, scene in enumerate(dv.STORYBOARD, 1):
        dv.check_page(dv.stage_html(scene, n, len(dv.STORYBOARD), None if scene.card else "phone.png", dark=bool(n % 2)))


def test_a_scene_whose_page_leaks_stops_the_walk(tmp_path, names):
    class Leaky(dv.HttpDriver):
        def html(self):
            return f"<p>{USERS}/notes</p>"

    with dv.Rig(tmp_path) as rig:
        driver = Leaky(rig.base)
        driver.pair(rig.pair_url())
        with pytest.raises(dv.LeakError):
            dv.walk_scene(dv.STORYBOARD[1], rig, driver, tmp_path / "never.png")
        assert not (tmp_path / "never.png").exists()  # checked before the screenshot


# ---------------------------------------------------------------- the ffmpeg command

def test_ffmpeg_command_matches_the_storyboard(tmp_path):
    record = tmp_path / "argv.txt"
    shim = tmp_path / "ffmpeg"
    shim.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > "{record}"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    frames = [tmp_path / f"{n:02d}-{s.id}.png" for n, s in enumerate(dv.STORYBOARD, 1)]
    durations = [dv.scene_seconds(s) for s in dv.STORYBOARD]
    out = tmp_path / "midstory-demo.mp4"
    cmd = dv.ffmpeg_command(str(shim), frames, durations, out)
    assert subprocess.run(cmd, check=False).returncode == 0
    argv = record.read_text().splitlines()
    inputs = [argv[i + 1] for i, a in enumerate(argv) if a == "-i"]
    assert inputs == [str(f) for f in frames]  # the storyboard's order
    lengths = [float(argv[i + 1]) for i, a in enumerate(argv) if a == "-t"]
    assert lengths == pytest.approx([d + dv.FADE for d in durations], abs=0.001)  # each still is held for its time and its fade
    graph = argv[argv.index("-filter_complex") + 1]
    offsets = [float(part.split("offset=")[1].split("[")[0]) for part in graph.split(";") if "xfade" in part]
    expected, total = [], 0.0
    for d in durations[:-1]:
        total += d
        expected.append(total)
    assert offsets == pytest.approx(expected, abs=0.01)  # each fade starts where its scene's time ends
    assert f"duration={dv.FADE}" in graph and f"fps={dv.FPS}" in graph
    assert argv[argv.index("-c:v") + 1] == "libx264" and argv[argv.index("-pix_fmt") + 1] == "yuv420p"
    assert argv[argv.index("-r") + 1] == "30" and argv[-1] == str(out)


def test_ffmpeg_command_needs_matching_lists():
    with pytest.raises(ValueError):
        dv.ffmpeg_command("ffmpeg", [Path("a.png")], [4.0, 5.0], Path("o.mp4"))


def test_make_video_says_so_when_a_program_is_missing(tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(dv, "find_chrome", lambda given=None: None)
    assert dv.make_video(tmp_path, dark=False, frames_only=True, chrome_exe=None, ffmpeg_exe=None, say=lines.append) == 1
    assert "Chrome" in lines[0]
    monkeypatch.setattr(dv, "find_chrome", lambda given=None: "/bin/true")
    monkeypatch.setattr(dv, "find_ffmpeg", lambda given=None: None)
    assert dv.make_video(tmp_path, dark=False, frames_only=False, chrome_exe=None, ffmpeg_exe=None, say=lines.append) == 1
    assert "ffmpeg" in lines[-1]


# ---------------------------------------------------------------- a real Chrome renders one scene

def _png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def test_chrome_renders_a_scene_and_presses_the_button(tmp_path):
    exe = dv.find_chrome()
    if not exe:
        pytest.skip("no Chrome or Chromium installed")
    work = tmp_path / "work"
    work.mkdir()
    by_id = {s.id: s for s in dv.STORYBOARD}
    with dv.Rig(tmp_path / "rig" if (tmp_path / "rig").mkdir() is None else None) as rig:
        try:
            chrome = dv.Chrome(exe, tmp_path / "profile")
        except RuntimeError:
            pytest.skip("this Chrome would not start headless here")
        with chrome:
            driver = dv.ChromeDriver(chrome, rig.base)
            driver.pair(rig.pair_url())
            before = rig.snapshot()
            phone = work / "phone.png"
            dv.walk_scene(by_id["today"], rig, driver, phone)
            assert _png_size(phone) == (dv.PHONE[0] * dv.SCALE, dv.PHONE[1] * dv.SCALE)
            page = work / "stage.html"
            page.write_text(dv.stage_html(by_id["today"], 2, 16, phone.name, dark=False, fonts=dv._font_css()), encoding="utf-8")
            stage = work / "stage.png"
            dv.StageRenderer(chrome).render(page, stage)
            assert _png_size(stage) == dv.STAGE
            for name in ("waiting", "diff", "yes", "yes-pressed"):  # the real button, pressed in the real page
                dv.walk_scene(by_id[name], rig, driver, work / f"{name}.png")
            assert rig.snapshot() != before


# ---------------------------------------------------------------- the README stills (--stills), offline

def test_stills_plan_points_at_real_page_scenes():
    plan = dv.stills_plan()
    by_id = {s.id: s for s in dv.STORYBOARD}
    names = [st.name for group in plan.values() for st in group]
    assert len(names) == len(set(names)) == len(dv.STILLS)
    assert sum(1 for st in dv.STILLS if not st.desktop) >= 3 and sum(1 for st in dv.STILLS if st.desktop) >= 1
    for scene_id in plan:
        assert by_id[scene_id].card is None
    assert not any("setup" in (st.path + st.scene).lower() for st in dv.STILLS)  # Setup pages show paths
    desktop = next(st for st in dv.STILLS if st.desktop)
    assert not desktop.view.open_details  # the list of changes stays closed, so File them and Not these show in 800 pixels


def test_the_stage_uses_the_organizer_colours_and_nothing_of_the_console():
    for palette in (dv.LIGHT, dv.DARK):
        assert set(palette) == {"bg", "ink", "muted", "strip"}
    assert dv.LIGHT["bg"] == "#C7CDBE" and dv.DARK["bg"] == "#151A14"  # Classic's and Night's screen
    scene = next(s for s in dv.STORYBOARD if s.card is None)
    for dark in (False, True):
        page = dv.stage_html(scene, 2, 16, "phone.png", dark=dark).lower()
        assert "#0000aa" not in page and "#000;" not in page and "#fff;" not in page


@pytest.mark.parametrize("bad", [
    dv.Still("x", "title"),                          # a card has no page
    dv.Still("x", "no-such-scene"),
    dv.Still("Bad Name", "today"),
    dv.Still("x", "today", desktop=True),            # a desktop still needs a path
])
def test_stills_plan_refuses_a_bad_still(bad):
    with pytest.raises(ValueError):
        dv.stills_plan((bad,))


def test_stills_plan_refuses_a_repeated_name():
    with pytest.raises(ValueError):
        dv.stills_plan((dv.Still("x", "today"), dv.Still("x", "diff")))


def test_stills_option_runs_make_stills_and_never_the_video(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dv, "make_stills", lambda out, **kw: calls.append((out, kw)) or 0)
    monkeypatch.setattr(dv, "make_video", lambda *a, **k: pytest.fail("no video with --stills"))
    assert dv.main(["--stills", str(tmp_path / "pics"), "--dark", "--chrome", "/x/chrome"]) == 0
    assert calls == [((tmp_path / "pics").resolve(), {"dark": True, "chrome_exe": "/x/chrome"})]


def test_make_stills_says_so_when_chrome_is_missing(tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(dv, "find_chrome", lambda given=None: None)
    assert dv.make_stills(tmp_path, dark=False, chrome_exe=None, say=lines.append) == 1
    assert "Chrome" in lines[0] and not list(tmp_path.iterdir())


def test_shrink_png_leaves_a_small_file_and_needs_sips_for_a_big_one(tmp_path):
    small = tmp_path / "a.png"
    small.write_bytes(b"x" * 100)
    dv.shrink_png(small, limit=1000, sips="/nonexistent")
    assert small.read_bytes() == b"x" * 100
    big = tmp_path / "b.png"
    big.write_bytes(b"x" * 5000)
    with pytest.raises(RuntimeError, match="sips"):
        dv.shrink_png(big, limit=1000, sips="")

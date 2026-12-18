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


# ---------------------------------------------------------------- the new storyboard and its voice lines

LINES = {
    "title": "Midstory is a chief of staff for your notes. It reads your meetings and your day, proposes changes, and waits for your yes.",
    "privacy": "It's built for privacy. Midstory runs on your own computer. There's no Midstory cloud and no account. Each job sends the AI only the kinds of data you've allowed, and your meetings can be transcribed right on your machine. The aim is to move as much of the AI onto your computer as possible, with a local-model option next on the roadmap. Everything in this demo is invented, and nothing in it leaves this computer.",
    "mac-waiting": "This is Midstory's desktop app. This morning, a job read yesterday's two meeting transcripts, and now two things are waiting for you.",
    "waiting": "The same questions reach your phone. The first one: file seven changes from those meetings. Two new meeting notes, a line in today's note, and four additions to people's pages.",
    "diff": "Before you answer, you see exactly what would be written, line by line. A job can never change your notes by itself. It can only ask.",
    "yes": "You decide with one tap. File them applies the changes. Not these leaves your notes exactly as they are.",
    "yes-pressed": "That tap goes to Midstory's one guarded writer. It makes the change, and keeps what it needs to put things back.",
    "note": "Here's today's note. It now links the two new meeting notes, and the people's pages were updated too.",
    "brief": "A second job, the morning brief, looks at the day ahead and offers a short summary for today's note.",
    "brief-yes": "Same kind of card, same buttons. Nothing happens until you press one.",
    "brief-pressed": "Yes again. Two jobs, two changes, both made with your say-so.",
    "brief-note": "And there's the brief in today's note: the day's events, what's due, and what's overdue.",
    "mac-after": "Back on the desktop, your answers are already there. One thing is left: a heads-up that the Q3 numbers are due Friday. It needs no answer, just a glance.",
    "changes": "The Changes page lists everything Midstory has written, newest first, each with its own Undo button.",
    "undo": "Changed your mind? Undo is one tap too.",
    "undo-pressed": "Both changes undone, newest first.",
    "note-back": "Today's note is back exactly as it was, byte for byte. Nothing lost, nothing left behind.",
    "closing": "Midstory is open source. To try this same demo yourself, run one command: midstory demo.",
}


def test_the_storyboard_has_the_agreed_scenes_and_lines():
    assert [s.id for s in dv.STORYBOARD] == list(LINES)  # in this order; `today` is gone
    for scene in dv.STORYBOARD:
        assert scene.caption == LINES[scene.id], scene.id
    assert [s.id for s in dv.STORYBOARD if s.mac] == ["mac-waiting", "mac-after"]
    assert all(not s.mac for s in dv.STORYBOARD if s.card)
    assert all(s.shows for s in dv.STORYBOARD)  # the recorder tells the reader what is on screen


def test_a_rig_that_fails_to_start_puts_the_real_clock_back(tmp_path, monkeypatch):
    from midstory.cli import setup as setup_cli
    from midstory.storage import files as storage_files

    real_init = storage_files.FileStorage.__init__

    def boom(*args, **kwargs):
        raise RuntimeError("the demo could not start")

    monkeypatch.setattr(setup_cli, "DemoEnv", boom)
    with pytest.raises(RuntimeError, match="could not start"):
        with dv.Rig(tmp_path):
            pass
    assert storage_files.FileStorage.__init__ is real_init  # the frozen demo clock must not leak into the rest of the test run


def test_the_mac_after_line_matches_the_page(tmp_path):
    with dv.Rig(tmp_path) as rig:
        driver = dv.HttpDriver(rig.base)
        driver.pair(rig.pair_url())
        pages = {}
        for scene in dv.STORYBOARD:
            if scene.card is None:
                pages[scene.id] = dv.walk_scene(scene, rig, driver)
            if scene.id == "mac-after":
                break
        page = pages["mac-after"]
        assert "Q3 numbers due Friday" in page and "Dismiss" in page and "waiting on you" in page
        assert "Q3 numbers due Friday" in pages["mac-waiting"]  # two things waiting at the start: the meeting question and this one
        assert "Waiting" in pages["mac-waiting"] and "1 waiting on you" in page


# ---------------------------------------------------------------- the Mac app's drawn window

def test_mac_window_has_the_apps_parts_and_nothing_else():
    html = dv.mac_window_html("page.png")
    assert html.count("<i></i>") == 3  # the three window buttons, plain circles
    assert ">Midstory<" in html and "Pair a phone&hellip;" in html and 'src="page.png"' in html
    low = html.lower()
    for absent in ("menu bar", "dock", "<svg", "sf symbol", "banner"):
        assert absent not in low


@pytest.mark.parametrize("dark", [False, True])
def test_mac_stage_is_a_drawn_window_beside_the_caption(dark, names):
    scene = next(s for s in dv.STORYBOARD if s.mac)
    page = dv.stage_html(scene, 2, 17, "mac.png", dark=dark)
    palette = dv.DARK if dark else dv.LIGHT
    assert 'class="macwin"' in page and 'class="phone"' not in page
    assert scene.caption.replace("'", "&#x27;") in page or "Midstory app" in page
    assert palette["bg"] in page and "border-radius:16px" in page and "box-shadow" in page
    assert "2 / 17" in page  # the header and counter stay
    # the window and the caption column fit on the 1920 by 1080 stage with room to spare
    w, h = dv.MAC_WINDOW
    assert dv.MAC_LEFT + w + 60 < dv.STAGE[0] - 400 and dv.MAC_TOP + dv.MAC_BAR + h < dv.STAGE[1]
    assert dv.MAC_WINDOW == (round(dv.DESKTOP[0] * 0.85), round(dv.DESKTOP[1] * 0.85))
    dv.check_page(page.replace(scene.caption, ""), "mac stage")  # nothing a page check would refuse (the caption says "a Mac")
    assert "/Users/" not in page


class _Recording(dv.HttpDriver):
    def __init__(self, base):
        super().__init__(base)
        self.sizes = []

    def set_viewport(self, w, h, scale):
        self.sizes.append((w, h, scale))


def test_mac_scenes_use_desktop_width_and_the_rest_phone_width(tmp_path):
    with dv.Rig(tmp_path) as rig:
        driver = _Recording(rig.base)
        driver.pair(rig.pair_url())
        for scene in dv.STORYBOARD[:4]:  # title, privacy (cards), mac-waiting, waiting
            if scene.card is None:
                dv.walk_scene(scene, rig, driver)
        assert driver.sizes == [(*dv.DESKTOP, 2), (*dv.PHONE, dv.SCALE)]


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
    monkeypatch.setattr(dv, "mac_names", lambda: ["Pats-Example-Book", "Pat's Example Book"])


S = "/"  # the paths are put together here so this file itself holds no path-like text for the leak scanner to flag
USERS, HOME, TAIL = f"{S}Users{S}pat", f"{S}home{S}pat", "box.tail1234." + "ts.net"


@pytest.mark.parametrize("bad", [
    USERS + "/notes", HOME + "/notes", "/var/folders/ab/cd", "/private/var/x", "/tmp/midstory-demo", TAIL,
    "PAT-LAPTOP.example", "pat-laptop", "PatExample", "signed in as patexample.", "pats-example-book",
    "on Pat's Example Book today",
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


def test_a_mac_scene_page_that_leaks_stops_the_walk(tmp_path, names):
    class Leaky(dv.HttpDriver):
        def html(self):
            return f"<p>{USERS}/notes</p>"

    with dv.Rig(tmp_path) as rig:
        driver = Leaky(rig.base)
        driver.pair(rig.pair_url())
        mac = next(s for s in dv.STORYBOARD if s.mac)
        with pytest.raises(dv.LeakError):
            dv.walk_scene(mac, rig, driver, tmp_path / "never.png")
        assert not (tmp_path / "never.png").exists()


def test_a_scene_whose_page_leaks_stops_the_walk(tmp_path, names):
    class Leaky(dv.HttpDriver):
        def html(self):
            return f"<p>{USERS}/notes</p>"

    with dv.Rig(tmp_path) as rig:
        driver = Leaky(rig.base)
        driver.pair(rig.pair_url())
        with pytest.raises(dv.LeakError):
            dv.walk_scene(next(s for s in dv.STORYBOARD if s.id == "note"), rig, driver, tmp_path / "never.png")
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
            dv.walk_scene(by_id["mac-waiting"], rig, driver, phone)
            assert _png_size(phone) == (dv.DESKTOP[0] * 2, dv.DESKTOP[1] * 2)  # a Mac scene is the page at desktop width
            page = work / "stage.html"
            page.write_text(dv.stage_html(by_id["mac-waiting"], 2, 17, phone.name, dark=False, fonts=dv._font_css()), encoding="utf-8")
            stage = work / "stage.png"
            dv.StageRenderer(chrome).render(page, stage)
            assert _png_size(stage) == dv.STAGE
            for name in ("waiting", "diff", "yes", "yes-pressed"):  # the real button, pressed in the real page
                dv.walk_scene(by_id[name], rig, driver, work / f"{name}.png")
            assert _png_size(work / "waiting.png") == (dv.PHONE[0] * dv.SCALE, dv.PHONE[1] * dv.SCALE)  # and back to phone size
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
    for st in dv.STILLS:  # the Setup page names the temporary demo home: only a still that scrolls it away and says so may show it
        if "setup" in (st.path + st.scene).lower():
            assert st.allow_home and st.view.scroll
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
    dv.Still("Bad Name", "waiting"),
    dv.Still("x", "waiting", desktop=True),            # a desktop still needs a path
    dv.Still("x", "waiting", first_run=True),          # the first-run page is a desktop still
])
def test_stills_plan_refuses_a_bad_still(bad):
    with pytest.raises(ValueError):
        dv.stills_plan((bad,))


def test_stills_plan_refuses_a_repeated_name():
    with pytest.raises(ValueError):
        dv.stills_plan((dv.Still("x", "waiting"), dv.Still("x", "diff")))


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


# ---------------------------------------------------------------- narration: timing, clips, the audio in the ffmpeg command

def test_timing_with_and_without_a_clip():
    scene = dv.Scene("a", " ".join(["word"] * 30), hold=2)
    assert dv.scene_seconds(scene) == pytest.approx(10 + 2)  # the silent rule: words / 3, plus the hold
    assert dv.scene_seconds(scene, 7.0) == pytest.approx(dv.LEAD + 7.0 + dv.TAIL + 2 * dv.NARRATED_HOLD)  # lead, clip, tail, part of the hold
    assert dv.LEAD >= dv.FADE  # speech starts after the cross-fade in
    assert dv.scene_durations(dv.STORYBOARD) == [dv.scene_seconds(s) for s in dv.STORYBOARD]
    clips = {s.id: 5.0 for s in dv.STORYBOARD}
    assert dv.video_seconds(dv.STORYBOARD, clips) == pytest.approx(
        sum(dv.LEAD + 5.0 + dv.TAIL + s.hold * dv.NARRATED_HOLD for s in dv.STORYBOARD) + dv.FADE)


def test_scene_starts_are_the_running_sum():
    assert dv.scene_starts([4.0, 6.5, 3.0]) == [0.0, 4.0, 10.5]


def _graph(argv):
    return argv[argv.index("-filter_complex") + 1]


def _shim(tmp_path):
    record = tmp_path / "argv.txt"
    shim = tmp_path / "ffmpeg"
    shim.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > "{record}"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    return shim, record


def test_audio_is_placed_at_the_same_offsets_as_the_fades(tmp_path):
    shim, record = _shim(tmp_path)
    frames = [tmp_path / f"{s.id}.png" for s in dv.STORYBOARD]
    clips = [tmp_path / f"{s.id}.wav" for s in dv.STORYBOARD]
    durations = dv.scene_durations(dv.STORYBOARD, {s.id: 3.0 + n for n, s in enumerate(dv.STORYBOARD)})
    cmd = dv.ffmpeg_command(str(shim), frames, durations, tmp_path / "o.mp4", clips=clips)
    assert subprocess.run(cmd, check=False).returncode == 0
    argv = record.read_text().splitlines()
    inputs = [argv[i + 1] for i, a in enumerate(argv) if a == "-i"]
    assert inputs == [str(f) for f in frames] + [str(c) for c in clips]
    graph = _graph(argv)
    fades = [float(p.split("offset=")[1].split("[")[0]) for p in graph.split(";") if "xfade" in p]
    delays = {}
    for part in graph.split(";"):
        if "adelay=" in part:
            delays[int(part.split(":a]")[0].lstrip("["))] = int(part.split("adelay=")[1].split(":")[0])
    n = len(frames)
    assert sorted(delays) == list(range(n, 2 * n))  # one delayed input for each clip
    starts = dv.scene_starts(durations)
    assert fades == pytest.approx(starts[1:], abs=0.001)  # the fades and the audio both come from scene_starts
    for k in range(n):
        assert delays[n + k] / 1000 == pytest.approx(starts[k] + dv.LEAD - dv.KEEP_ROOM, abs=0.001)  # the clip's own 0.1 s of room comes first
    assert delays[n] == round((dv.LEAD - dv.KEEP_ROOM) * 1000)  # so the first word lands LEAD after the first frame


def test_the_audio_part_of_the_command(tmp_path):
    frames = [tmp_path / "a.png", tmp_path / "b.png"]
    clips = [tmp_path / "a.wav", tmp_path / "b.wav"]
    cmd = dv.ffmpeg_command("ffmpeg", frames, [5.0, 6.0], tmp_path / "o.mp4", clips=clips)
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"  # no input's tags reach the video
    graph = _graph(cmd)
    assert "amix=inputs=2:normalize=0" in graph and "highpass=f=80" in graph and "loudnorm=I=-16" in graph
    assert cmd[cmd.index("-c:a") + 1] == "aac" and cmd[cmd.index("-ar") + 1] == "48000"
    assert "[aout]" in cmd and cmd[cmd.index("-map") + 1] == "[x1]"
    total = 5.0 + 6.0 + dv.FADE
    assert f"atrim=end={total:.3f}" in graph  # the audio does not run past the last frame
    assert cmd[len(cmd) - 1 - cmd[::-1].index("-t")].startswith(f"{total:.3f}") or f"{total:.3f}" in cmd
    # silent: no audio at all
    silent = dv.ffmpeg_command("ffmpeg", frames, [5.0, 6.0], tmp_path / "o.mp4")
    assert "-c:a" not in silent and "amix" not in _graph(silent)
    with pytest.raises(ValueError):
        dv.ffmpeg_command("ffmpeg", frames, [5.0, 6.0], tmp_path / "o.mp4", clips=clips[:1])


def _fill(folder, names_):
    for name in names_:
        (folder / name).write_bytes(b"x")


def test_clips_are_found_by_scene_id_and_extension(tmp_path):
    ids = [s.id for s in dv.STORYBOARD]
    _fill(tmp_path, [f"{i}.{'wav m4a aif aiff mp3'.split()[n % 5]}" for n, i in enumerate(ids)])
    _fill(tmp_path, [".DS_Store", "notes.txt"])
    clips, missing, extra, dupes = dv.find_clips(tmp_path)
    assert list(clips) == ids and not missing and not extra and not dupes  # a text file and hidden files are not clips


def test_missing_extra_and_duplicate_clips(tmp_path):
    ids = [s.id for s in dv.STORYBOARD]
    _fill(tmp_path, [f"{i}.wav" for i in ids[2:]])           # title and mac-waiting have no clip
    _fill(tmp_path, ["mac-after.m4a", "old-scene.wav"])      # a second clip for one scene, and one for no scene
    clips, missing, extra, dupes = dv.find_clips(tmp_path)
    assert missing == ids[:2] and dupes == ["mac-after"] and [f.name for f in extra] == ["old-scene.wav"]


def test_make_video_stops_with_2_before_rendering_when_a_clip_is_missing(tmp_path, monkeypatch):
    narration = tmp_path / "voice"
    narration.mkdir()
    _fill(narration, [f"{s.id}.wav" for s in dv.STORYBOARD[3:]] + ["gone.wav"])
    monkeypatch.setattr(dv, "find_chrome", lambda given=None: pytest.fail("nothing is rendered"))
    lines = []
    assert dv.make_video(tmp_path / "out", dark=False, frames_only=False, chrome_exe=None, ffmpeg_exe=None, say=lines.append,
                         narration=narration) == 2
    text = "\n".join(lines)
    assert "title" in text and "mac-waiting" in text and "gone.wav" in text and not (tmp_path / "out").exists()
    assert dv.make_video(tmp_path / "out", dark=False, frames_only=False, chrome_exe=None, ffmpeg_exe=None, say=lines.append,
                         narration=tmp_path / "nowhere") == 2


def test_two_clips_for_one_scene_stop_the_run(tmp_path, monkeypatch):
    narration = tmp_path / "voice"
    narration.mkdir()
    _fill(narration, [f"{s.id}.wav" for s in dv.STORYBOARD] + ["undo.mp3"])
    monkeypatch.setattr(dv, "find_chrome", lambda given=None: pytest.fail("nothing is rendered"))
    lines = []
    assert dv.make_video(tmp_path, dark=False, frames_only=True, chrome_exe=None, ffmpeg_exe=None, say=lines.append,
                         narration=narration) == 2
    assert "undo" in lines[-1]


def test_main_passes_the_narration_folder_and_refuses_it_with_stills(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dv, "make_video", lambda out, **kw: calls.append(kw) or 0)
    assert dv.main(["--narration", str(tmp_path)]) == 0
    assert calls[0]["narration"] == tmp_path.resolve()
    assert dv.main([]) == 0 and calls[1]["narration"] is None
    with pytest.raises(SystemExit):
        dv.main(["--stills", str(tmp_path), "--narration", str(tmp_path)])


def test_trim_command_never_writes_to_the_source(tmp_path):
    src, dest = tmp_path / "in" / "a.m4a", tmp_path / "work" / "a.wav"
    cmd = dv.trim_command("ffmpeg", src, dest)
    assert cmd[cmd.index("-i") + 1] == str(src) and cmd[-1] == str(dest) and str(src) not in cmd[-1:]
    af = cmd[cmd.index("-af") + 1]
    assert af.count("silenceremove") == 2 and af.count("areverse") == 2  # both ends
    assert f"start_threshold={dv.SILENCE_DB}dB" in af and f"start_silence={dv.KEEP_ROOM}" in af
    assert "detection=rms" in af  # peak detection never finds silence under a microphone's hiss
    assert f"start_duration={dv.MIN_SOUND}" in af  # the tap that stops a phone recording is not taken for speech
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"  # a voice memo's tags (its place, its title) are not carried over
    assert cmd[cmd.index("-ar") + 1] == "48000"


def test_ffprobe_is_found_next_to_ffmpeg(tmp_path):
    ffmpeg, probe = tmp_path / "ffmpeg", tmp_path / "ffprobe"
    for f in (ffmpeg, probe):
        f.write_text("#!/bin/sh\n")
        f.chmod(0o755)
    assert dv.find_ffprobe(str(ffmpeg)) == str(probe)


def test_prepare_clips_trims_into_the_work_folder_and_measures(tmp_path):
    ffmpeg = tmp_path / "ffmpeg"  # a stand-in that writes its last argument, like the real one writes its output
    ffmpeg.write_text('#!/bin/sh\nfor last; do :; done\nprintf x > "$last"\n')
    probe = tmp_path / "ffprobe"
    probe.write_text("#!/bin/sh\necho 4.25\n")
    for f in (ffmpeg, probe):
        f.chmod(0o755)
    src = tmp_path / "voice" / "a.wav"
    src.parent.mkdir()
    src.write_bytes(b"original")
    done = dv.prepare_clips(str(ffmpeg), str(probe), {"a": src}, tmp_path / "work")
    assert done == {"a": (tmp_path / "work" / "a.wav", 4.25)}
    assert src.read_bytes() == b"original"
    probe.write_text("#!/bin/sh\necho 0.05\n")
    with pytest.raises(RuntimeError, match="silent"):
        dv.prepare_clips(str(ffmpeg), str(probe), {"a": src}, tmp_path / "work")


def test_chrome_never_touches_the_keychain(tmp_path):
    # With a temporary HOME, a Chrome that looks for the Mac's keychain puts a "Keychain Not Found" dialog on the screen.
    args = dv.chrome_args("chrome", tmp_path / "profile")
    assert "--headless=new" in args and "--use-mock-keychain" in args and "--password-store=basic" in args
    assert f"--user-data-dir={tmp_path / 'profile'}" in args and args[-1] == "about:blank"


def test_mac_names_come_from_scutil_on_a_mac_only(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Pats-Example-Book\n" if cmd[-1] == "LocalHostName" else "", stderr="")

    monkeypatch.setattr(dv.subprocess, "run", run)
    monkeypatch.setattr(dv.sys, "platform", "darwin")
    assert dv.mac_names() == ["Pats-Example-Book"]  # an empty answer adds nothing
    assert [c[-1] for c in calls] == ["LocalHostName", "ComputerName"]
    monkeypatch.setattr(dv.sys, "platform", "linux")
    assert dv.mac_names() == []


# ---------------------------------------------------------------- the guides' pictures

GUIDE_STILLS = {"desktop-setup-start", "desktop-setup", "desktop-sources", "desktop-jobs", "desktop-privacy", "phone-today", "phone-pair"}


def test_the_guides_pictures_are_in_the_stills_plan():
    names = [st.name for st in dv.STILLS]
    assert len(names) == len(set(names))
    assert GUIDE_STILLS <= set(names)
    dv.stills_plan()  # raises for a missing scene, a card or an odd name
    by_name = {st.name: st for st in dv.STILLS}
    assert by_name["desktop-setup-start"].first_run and by_name["desktop-setup-start"].desktop
    assert by_name["phone-pair"].path == "/pair/{pair}" and not by_name["phone-pair"].desktop
    assert by_name["phone-today"].path == "/today" and not by_name["phone-today"].desktop
    for name in ("desktop-setup", "desktop-sources", "desktop-jobs", "desktop-privacy"):
        assert by_name[name].desktop and by_name[name].path.startswith("/")


def test_no_programs_leaves_only_claude_on_the_path_and_puts_it_back(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    with dv.no_programs():
        now = os.environ["PATH"]
        assert ":" not in now and Path(now).is_dir()
        assert not any(p.name != "claude" for p in Path(now).iterdir())
    assert os.environ["PATH"] == "/usr/bin:/bin"


def test_rig_makes_a_pair_code_that_is_open_until_pressed():
    from midstory.lookout import pairing

    with dv.Rig() as rig:
        code = rig.pair_code()
        assert pairing.code_is_open(rig.env.home_dir, code, rig.clock)
        assert rig.pair_url().startswith(rig.base + "/pair/")


def test_the_docs_pictures_exist_are_all_used_and_have_alt_text():
    root = Path(__file__).resolve().parent.parent
    images = root / "docs" / "images"
    used = set()
    pages = [root / "README.md", *sorted((root / "docs").glob("*.md"))]
    for page in pages:
        text = page.read_text(encoding="utf-8")
        for tag in re.findall(r"<img\b[^>]*>", text):
            src = re.search(r'src="([^"]+)"', tag)
            alt = re.search(r'alt="([^"]*)"', tag)
            assert src, f"{page.name}: an <img> with no src"
            assert alt and alt.group(1).strip(), f"{page.name}: {src.group(1)} has no alt text"
        for name in re.findall(r"(?:docs/)?images/([A-Za-z0-9_.-]+\.png)", text):
            assert (images / name).is_file(), f"{page.name} names images/{name}, which does not exist"
            used.add(name)
    unused = {p.name for p in images.glob("*.png")} - used
    assert not unused, f"pictures no page names: {sorted(unused)}"

"""The Mac app's runtime build scripts (apps/apple/scripts). Headless: no network, no real home, invented archives only."""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "apps" / "apple" / "scripts"
BUILD = SCRIPTS / ".." / "build" / "runtime"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None or shutil.which("tar") is None, reason="needs bash and tar"
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add_file(tf, name, data=b"", mode=0o644):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    tf.addfile(info, io.BytesIO(data))


def fake_archive(path: Path, extra=None) -> Path:
    """A tiny stand-in for the python-build-standalone archive: python/bin/python3 hands over to the Python running the
    tests, python/lib/python3.12 holds one module."""
    shim = f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'.encode()
    with tarfile.open(path, "w:gz") as tf:
        add_file(tf, "python/bin/python3", shim, 0o755)
        add_file(tf, "python/lib/python3.12/os.py", b"x = 1\n")
        add_file(tf, "python/lib/python3.12/test/test_x.py", b"y = 1\n")
        add_file(tf, "python/lib/python3.12/tkinter/__init__.py", b"")
        for name, data in (extra or {}).items():
            add_file(tf, name, data)
    return path


def fake_wheel(path: Path, requires=()) -> Path:
    meta = "Metadata-Version: 2.1\nName: midstory\nVersion: 0.0.1\n" + "".join(f"Requires-Dist: {r}\n" for r in requires)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("midstory/__init__.py", "")
        z.writestr("midstory-0.0.1.dist-info/METADATA", meta)
    return path


def write_pin(path: Path, archive: Path) -> Path:
    path.write_text(f"release=test\narchive=a.tar.gz\nsha256={sha(archive)}\npython_minor=3.12\n")
    return path


def build(tmp_path, archive, pin, wheel=None, out=None):
    out = out or tmp_path / "out"
    env = dict(os.environ, MIDSTORY_TESTING="1", MIDSTORY_RUNTIME_PIN=str(pin), PYTHON=sys.executable)
    cmd = ["bash", str(SCRIPTS / "build-runtime.sh"), "--from", str(archive), "--out", str(out),
           "--wheel", str(wheel or fake_wheel(tmp_path / "midstory-0.0.1-py3-none-any.whl"))]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120), out


def test_from_builds_offline_on_a_fake_archive(tmp_path):
    arc = fake_archive(tmp_path / "a.tar.gz")
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode == 0, res.stderr
    assert (out / "bin" / "python3").exists()
    assert (out / "lib/python3.12/site-packages/midstory/__init__.py").exists()
    # Trimmed: no test suite, no tkinter, in either copy.
    for root in (out, out / "engines-python"):
        assert (root / "lib/python3.12/os.py").exists()
        assert not (root / "lib/python3.12/test").exists()
        assert not (root / "lib/python3.12/tkinter").exists()
    # The engines copy is separate and does not hold the package.
    assert not (out / "engines-python/lib/python3.12/site-packages/midstory").exists()
    # Compiled with unchecked-hash bytecode.
    pycs = list((out / "lib/python3.12").rglob("os.*.pyc"))
    assert pycs and int.from_bytes(pycs[0].read_bytes()[4:8], "little") & 0b11 == 0b01


def test_wrong_hash_is_refused_before_extracting(tmp_path):
    arc = fake_archive(tmp_path / "a.tar.gz")
    pin = write_pin(tmp_path / "pin", arc)
    pin.write_text(pin.read_text().replace(sha(arc), "0" * 64))
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    env = dict(os.environ, MIDSTORY_TESTING="1", MIDSTORY_RUNTIME_PIN=str(pin), PYTHON=sys.executable, TMPDIR=str(tmpdir))
    res = subprocess.run(["bash", str(SCRIPTS / "build-runtime.sh"), "--from", str(arc), "--out", str(tmp_path / "out"),
                          "--wheel", str(fake_wheel(tmp_path / "w.whl"))], env=env, capture_output=True, text=True)
    assert res.returncode != 0
    assert "mismatch" in res.stderr and "Nothing was extracted" in res.stderr
    assert list((tmp_path / "out").iterdir()) == []
    assert list(tmpdir.iterdir()) == []  # not even a work folder is left behind


@pytest.mark.parametrize("name", ["python/../evil.txt", "/abs/evil.txt", "../evil.txt"])
def test_unsafe_member_is_refused(tmp_path, name):
    arc = fake_archive(tmp_path / "a.tar.gz", extra={name: b"bad"})
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode != 0
    assert "unsafe member" in res.stderr
    assert list(out.iterdir()) == []
    assert not (tmp_path / "evil.txt").exists()


def test_a_link_that_leaves_the_folder_is_refused(tmp_path):
    arc = tmp_path / "a.tar.gz"
    with tarfile.open(arc, "w:gz") as tf:
        info = tarfile.TarInfo("python/bin/evil")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../../../etc/passwd"
        tf.addfile(info)
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode != 0 and "unsafe member" in res.stderr


def test_wheel_dependencies_stop_the_build(tmp_path):
    arc = fake_archive(tmp_path / "a.tar.gz")
    wheel = fake_wheel(tmp_path / "w.whl", requires=["somepkg>=1", "tomli>=2; python_version < '3.11'"])
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc), wheel=wheel)
    assert res.returncode != 0
    assert "somepkg" in res.stderr and "tomli" not in res.stderr  # tomli does not apply to 3.12


def test_a_non_empty_output_folder_is_refused(tmp_path):
    arc = fake_archive(tmp_path / "a.tar.gz")
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    res, _ = build(tmp_path, arc, write_pin(tmp_path / "pin", arc), out=out)
    assert res.returncode != 0 and (out / "keep.txt").read_text() == "mine"


def test_the_committed_pin_is_complete():
    pin = dict(line.split("=", 1) for line in (SCRIPTS / "runtime.pin").read_text().splitlines()
               if line and not line.startswith("#"))
    assert len(pin["sha256"]) == 64 and set(pin["sha256"]) <= set("0123456789abcdef")
    assert "aarch64-apple-darwin" in pin["archive"] and pin["release"] in pin["archive"] and "url" not in pin


# ---- check-bundle.sh -------------------------------------------------------------------------------------------------


def fake_runtime(tmp_path: Path, dirty: bool) -> Path:
    """A venv whose Python imports this tree's midstory through a .pth file: stands in for the bundled runtime. With `dirty`,
    every start of its Python appends to a file inside it."""
    rt = tmp_path / "runtime"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(rt)], check=True, capture_output=True)
    site = next(rt.glob("lib/python*/site-packages"))
    paths = [str(ROOT)]
    if sys.version_info < (3, 11):  # midstory reads TOML with tomli before 3.11; the bare venv lacks it, so lend it this one's
        import tomli

        paths.append(str(Path(tomli.__file__).resolve().parent.parent))
    (site / "midstory-src.pth").write_text("\n".join(paths) + "\n")
    if dirty:
        (site / "dirty.pth").write_text(f"import sys; open(r'{rt}/dirty.log', 'a').write('x')\n")
    return rt


def check(rt: Path, wait: str = "30"):
    env = dict(os.environ, MIDSTORY_CHECK_WAIT=wait)
    return subprocess.run(["bash", str(SCRIPTS / "check-bundle.sh"), str(rt)], capture_output=True, text=True, timeout=180, env=env)


def rt_processes(rt: Path) -> list:
    """Processes still running with the runtime's path on their command line."""
    res = subprocess.run(["pgrep", "-f", str(rt)], capture_output=True, text=True)
    return res.stdout.split()


def test_check_bundle_runs_the_lookout_for_real(tmp_path):
    rt = fake_runtime(tmp_path, dirty=False)
    res = check(rt)
    assert res.returncode == 0, res.stdout + res.stderr
    for line in ("the Lookout answered", "/api/v1/hello answered 200", "/api/v1/summary answered 200", "/api/v1/proof matched",
                 "Origin header was refused (403)", "SIGTERM stopped the Lookout with exit status 0"):
        assert line in res.stdout
    assert rt_processes(rt) == []


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
@pytest.mark.parametrize("how, why", [
    ("os._exit(3)", "stopped before it answered"),  # the Lookout exits at once
    ("(print('stand-in lookout says hello', file=sys.stderr, flush=True), __import__('time').sleep(600))", "did not answer within"),  # it never listens
])
def test_check_bundle_fails_when_the_lookout_never_answers_and_leaves_nothing_running(tmp_path, how, why):
    rt = fake_runtime(tmp_path, dirty=False)
    site = next(rt.glob("lib/python*/site-packages"))
    (site / "badlookout.pth").write_text(f"import sys, os; 'lookout' in sys.orig_argv and '--service' in sys.orig_argv and '--help' not in sys.orig_argv and {how}\n")
    res = check(rt, wait="3")
    assert res.returncode != 0
    assert "lookout start" in res.stderr and why in res.stderr
    if "answer within" in why:  # a timeout shows the Lookout's own output, so CI logs say why
        assert "the last 60 lines of the Lookout" in res.stderr and "stand-in lookout says hello" in res.stderr
    assert rt_processes(rt) == []


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_check_bundle_shows_where_a_hung_lookout_is_stuck(tmp_path):
    """A real Lookout that hangs while it sets up its server: the failure shows its stack, sent on SIGUSR1."""
    rt = fake_runtime(tmp_path, dirty=False)
    site = next(rt.glob("lib/python*/site-packages"))
    (site / "hang.pth").write_text(
        "import sys, socketserver; 'lookout' in sys.orig_argv and '--service' in sys.orig_argv and '--help' not in "
        "sys.orig_argv and setattr(socketserver.TCPServer, 'server_bind', lambda self: __import__('time').sleep(600))\n")
    res = check(rt, wait="3")
    assert res.returncode != 0
    assert "did not answer within" in res.stderr
    assert "most recent call first" in res.stderr and "make_server" in res.stderr, res.stderr
    assert rt_processes(rt) == []


def test_check_bundle_passes_on_a_clean_runtime(tmp_path):
    res = check(fake_runtime(tmp_path, dirty=False))
    assert res.returncode == 0, res.stdout + res.stderr
    assert "OK" in res.stdout and "tick" in res.stdout and "lookout" in res.stdout


def test_check_bundle_fails_on_a_runtime_that_writes_into_itself(tmp_path):
    res = check(fake_runtime(tmp_path, dirty=True))
    assert res.returncode != 0
    assert "changed while it ran" in res.stderr


def test_check_bundle_fails_when_the_plist_python_is_outside_the_bundle(tmp_path):
    rt = fake_runtime(tmp_path, dirty=False)
    # The interpreter a plist names is sys.executable; a runtime whose python3 hands over to another path must not pass.
    (rt / "bin" / "python3").unlink()
    (rt / "bin" / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (rt / "bin" / "python3").chmod(0o755)
    res = check(rt)
    assert res.returncode != 0 and "not inside the bundle" in res.stderr


# ---- the real bundle (this Mac, after build-runtime.sh has been run once) ---------------------------------------------


@pytest.mark.skipif(sys.platform != "darwin" or not (BUILD / "bin" / "python3").exists(),
                    reason="needs macOS and a runtime built by build-runtime.sh")
def test_the_real_bundle_passes_and_sizes_report():
    assert check(BUILD.resolve()).returncode == 0
    res = subprocess.run(["bash", str(SCRIPTS / "sizes.sh"), str(BUILD)], capture_output=True, text=True)
    assert res.returncode == 0 and "both:" in res.stdout and "PATH" in res.stdout


def _archive_with_links(path: Path, links, files=()):
    with tarfile.open(path, "w:gz") as tf:
        add_file(tf, "python/bin/python3", b"#!/bin/sh\n", 0o755)
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tf.addfile(info)
        for name in files:
            add_file(tf, name, b"x")
    return path


def test_a_chain_of_links_that_climbs_out_is_refused(tmp_path):
    arc = _archive_with_links(
        tmp_path / "a.tar.gz",
        [("python/a/b", ".."), ("python/a/b/c", ".."), ("python/a/b/c/d", "..")],
    )
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode != 0 and "unsafe member" in res.stderr and list(out.iterdir()) == []


def test_a_member_under_an_earlier_link_is_refused(tmp_path):
    arc = _archive_with_links(tmp_path / "a.tar.gz", [("python/lib/alias", "python3.12")], files=["python/lib/alias/evil.txt"])
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode != 0 and "unsafe member" in res.stderr


def test_a_link_whose_target_has_dotdot_inside_the_folder_is_still_refused(tmp_path):
    arc = _archive_with_links(tmp_path / "a.tar.gz", [("python/bin/x", "../lib/python3.12/os.py")])
    res, _ = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode != 0 and "unsafe member" in res.stderr


def test_a_plain_relative_link_still_builds(tmp_path):
    arc = _archive_with_links(tmp_path / "b.tar.gz", [("python/bin/py", "python3")], files=["python/lib/python3.12/os.py"])
    res, out = build(tmp_path, arc, write_pin(tmp_path / "pin", arc))
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("minor", ["3.12/../..", "3", "4.1", "3.123", "3.1;x", "3.12 ", "3.", "../3.12", "3.1*"])
def test_a_bad_python_minor_in_the_pin_is_refused(tmp_path, minor):
    arc = fake_archive(tmp_path / "a.tar.gz")
    pin = write_pin(tmp_path / "pin", arc)
    pin.write_text(pin.read_text().replace("python_minor=3.12", f"python_minor={minor}"))
    res, out = build(tmp_path, arc, pin)
    assert res.returncode != 0 and "python_minor" in res.stderr and not out.exists()


# --- the watch's throwaway direct-path experiment (debug only) ---
WATCH = ROOT / "apps" / "apple" / "Watch"
NETWORK_WORDS = ("URLSession", "URLRequest", "NWConnection", "import Network")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only, like its neighbours")
def test_watch_sources_outside_directpath_hold_no_networking():
    sources = [p for p in WATCH.rglob("*.swift") if "DirectPath" not in p.relative_to(WATCH).parts]
    assert sources
    for p in sources:
        text = p.read_text()
        for word in NETWORK_WORDS:
            assert word not in text, f"{p.name} uses {word}"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only, like its neighbours")
def test_directpath_files_compile_only_under_the_debug_condition():
    files = list((WATCH / "DirectPath").rglob("*.swift"))
    assert files
    for p in files:
        text = p.read_text().strip()
        assert text.startswith("#if DIRECT_PATH_EXPERIMENT") and text.endswith("#endif"), p.name
    # The one hook outside the folder is also fenced.
    views = (WATCH / "App" / "WatchViews.swift").read_text()
    assert views.count("DirectPathView") == 1 and "#if DIRECT_PATH_EXPERIMENT" in views.split("DirectPathView")[0][-200:]
    # The condition is set in the Debug configuration only.
    pbx = (ROOT / "apps" / "apple" / "Midstory.xcodeproj" / "project.pbxproj").read_text()
    assert pbx.count("DIRECT_PATH_EXPERIMENT") == 1
    assert pbx.index("DIRECT_PATH_EXPERIMENT") > pbx.index("C10000000000000000000010 /* Debug */")
    assert pbx.index("DIRECT_PATH_EXPERIMENT") < pbx.index("C10000000000000000000011 /* Release */")


def test_the_pin_override_counts_only_with_the_test_switch(tmp_path):
    arc = fake_archive(tmp_path / "a.tar.gz")
    pin = write_pin(tmp_path / "pin", arc)  # a pin that matches the invented archive
    env = {k: v for k, v in dict(os.environ, MIDSTORY_RUNTIME_PIN=str(pin), PYTHON=sys.executable).items() if k != "MIDSTORY_TESTING"}
    cmd = ["bash", str(SCRIPTS / "build-runtime.sh"), "--from", str(arc), "--out", str(tmp_path / "out"), "--wheel", str(fake_wheel(tmp_path / "w.whl"))]
    # without the switch the real runtime.pin is used, and the invented archive is not what it names
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    assert res.returncode != 0 and "mismatch" in res.stderr and not (tmp_path / "out" / "bin").exists()
    # with the switch the override is honoured
    res = subprocess.run(cmd, env={**env, "MIDSTORY_TESTING": "1"}, capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr

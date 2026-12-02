"""apps/apple/scripts/install-package.sh: every app build carries THIS tree's midstory package. Headless: a fake runtime folder
and a fake checkout in a temp dir, a wheel made by hand; no Xcode, no network, no uv."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "apps" / "apple" / "scripts" / "install-package.sh"

pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None or shutil.which("git") is None, reason="needs bash and git")

GIT = ["git", "-c", "user.name=Pat Example", "-c", "user.email=pat@example.com"]


def make_tree(path: Path, body="VALUE = 1\n") -> Path:
    (path / "midstory").mkdir(parents=True)
    (path / "midstory" / "__init__.py").write_text("")
    (path / "midstory" / "mod.py").write_text(body)
    (path / "midstory" / "data.txt").write_text("static\n")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run([*GIT, "-C", str(path), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(path), "commit", "-q", "-m", "first"], check=True)
    return path


def make_wheel(tree: Path, out: Path, extra=None) -> Path:
    with zipfile.ZipFile(out, "w") as z:
        for p in sorted((tree / "midstory").rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(tree).as_posix())
        z.writestr("midstory-0.0.1.dist-info/METADATA", "Metadata-Version: 2.1\nName: midstory\nVersion: 0.0.1\n"
                   'Requires-Dist: tomli; python_version < "3.11"\n')
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out


def make_runtime(path: Path) -> Path:
    (path / "bin").mkdir(parents=True)
    shim = path / "bin" / "python3"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    shim.chmod(0o755)
    site = path / "lib" / "python3.12" / "site-packages"
    (site / "midstory" / "__pycache__").mkdir(parents=True)
    (site / "midstory" / "mod.py").write_text("VALUE = 0  # old\n")
    (site / "midstory" / "gone.py").write_text("OLD = True\n")
    (site / "midstory" / "__pycache__" / "mod.cpython-312.pyc").write_bytes(b"old bytecode")
    (site / "midstory-0.0.0.dist-info").mkdir()
    (site / "midstory-0.0.0.dist-info" / "METADATA").write_text("old")
    (site / "other").mkdir()
    (site / "other" / "keep.py").write_text("KEEP = 1\n")
    return path


def run(args, **kw):
    env = dict(os.environ, MIDSTORY_TESTING="1", PYTHON=sys.executable)
    args = list(args)
    if "--strict-runtime" in args:  # the runtime-folder rule as shipped; the other tests use a fake runtime anywhere
        args.remove("--strict-runtime")
    else:
        args.append("--allow-any-runtime")
    return subprocess.run(["bash", str(SCRIPT), *map(str, args)], env=env, capture_output=True, text=True, timeout=120, **kw)


def setup(tmp_path):
    tree = make_tree(tmp_path / "tree")
    return tree, make_wheel(tree, tmp_path / "midstory-0.0.1-py3-none-any.whl"), make_runtime(tmp_path / "rt"), tmp_path / "build.json"


def test_install_replaces_only_the_package_and_records_commit_and_hash(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    r = run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp])
    assert r.returncode == 0, r.stderr
    site = rt / "lib" / "python3.12" / "site-packages"
    assert (site / "midstory" / "mod.py").read_text() == "VALUE = 1\n"
    assert not (site / "midstory" / "gone.py").exists()  # a file the new tree does not have is gone
    assert not (site / "midstory-0.0.0.dist-info").exists() and (site / "midstory-0.0.1.dist-info").is_dir()
    assert (site / "other" / "keep.py").read_text() == "KEEP = 1\n"  # nothing else is touched
    old_pyc = site / "midstory" / "__pycache__" / "mod.cpython-312.pyc"
    assert not old_pyc.exists() or old_pyc.read_bytes() != b"old bytecode"
    rec = json.loads(stamp.read_text())
    head = subprocess.run(["git", "-C", str(tree), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert rec["commit"] == head and len(rec["package_sha256"]) == 64
    assert run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp]).returncode == 0


def test_verify_fails_when_the_tree_moves_on(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    assert run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp]).returncode == 0
    (tree / "midstory" / "mod.py").write_text("VALUE = 2\n")  # an uncommitted edit after the build
    r = run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp])
    assert r.returncode != 0 and "FAIL" in r.stderr
    subprocess.run([*GIT, "-C", str(tree), "commit", "-qam", "second"], check=True)  # committed, still not what is installed
    assert run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp]).returncode != 0


def test_a_dirty_tree_is_recorded_as_dirty(tmp_path):
    tree, _wheel, rt, stamp = setup(tmp_path)
    (tree / "midstory" / "mod.py").write_text("VALUE = 3\n")
    wheel = make_wheel(tree, tmp_path / "dirty-0.0.1-py3-none-any.whl")
    assert run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp]).returncode == 0
    assert json.loads(stamp.read_text())["commit"].endswith("-dirty")


def test_a_stale_wheel_fails_the_build(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)  # the wheel holds VALUE = 1
    (tree / "midstory" / "mod.py").write_text("VALUE = 9\n")  # the tree moved on after the wheel was built
    r = run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp])
    assert r.returncode != 0 and "differs from this tree" in r.stderr


def test_a_wheel_with_anything_else_is_refused_and_the_runtime_is_unchanged(tmp_path):
    tree, _wheel, rt, stamp = setup(tmp_path)
    bad = make_wheel(tree, tmp_path / "bad-0.0.1-py3-none-any.whl", extra={"evil/__init__.py": ""})
    r = run(["--runtime", rt, "--repo", tree, "--wheel", bad, "--stamp", stamp])
    assert r.returncode != 0
    site = rt / "lib" / "python3.12" / "site-packages"
    assert (site / "midstory" / "gone.py").exists()  # the old package is still there
    assert not stamp.exists()


def test_a_missing_build_record_fails_verify(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    assert run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp]).returncode == 0
    stamp.unlink()
    assert run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp]).returncode != 0


def test_build_mac_installs_before_it_signs_and_verifies_after():
    text = (ROOT / "apps" / "apple" / "scripts" / "build-mac.sh").read_text()
    assert text.index("install-package.sh\" --runtime") < text.index("codesign") < text.index("install-package.sh\" --verify")


def test_files_the_wheel_force_includes_are_compared_with_their_folders(tmp_path):
    tree, _wheel, rt, stamp = setup(tmp_path)
    (tree / "modules").mkdir()
    (tree / "modules" / "m.toml").write_text("name = 'm'\n")
    wheel = make_wheel(tree, tmp_path / "forced-0.0.1-py3-none-any.whl", extra={"midstory/_data/modules/m.toml": "name = 'm'\n"})
    assert run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp]).returncode == 0
    (tree / "modules" / "m.toml").write_text("name = 'changed'\n")
    assert run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp]).returncode != 0


def test_a_wheel_that_leaves_a_tracked_file_out_fails_install_and_verify(tmp_path):
    tree, _wheel, rt, stamp = setup(tmp_path)
    (tree / "modules").mkdir()
    (tree / "modules" / "m.toml").write_text("name = 'm'\n")
    subprocess.run([*GIT, "-C", str(tree), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(tree), "commit", "-q", "-m", "a module"], check=True)
    short = tmp_path / "short-0.0.1-py3-none-any.whl"
    with zipfile.ZipFile(short, "w") as z:  # no data.txt (a stylesheet or font) and no module file
        z.write(tree / "midstory" / "__init__.py", "midstory/__init__.py")
        z.write(tree / "midstory" / "mod.py", "midstory/mod.py")
        z.writestr("midstory-0.0.1.dist-info/METADATA", "Metadata-Version: 2.1\nName: midstory\nVersion: 0.0.1\n")
    r = run(["--runtime", rt, "--repo", tree, "--wheel", short, "--stamp", stamp])
    assert r.returncode != 0 and "missing from the installed package" in r.stderr
    assert "data.txt" in r.stderr
    full = make_wheel(tree, tmp_path / "full-0.0.1-py3-none-any.whl", extra={"midstory/_data/modules/m.toml": "name = 'm'\n"})
    assert run(["--runtime", rt, "--repo", tree, "--wheel", full, "--stamp", stamp]).returncode == 0
    site = rt / "lib" / "python3.12" / "site-packages"
    (site / "midstory" / "_data" / "modules" / "m.toml").unlink()  # lost after the build: verify catches that too
    assert run(["--verify", "--runtime", rt, "--repo", tree, "--stamp", stamp]).returncode != 0


def test_a_runtime_that_is_not_inside_an_app_is_refused(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    r = run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp, "--strict-runtime"])
    assert r.returncode != 0 and "refusing" in r.stderr
    assert (rt / "lib" / "python3.12" / "site-packages" / "midstory" / "gone.py").exists()  # nothing was touched
    app_rt = make_runtime(tmp_path / "Midstory.app" / "Contents" / "Resources" / "runtime")
    assert run(["--runtime", app_rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp, "--strict-runtime"]).returncode == 0


def test_a_site_packages_that_leads_outside_the_runtime_is_refused(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "midstory").mkdir()
    (outside / "midstory" / "precious.py").write_text("KEEP = 1\n")
    lib = rt / "lib" / "python3.12"
    shutil.rmtree(lib / "site-packages")
    (lib / "site-packages").symlink_to(outside)
    r = run(["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp])
    assert r.returncode != 0 and "outside" in r.stderr
    assert (outside / "midstory" / "precious.py").exists()


def test_the_python_override_counts_only_with_the_test_switch(tmp_path):
    tree, wheel, rt, stamp = setup(tmp_path)
    args = ["--runtime", rt, "--repo", tree, "--wheel", wheel, "--stamp", stamp, "--allow-any-runtime"]
    base = {k: v for k, v in os.environ.items() if k != "MIDSTORY_TESTING"}
    off = subprocess.run(["bash", str(SCRIPT), *map(str, args)], env={**base, "PYTHON": "/nonexistent/python"}, capture_output=True, text=True, timeout=120)
    assert off.returncode == 0, off.stderr  # the override is ignored: python3 is used
    on = subprocess.run(["bash", str(SCRIPT), *map(str, args)], env={**base, "PYTHON": "/nonexistent/python", "MIDSTORY_TESTING": "1"}, capture_output=True, text=True, timeout=120)
    assert on.returncode != 0  # honoured, and it does not exist

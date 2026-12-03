#!/usr/bin/env python3
"""release: version bump, changelog section and wheel check for Midstory. Standard library only.

  release.py bump X.Y.Z    set the version in all four places (pyproject.toml, midstory/__init__.py and the plugin's
                           plugin.json and marketplace.json) at once, and in the Xcode project (every MARKETING_VERSION
                           to X.Y.Z, every CURRENT_PROJECT_VERSION one higher than the highest)
  release.py changelog     add a dated `## X.Y.Z` section to CHANGELOG.md from the commit subjects since the last version tag
  release.py check         build the wheel and sdist, install the wheel into a fresh virtual environment, try it, and scan it

`--check` on `bump` and `changelog` says what would happen and changes nothing. `changelog` takes the version from the
package unless `--version` is given. This tool never tags, pushes or publishes.

Exit codes: 0 done, 1 refused or a step failed, 2 usage error.
"""
import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
TAG_RE = re.compile(r"v?\d+\.\d+\.\d+")


class ReleaseError(Exception):
    """Something refused or failed; the message is for the person running the tool."""


# --------------------------------------------------------------------------- the four places

def version_places(root):
    """(path, compiled regex whose group 1 is the version) for each place that carries it."""
    plugin = root / "midstory" / "plugin" / ".claude-plugin"
    return [
        (root / "pyproject.toml", re.compile(r'(?m)^version = "([^"]+)"')),
        (root / "midstory" / "__init__.py", re.compile(r'(?m)^__version__ = "([^"]+)"')),
        (plugin / "plugin.json", re.compile(r'("version"\s*:\s*")([^"]+)"')),
        (plugin / "marketplace.json", re.compile(r'("version"\s*:\s*")([^"]+)"')),
    ]


def _find(path, rx):
    text = path.read_text(encoding="utf-8")
    found = list(rx.finditer(text))
    if len(found) != 1:
        raise ReleaseError("%s: expected exactly one version line, found %d" % (path.name, len(found)))
    return text, found[0]


def read_versions(root):
    out = {}
    for path, rx in version_places(root):
        _, m = _find(path, rx)
        out[str(path.relative_to(root))] = m.group(m.lastindex)
    return out


def current_version(root):
    versions = read_versions(root)
    if len(set(versions.values())) != 1:
        raise ReleaseError("the version places disagree: " + ", ".join("%s=%s" % kv for kv in versions.items()))
    return next(iter(versions.values()))


def parse(v):
    if not VERSION_RE.fullmatch(v):
        raise ReleaseError("%r is not a version like 1.2.3" % v)
    return tuple(int(x) for x in v.split("."))


def git(root, *args):
    done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
    if done.returncode != 0:
        raise ReleaseError("git %s failed: %s" % (" ".join(args), done.stderr.strip()))
    return done.stdout


# --------------------------------------------------------------------------- the Xcode project

PBXPROJ = Path("apps") / "apple" / "Midstory.xcodeproj" / "project.pbxproj"
MARKETING_RE = re.compile(r"(MARKETING_VERSION = )([^;\s]+)(;)")
BUILD_RE = re.compile(r"(CURRENT_PROJECT_VERSION = )(\d+)(;)")


def read_xcode(root):
    """(text, marketing versions, build numbers) from the Xcode project; refuse a file without both keys."""
    path = root / PBXPROJ
    if not path.exists():
        raise ReleaseError("%s is missing" % PBXPROJ)
    text = path.read_bytes().decode("utf-8")  # bytes, so line endings survive untouched
    marketing = [m.group(2) for m in MARKETING_RE.finditer(text)]
    builds = [int(m.group(2)) for m in BUILD_RE.finditer(text)]
    if not marketing or not builds:
        raise ReleaseError("%s has no MARKETING_VERSION or CURRENT_PROJECT_VERSION lines; nothing was changed" % PBXPROJ)
    return text, marketing, builds


def check_xcode(root, version):
    """Raise unless every MARKETING_VERSION is `version` and every CURRENT_PROJECT_VERSION is the same number."""
    _, marketing, builds = read_xcode(root)
    wrong = sorted(set(marketing) - {version})
    if wrong:
        raise ReleaseError("%s: MARKETING_VERSION is %s, expected %s" % (PBXPROJ.name, ", ".join(wrong), version))
    if len(set(builds)) != 1:
        raise ReleaseError("%s: CURRENT_PROJECT_VERSION values differ: %s" % (PBXPROJ.name, ", ".join(str(b) for b in sorted(set(builds)))))
    return builds[0]


def bump(root, new, dry=False, out=print):
    parse(new)
    old = current_version(root)  # refuses places that disagree
    if parse(new) <= parse(old):
        raise ReleaseError("%s is not newer than %s" % (new, old))
    if git(root, "status", "--porcelain").strip():
        raise ReleaseError("the working tree is not clean; commit or stash first")
    xtext, _, builds = read_xcode(root)  # refuses before anything is written
    build = max(builds) + 1
    xnew = MARKETING_RE.sub(lambda m: m.group(1) + new + m.group(3), xtext)
    xnew = BUILD_RE.sub(lambda m: m.group(1) + str(build) + m.group(3), xnew)
    for path, rx in version_places(root):
        text, m = _find(path, rx)
        if not dry:
            g = m.lastindex
            text = text[:m.start(g)] + new + text[m.end(g):]
            path.write_text(text, encoding="utf-8")
        out("%s %s: %s -> %s" % ("would set" if dry else "set", path.relative_to(root), old, new))
    if not dry:
        (root / PBXPROJ).write_bytes(xnew.encode("utf-8"))
    out("%s %s: MARKETING_VERSION %s -> %s; CURRENT_PROJECT_VERSION %d -> %d (the build number only goes up, even "
        "when the same version is rebuilt)" % ("would set" if dry else "set", PBXPROJ, old, new, max(builds), build))
    return old


# --------------------------------------------------------------------------- changelog

GROUPS = [
    ("Added", ("add", "new", "start", "build", "introduce", "make", "give", "support")),
    ("Fixed", ("fix", "repair", "correct", "stop", "refuse", "prevent")),
    ("Changed", ("change", "update", "rename", "move", "replace", "improve", "refactor", "cache", "remove", "drop", "use")),
]


def group_of(subject):
    first = subject.split(None, 1)[0].lower().rstrip(":") if subject.split() else ""
    for name, stems in GROUPS:
        if any(first == s or first == s + "s" or first == s + "ed" or first == s + "es" for s in stems):
            return name
    return "Other"


def last_tag(root):
    tags = [t for t in git(root, "tag", "--merged", "HEAD", "--sort=-v:refname").split() if TAG_RE.fullmatch(t)]
    return tags[0] if tags else None


def subjects_since(root, tag):
    rng = ["%s..HEAD" % tag] if tag else ["HEAD"]
    lines = git(root, "log", "--no-merges", "--reverse", "--format=%s", *rng).splitlines()
    return [s.strip() for s in lines if s.strip()]


def render_section(version, today, subjects):
    buckets = {}
    for s in subjects:
        buckets.setdefault(group_of(s), []).append(s)
    lines = ["## %s - %s" % (version, today), "",
             "<!-- Written from commit subjects. Edit it for people: merge, reword, drop what doesn't matter. -->", ""]
    if not subjects:
        lines += ["No commits since the last version.", ""]
    for name in ("Added", "Changed", "Fixed", "Other"):
        if name in buckets:
            lines += ["### " + name, ""] + ["- " + s for s in buckets[name]] + [""]
    return "\n".join(lines)


def changelog(root, version=None, today=None, dry=False, out=print):
    version = version or current_version(root)
    parse(version)
    path = root / "CHANGELOG.md"
    text = path.read_text(encoding="utf-8") if path.exists() else "# Changelog\n"
    if re.search(r"(?m)^## %s(\s|$)" % re.escape(version), text):
        raise ReleaseError("CHANGELOG.md already has a section for %s" % version)
    today = today or datetime.date.today().isoformat()
    tag = last_tag(root)
    section = render_section(version, today, subjects_since(root, tag))
    out("%s a section for %s from %s" % ("would add" if dry else "adding", version, "commits since " + tag if tag else "all commits"))
    if dry:
        return section
    # After the Unreleased section if there is one, else after the title.
    m = re.search(r"(?m)^## (?!Unreleased)", text)
    if m:
        text = text[:m.start()] + section + "\n" + text[m.start():]
    else:
        text = text.rstrip("\n") + "\n\n" + section
    path.write_text(text, encoding="utf-8")
    return section


# --------------------------------------------------------------------------- check

class Step:
    def __init__(self, out):
        self.out = out

    def ok(self, msg):
        self.out("ok: " + msg)


def run(cmd, env=None, cwd=None, what=None):
    try:
        done = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        raise ReleaseError("%s: %s is not installed" % (what or cmd[0], cmd[0]))
    except subprocess.TimeoutExpired:
        raise ReleaseError("%s: timed out" % (what or " ".join(cmd)))
    if done.returncode != 0:
        tail = (done.stdout + done.stderr).strip().splitlines()[-8:]
        raise ReleaseError("%s failed (exit %d):\n  %s" % (what or " ".join(cmd), done.returncode, "\n  ".join(tail)))
    return done.stdout


def check(root, out=print, uv="uv", python=None):
    """Run every step in order; raise ReleaseError at the first one that fails."""
    s = Step(out)
    root = Path(root)
    version = current_version(root)
    s.ok("the four version places agree on %s" % version)
    build = check_xcode(root, version)
    s.ok("the Xcode project says %s, build %d, in every configuration" % (version, build))
    with tempfile.TemporaryDirectory(prefix="midstory-release-") as tmp:
        tmp = Path(tmp)
        dist = tmp / "dist"
        try:
            run([uv, "build", "--offline", "--out-dir", str(dist), str(root)], what="build (uv build --offline)")
        except ReleaseError as e:
            raise ReleaseError("%s\n  This needs uv and the build backend (hatchling) already in uv's cache; "
                               "it cannot fetch anything offline." % e)
        wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            raise ReleaseError("build made %d wheel(s) and %d sdist(s); expected one of each" % (len(wheels), len(sdists)))
        wheel = wheels[0]
        s.ok("built %s and %s" % (wheel.name, sdists[0].name))

        home = tmp / "home"
        home.mkdir()
        venv = tmp / "venv"
        run([uv, "venv", "--offline", "--python", python or sys.executable, str(venv)], what="make a fresh virtual environment")
        vpy = venv / ("Scripts" if os.name == "nt" else "bin") / "python"
        run([uv, "pip", "install", "--offline", "--python", str(vpy), str(wheel)], what="install the wheel")
        s.ok("installed the wheel into a fresh virtual environment")

        env = {k: v for k, v in os.environ.items() if not k.startswith(("MIDSTORY_", "CLAUDE"))}
        env.update({"HOME": str(home), "USERPROFILE": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                    "XDG_DATA_HOME": str(home / ".local" / "share"), "XDG_STATE_HOME": str(home / ".local" / "state"),
                    "PATH": os.pathsep.join([str(vpy.parent), os.environ.get("PATH", "")]), "PYTHONNOUSERSITE": "1"})
        ms = str(vpy.parent / "midstory")

        said = run([ms, "--version"], env=env, cwd=str(tmp), what="midstory --version").strip()
        if said != "midstory %s" % version:
            raise ReleaseError("midstory --version said %r, expected 'midstory %s'" % (said, version))
        s.ok("midstory --version says " + said)

        notes = tmp / "notes"
        shutil.copytree(root / "demo" / "notes", notes)
        mhome = tmp / "midstory-home"
        run([ms, "init", str(mhome), "--vault", str(notes)], env=env, cwd=str(tmp), what="midstory init")
        s.ok("midstory init made a home on a copy of demo/notes")
        run([ms, "doctor", "--home", str(mhome)], env=env, cwd=str(tmp), what="midstory doctor")
        s.ok("midstory doctor passed")
        run([ms, "demo", "--yes", "--home", str(mhome)], env=env, cwd=str(tmp), what="midstory demo --yes")
        s.ok("midstory demo --yes ran the whole loop")

        unpacked = tmp / "unpacked"
        with zipfile.ZipFile(wheel) as z:
            names = set(z.namelist())
            z.extractall(unpacked)
        needed = [".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "hooks/hooks.json", "templates/home-CLAUDE.md"]
        needed = ["midstory/plugin/" + n for n in needed]
        missing = [n for n in needed if n not in names]
        skills = {n.split("/")[3] for n in names if n.startswith("midstory/plugin/skills/")}
        missing += ["midstory/plugin/skills/*/SKILL.md"] if not skills else [
            "midstory/plugin/skills/%s/SKILL.md" % k for k in skills if "midstory/plugin/skills/%s/SKILL.md" % k not in names]
        if missing:
            raise ReleaseError("the wheel lacks plugin files: " + ", ".join(missing))
        s.ok("the wheel carries the plugin files")

        modules = sorted(p.name for p in (root / "modules").iterdir() if (p / "module.toml").exists())
        lacking = []
        for mod in modules:
            for p in (root / "modules" / mod / "prompts").glob("*"):
                if "midstory/_data/modules/%s/prompts/%s" % (mod, p.name) not in names:
                    lacking.append("%s/prompts/%s" % (mod, p.name))
            if "midstory/_data/modules/%s/module.toml" % mod not in names:
                lacking.append(mod + "/module.toml")
        if not modules or lacking:
            raise ReleaseError("the wheel lacks module files: " + (", ".join(lacking) or "no modules found"))
        s.ok("the wheel carries the module prompts (%d modules)" % len(modules))

        allow = root / ".leakscan-allow"
        if allow.exists():
            shutil.copy(allow, unpacked / ".leakscan-allow")
        done = subprocess.run([sys.executable, str(root / "tools" / "leakscan.py"), "--paths", ".", "--generic-only", "--no-identity"],
                              cwd=str(unpacked), capture_output=True, text=True, env=env)
        if done.returncode != 0:
            raise ReleaseError("the leak scanner found something in the wheel:\n  " + "\n  ".join((done.stdout + done.stderr).strip().splitlines()[-10:]))
        s.ok("the leak scanner found nothing in the unpacked wheel")
    out("release check passed for %s (nothing was tagged, pushed or published)" % version)


# --------------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="release", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bump", help="set the version everywhere")
    b.add_argument("version")
    b.add_argument("--check", action="store_true", help="say what would change; change nothing")
    c = sub.add_parser("changelog", help="add a section to CHANGELOG.md")
    c.add_argument("--version", help="default: the package's version")
    c.add_argument("--check", action="store_true", help="say what would change; change nothing")
    sub.add_parser("check", help="build, install and try the wheel").add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "bump":
            bump(ROOT, args.version, dry=args.check)
        elif args.cmd == "changelog":
            section = changelog(ROOT, args.version, dry=args.check)
            if args.check:
                print(section)
        else:
            check(ROOT)  # builds in temporary folders only; changes nothing in the tree
    except ReleaseError as e:
        print("release: " + str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

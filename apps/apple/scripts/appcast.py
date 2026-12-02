#!/usr/bin/env python3
"""Add one release to a Sparkle appcast (a feed of releases), keeping the file well formed. Used by make-appcast.sh.

    appcast.py strip FEED               remove Sparkle's embedded signature and warning comments (the feed is signed again after)
    appcast.py add FEED --title T --version V --build N --length BYTES --signature SIG --file NAME [--min-os 14.0] [--date RFC822]

`add` makes the feed if it is not there, drops an earlier item with the same version and build (so running a release again replaces
its item) and refuses a build number that is not higher than every other item's (an item whose own build number is not a number is refused too,
not skipped), and puts the newest item first. The download address is the file's name alone: Sparkle resolves it against the
feed's own address, so no host is written here. The script only reads and writes the one feed file it is given.
Standard library only; Python 3.8 or newer (it runs on the Mac's own python3)."""

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from email.utils import formatdate
from pathlib import Path

SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
ET.register_namespace("sparkle", SPARKLE)
_SIGNATURE_COMMENTS = re.compile(r"<!--\s*sparkle-(?:signatures|sign-warning):.*?-->", re.S)


def q(name: str) -> str:
    return "{%s}%s" % (SPARKLE, name)


def strip_signature(text: str) -> str:
    return _SIGNATURE_COMMENTS.sub("", text)


def load(path: Path, title: str) -> ET.ElementTree:
    if path.exists():
        return ET.ElementTree(ET.fromstring(strip_signature(path.read_text(encoding="utf-8"))))
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = title.split(" ")[0] or "Midstory"
    return ET.ElementTree(rss)


def _build_key(build: str):
    """A build number as a tuple of integers (Sparkle compares dotted numbers part by part), or None if it is not one."""
    if re.fullmatch(r"[0-9]+(\.[0-9]+)*", build or ""):
        return tuple(int(part) for part in build.split("."))
    return None


def add(path: Path, args: argparse.Namespace) -> None:
    tree = load(path, args.title)
    root = tree.getroot()
    channel = root.find("channel")
    if channel is None:
        raise SystemExit("appcast: %s has no <channel>" % path)
    # A build number must rise: Sparkle offers an update only to a higher one, so a lower or equal number would never reach anyone.
    # The one exception is running the same release again (same version and build), which replaces its own item.
    new_key = _build_key(args.build)
    if new_key is None:
        raise SystemExit("appcast: the build number %r must be whole numbers joined by dots (like 12 or 1.4.2)" % args.build)
    for old in channel.findall("item"):
        old_build = old.findtext(q("version")) or ""
        if old_build == args.build and (old.findtext(q("shortVersionString")) or "") == args.version:
            channel.remove(old)
            continue
        old_key = _build_key(old_build)
        if old_key is None:
            # Skipping it would let a new build slip under an item whose number cannot be compared.
            raise SystemExit(
                "appcast: an item already in the feed (version %r) has the build number %r, which is not whole numbers joined by dots, "
                "so the build number cannot be checked to rise. Fix or remove that item by hand."
                % (old.findtext(q("shortVersionString")) or "", old_build)
            )
        if old_key >= new_key:
            raise SystemExit(
                "appcast: build %s is not higher than build %s already in the feed; a build number must rise with every release"
                % (args.build, old_build)
            )
    item = ET.Element("item")
    ET.SubElement(item, "title").text = args.title
    ET.SubElement(item, "pubDate").text = args.date or formatdate(usegmt=True)
    ET.SubElement(item, q("version")).text = args.build
    ET.SubElement(item, q("shortVersionString")).text = args.version
    ET.SubElement(item, q("minimumSystemVersion")).text = args.min_os
    ET.SubElement(
        item,
        "enclosure",
        {"url": args.file, "length": str(args.length), "type": "application/octet-stream", q("edSignature"): args.signature},
    )
    position = list(channel).index(channel.find("item")) if channel.find("item") is not None else len(channel)
    channel.insert(position, item)
    ET.indent(tree, space="  ") if hasattr(ET, "indent") else None
    tree.write(path, encoding="utf-8", xml_declaration=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("strip")
    s.add_argument("feed", type=Path)
    a = sub.add_parser("add")
    a.add_argument("feed", type=Path)
    a.add_argument("--title", required=True)
    a.add_argument("--version", required=True)
    a.add_argument("--build", required=True)
    a.add_argument("--length", required=True, type=int)
    a.add_argument("--signature", required=True)
    a.add_argument("--file", required=True)
    a.add_argument("--min-os", default="14.0")
    a.add_argument("--date", default="")
    args = p.parse_args(argv)
    if args.cmd == "strip":
        args.feed.write_text(strip_signature(args.feed.read_text(encoding="utf-8")), encoding="utf-8")
    else:
        add(args.feed, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

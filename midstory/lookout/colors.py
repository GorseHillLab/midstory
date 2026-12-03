"""Card colours for the Lookout's console look: the roll, the 16-colour table, and the saved choices.

A scheme is a dict of role -> index into the 16 CGA colours. A card's colours follow its source: the key `from:<module>` on the
Waiting page (every card from one job shares a scheme, on every device) and `page:<name>` on the other pages. The choices live in
`<home>/state/card-colors.json`; `/colors.css` turns them into one CSS rule per key, built only from the table below (never from a
string in the file), so nothing a person or a file supplies can reach the style sheet.

Text mode allowed only the first 8 colours as backgrounds, so screen, title bar, dialog, list, button and input backgrounds come
from those. Text keeps a contrast of 4.5 or more against its background, accents 3, frames 2. The error box keeps a red
background in every scheme.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import stat
import threading
from pathlib import Path

from midstory.asks import _MODULE
from midstory.storage.fsio import write_atomic

CGA = (
    "#000000", "#0000aa", "#00aa00", "#00aaaa", "#aa0000", "#aa00aa", "#aa5500", "#aaaaaa",
    "#555555", "#5555ff", "#55ff55", "#55ffff", "#ff5555", "#ff55ff", "#ffff55", "#ffffff",
)
BACKGROUNDS = tuple(range(8))
RED = 4  # the error box's background in every scheme

# CSS role variable -> the scheme's key for it (the roles are named in static/lookout.css and docs/design/console-look.md)
ROLES = {
    "s-bg": "s", "s-fg": "sf", "s-hi": "sh", "s-acc": "sa", "s-dim": "sd",
    "b-bg": "b", "b-fg": "bf", "b-hi": "bh",
    "d-bg": "d", "d-fg": "df", "d-fr": "dr", "d-hi": "dh",
    "l-bg": "l", "l-fg": "lf", "l-hi": "lh", "l-acc": "la", "l-dim": "ld", "l-del": "ldel", "l-add": "ladd",
    "t-bg": "t", "t-fg": "tf", "t-def": "tdef", "t-hot": "thot",
    "n-bg": "n", "n-fg": "nf",
    "e-fg": "ef",
    "in-bg": "ib", "in-fg": "inf",
}
FIELDS = tuple(ROLES.values())
_BACKGROUND_FIELDS = ("s", "b", "d", "l", "t", "n", "ib")
# (field, background field, minimum contrast): what the roll promises, and what the tests check
FLOORS = (
    ("sf", "s", 4.5), ("sh", "s", 3), ("sa", "s", 3), ("sd", "s", 3),
    ("bf", "b", 4.5), ("bh", "b", 3),
    ("df", "d", 4.5), ("dr", "d", 2), ("dh", "d", 3),
    ("lf", "l", 4.5), ("lh", "l", 3), ("la", "l", 3), ("ld", "l", 3), ("ldel", "l", 3), ("ladd", "l", 3),
    ("tf", "t", 4.5), ("tdef", "t", 4.5), ("thot", "t", 3),
    ("nf", "n", 4.5), ("inf", "ib", 4.5),
)

PAGES = {  # the page keys: name -> path
    "waiting": "/", "today": "/today", "status": "/status", "changes": "/changes", "jobs": "/jobs",
    "sources": "/sources", "privacy": "/privacy", "setup": "/setup", "voice": "/voice",
}
MAX_KEYS = 200
_MAX_BYTES = 256 * 1024
_KEY = re.compile(r"(?:from:[A-Za-z0-9][A-Za-z0-9_.-]{0,59}|page:[a-z]{1,20})")
_lock = threading.Lock()


class ColorsFull(Exception):
    """200 sources and pages already have their own colours."""


def valid_key(key: object) -> bool:
    """A key that may be rolled or reset: `from:<module>` (a module id as the asks accept it) or `page:<page name>`."""
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        return False
    if key.startswith("page:"):
        return key[5:] in PAGES
    return _MODULE.match(key[5:]) is not None


def class_name(key: str) -> str:
    """The CSS class for a key: its first 12 hex of sha256, so the raw key never appears in a page or a style sheet."""
    return "cc-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------------------------------------------- the roll


def _lum(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: int, b: int) -> float:
    x, y = _lum(CGA[a]), _lum(CGA[b])
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def roll(rng: random.Random | None = None) -> dict[str, int]:
    """A new scheme, from the roll in docs/design/console-mockup.html. `rng` makes it repeatable for tests."""
    rng = rng or random.SystemRandom()

    def bg(*no: int) -> int:
        return rng.choice([c for c in BACKGROUNDS if c not in no])

    def fg(back: int, floor: float, *no: int) -> int:
        ok = [c for c in range(16) if c != back and c not in no and contrast(c, back) >= floor]
        if ok:
            return rng.choice(ok)
        return 15 if contrast(15, back) > contrast(0, back) else 0

    s = bg()
    sf = fg(s, 4.5)
    sh = fg(s, 3, sf)
    sa = fg(s, 3, sf, sh)
    sd = fg(s, 3, sf)
    b = bg(s)
    bf = fg(b, 4.5)
    bh = fg(b, 3, bf)
    d = bg(s)
    df = fg(d, 4.5)
    dr = fg(d, 2, df)
    dh = fg(d, 3, df)
    l = bg(d, s)  # noqa: E741 - the roles' own letters
    lf = fg(l, 4.5)
    lh = fg(l, 3, lf)
    la = fg(l, 3, lf, lh)
    ld = fg(l, 3, lf)
    ldel = fg(l, 3, lf)
    ladd = fg(l, 3, lf, ldel)
    t = bg(d, s)  # a button sits on a dialog, and on the bare screen (a note's page); the mockup only had the dialog
    tf = fg(t, 4.5)
    tdef = fg(t, 4.5, tf)
    thot = fg(t, 3, tf, tdef)
    n = bg(d, t)
    nf = fg(n, 4.5)
    ib = bg(s, d)  # an input line sits in a dialog (the reply) and on the screen
    inf = fg(ib, 4.5)
    ef = fg(RED, 4.5)
    return {
        "s": s, "sf": sf, "sh": sh, "sa": sa, "sd": sd, "b": b, "bf": bf, "bh": bh, "d": d, "df": df, "dr": dr, "dh": dh,
        "l": l, "lf": lf, "lh": lh, "la": la, "ld": ld, "ldel": ldel, "ladd": ladd, "t": t, "tf": tf, "tdef": tdef,
        "thot": thot, "n": n, "nf": nf, "ef": ef, "ib": ib, "inf": inf,
    }


def attribute(scheme: dict[str, int]) -> str:
    """The screen's DOS attribute byte, as two hex digits: background, then text ("4E" is yellow on red)."""
    return f"{scheme['s'] * 16 + scheme['sf']:02X}"


def valid_scheme(scheme: object) -> bool:
    if not isinstance(scheme, dict) or set(scheme) != set(FIELDS):
        return False
    if any(type(v) is not int or not 0 <= v < 16 for v in scheme.values()):
        return False
    return all(scheme[f] in BACKGROUNDS for f in _BACKGROUND_FIELDS)


# ----------------------------------------------------------------------------------------------------- saved choices


def _file(home: Path) -> Path:
    return Path(home) / "state" / "card-colors.json"


def _read_file(path: Path) -> bytes:
    """The file's bytes, read through one open: never through a symlink, never blocking on a pipe, only a regular file, and
    never more than the limit (a file over it raises `ValueError`, like a tampered one)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(_MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > _MAX_BYTES:
        raise ValueError("too large")
    return data


def load(home: Path) -> dict[str, dict[str, int]]:
    """The saved schemes, key -> scheme. A missing, unreadable, oversized or tampered file gives nothing (standard colours);
    an entry with a bad key, an unknown role or a value outside 0 to 15 is dropped and the others stay."""
    try:
        data = json.loads(_read_file(_file(home)))
    except (OSError, ValueError, RecursionError):
        return {}
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict) or len(keys) > MAX_KEYS:
        return {}
    return {k: dict(v) for k, v in keys.items() if valid_key(k) and valid_scheme(v)}


def _store(home: Path, schemes: dict[str, dict[str, int]]) -> None:
    folder = Path(home) / "state"
    folder.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"schema": 1, "keys": schemes}, indent=1, sort_keys=True) + "\n"
    write_atomic(_file(home), body.encode("utf-8"), 0o600)


def set_scheme(home: Path, key: str, scheme: dict[str, int]) -> None:
    """Save a key's scheme. Refuses a bad key or scheme (nothing is written), and a 201st key (`ColorsFull`)."""
    if not valid_key(key) or not valid_scheme(scheme):
        raise ValueError("not a colour key or scheme")
    with _lock:
        schemes = load(home)
        if key not in schemes and len(schemes) >= MAX_KEYS:
            raise ColorsFull
        schemes[key] = dict(scheme)
        _store(home, schemes)


def reset(home: Path, key: str | None = None) -> None:
    """Back to standard colours for one key, or for every key when `key` is None."""
    with _lock:
        schemes = load(home)
        if key is None:
            schemes = {}
        elif key in schemes:
            del schemes[key]
        elif not _file(home).exists():
            return
        _store(home, schemes)


# ------------------------------------------------------------------------------------------------------ the style sheet


def css(schemes: dict[str, dict[str, int]]) -> str:
    """One rule per saved key, `.cc-<12 hex>{--role:#colour;...}`; every value is a lookup in `CGA`."""
    rules = []
    for key in sorted(schemes):
        scheme = schemes[key]
        if not valid_key(key) or not valid_scheme(scheme):
            continue
        parts = [f"--{role}:{CGA[scheme[field]]}" for role, field in ROLES.items()]
        parts.append(f"--e-bg:{CGA[RED]}")
        parts.append(f"--sh:{CGA[8] if scheme['s'] == 0 else CGA[0]}")  # a black screen needs a grey shadow to show
        parts.append(f"--tsh:{CGA[8] if scheme['d'] == 0 else CGA[0]}")
        rules.append(f".{class_name(key)}{{{';'.join(parts)}}}")
    return "/* Card colours: one rule per source or page, from state/card-colors.json. */\n" + "\n".join(rules) + ("\n" if rules else "")

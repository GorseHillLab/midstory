#!/usr/bin/env python3
"""leakscan: stop anything that identifies a real person, employer, account, house or
machine from entering this repository. Standard library only; runs on Python 3.9+.

Modes (exactly one):
  --pre-push [REMOTE URL]
                    read git's pre-push stdin; scan the files, message, author and committer of
                    every commit the remote lacks. Only REMOTE's own refs count as published:
                    a remote with no refs (a first push) gets the whole history scanned
  --tree [REV]      scan a committed tree (default HEAD)
  --worktree        scan tracked and untracked-not-ignored files on disk
  --paths FILE...   scan the given files (directories are walked)

Flags:
  --generic-only    skip the private names file (for CI)
  --no-identity     skip the commit author/committer email check (for CI)
  --dates           with --pre-push: author and committer dates must carry the offset +0000 (off by default;
                    turn it on in the hook by adding --dates, once history has been rewritten to match)

Exit codes: 0 clean, 1 findings, 2 error.

Output: one line per finding, `path:line: rule-id: detail`, then a count. Names-file terms
are never printed: a names finding shows the path, line, category and names-file line only.

Exceptions for generic rules live in a tracked `.leakscan-allow` file, one entry per line:
`path rule-id  # reason` (path may be a glob). Names findings cannot be allowed.
An entry may name one exact version of a file, `path@BLOB rule-id  # reason`, where BLOB is the
40-character id `git hash-object` gives that content. It covers that content only: an old version
that was reviewed can go out with the history, while any change to the file is scanned as usual.
With --pre-push, the pushed tip's `.leakscan-allow` applies to every commit being pushed.
"""
import argparse
import base64
import binascii
import fnmatch
import hashlib
import html
import os
import re
import string
import struct
import subprocess
import sys
import unicodedata
import urllib.parse

ALLOW_FILE = ".leakscan-allow"
DEFAULT_NAMES = os.path.join("~", ".config", "midstory-dev", "names.txt")
ZERO_SHA = "0" * 40


class ScanError(Exception):
    """A problem that stops the scan (exit 2). Messages must never contain a names-file term."""


# --------------------------------------------------------------------------- names

_ALNUM_RUN = re.compile(r"[^\W_]*")
_WORD_START = re.compile(r"(?<![^\W_])[^\W_]+")
_ASCII_ALNUM = string.ascii_letters + string.digits


def _reaches_ascii(ch):
    """True if `ch` (non-ASCII) equals some ASCII letter or digit under re.IGNORECASE (e.g. the Kelvin sign)."""
    rx = re.compile(re.escape(ch), re.IGNORECASE)
    return any(rx.fullmatch(a) for a in _ASCII_ALNUM)


# --------------------------------------------------------------------------- disguised text

_CONFUSABLES = str.maketrans({
    # Cyrillic and Greek letters that look like Latin ones
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0443": "y", "\u0445": "x",
    "\u0456": "i", "\u0458": "j", "\u0455": "s", "\u0501": "d", "\u04bb": "h", "\u04cf": "l", "\u0261": "g",
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M", "\u041d": "H", "\u041e": "O",
    "\u0420": "P", "\u0421": "C", "\u0422": "T", "\u0425": "X", "\u0406": "I", "\u0408": "J", "\u0405": "S",
    "\u03bf": "o", "\u03bd": "v", "\u03c1": "p", "\u03b9": "i", "\u03c5": "u", "\u03ba": "k", "\u03b1": "a",
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0397": "H", "\u0399": "I", "\u039a": "K", "\u039c": "M",
    "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T", "\u03a7": "X", "\u03a5": "Y", "\u0396": "Z",
})
_ESC_U = re.compile(r"\\u\{([0-9A-Fa-f]{1,6})\}|\\u([0-9A-Fa-f]{4})|\\x([0-9A-Fa-f]{2})")
_B64_TOKEN = re.compile(r"(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{8,}={0,2}(?![A-Za-z0-9+/_\-])")


def fold_accents(text):
    """Letters without their accents (NFKD, combining marks dropped, composed again)."""
    d = unicodedata.normalize("NFKD", text)
    return unicodedata.normalize("NFC", "".join(c for c in d if not unicodedata.combining(c)))


def _unescape_code(m):
    n = m.group(1) or m.group(2) or m.group(3)
    try:
        return chr(int(n, 16))
    except (ValueError, OverflowError):
        return m.group(0)


def _b64_text(token):
    t = token.rstrip("=").replace("-", "+").replace("_", "/")
    if len(t) % 4 == 1 or not (re.search(r"[A-Z]", token) or re.search(r"\d", token)):
        return None
    try:
        raw = base64.b64decode(t + "=" * (-len(t) % 4))
    except (binascii.Error, ValueError):
        return None
    if len(raw) >= 4 and all(32 <= b < 127 for b in raw):
        return raw.decode("ascii")
    return None


def disguise_line(line):
    """The line again with common disguises undone: HTML entities, %-escapes, \\u and \\x escapes, full-width and
    other compatibility letters (NFKC), invisible characters, look-alike letters and accents; any base64 word that
    decodes to plain text is appended. Returns the line itself when nothing changes."""
    out = line
    if "&" in out:
        out = html.unescape(out)
    if "%" in out:
        out = urllib.parse.unquote(out, errors="replace")
    if "\\" in out:
        out = _ESC_U.sub(_unescape_code, out)
    if not out.isascii():
        out = unicodedata.normalize("NFKC", out)
        out = "".join(c for c in out if unicodedata.category(c) != "Cf")
        out = out.translate(_CONFUSABLES)
        out = fold_accents(out)
    if len(line) >= 8:
        extra = []
        for i, m in enumerate(_B64_TOKEN.finditer(line)):
            if i >= 30:
                break
            dec_ = _b64_text(m.group(0))
            if dec_:
                extra.append(dec_)
        if extra:
            out = out + " " + " ".join(extra)
    return out.replace("\r", "").replace("\n", " ").replace("\u2028", " ").replace("\u2029", " ")


def disguise_view(text):
    """Line-for-line copy of `text` with disguises undone, or None if it would read the same."""
    lines = text.split("\n")
    new = [disguise_line(l) for l in lines]
    if new == lines:
        return None
    return "\n".join(new)


def name_variants(words):
    """Extra word lists a term is also matched as: joined with no separator (two or more words) and without accents."""
    forms = [list(words)]
    if len(words) >= 2:
        forms.append(["".join(words)])
    for w in list(forms):
        f = [fold_accents(x) for x in w]
        if f != w:
            forms.append(f)
    return forms[1:]


class Names:
    """All terms are matched exactly as one big alternation would (leftmost match, first listed term wins,
    case-insensitive, whole-word), but terms are grouped by their first word so each word of the scanned text
    is tried against a handful of terms instead of thousands."""

    SEP = r"(?:[ \t]*\r?\n[ \t]*(?:(?:#+|//|>+|\*|;|--)[ \t]*)?|[ \t_\-.]{1,3})"

    def __init__(self, terms):
        # terms: list of (words, category, names_file_line). Each term is also matched joined with no separator
        # (FirstLast) and without accents; those extra forms are pseudo-terms pointing back at the real one.
        terms = list(terms)
        self.orig = list(range(len(terms)))
        for i, (words, cat, ln) in enumerate(list(terms)):
            for extra in name_variants(words):
                terms.append((extra, cat, ln))
                self.orig.append(i)
        self.meta = [(cat, ln) for _w, cat, ln in terms]
        self.bodies = [self.SEP.join(re.escape(w) for w in words) for words, _c, _l in terms]
        self.keys = [_ALNUM_RUN.match(words[0]).group(0) for words, _c, _l in terms]
        self.by_key = {}      # lower-cased all-ASCII leading word -> term indexes
        self.by_len = {}      # leading-word length -> term indexes (used for text words with non-ASCII letters)
        self.general = []     # keyed terms an all-ASCII text word could match without equalling their key
        self.punct = []       # terms starting with a non-letter, non-digit
        reach = {}
        for i, key in enumerate(self.keys):
            if not key:
                self.punct.append(i)
                continue
            self.by_len.setdefault(len(key), []).append(i)
            if key.isascii():
                self.by_key.setdefault(key.lower(), []).append(i)
            else:
                for c in set(key):
                    if not c.isascii() and c not in reach:
                        reach[c] = _reaches_ascii(c)
                if any(reach.get(c) for c in key):
                    self.general.append(i)
        self._cache = {}
        self._compile(self.punct)    # surface a bad pattern now, as one big compile would have
        if self.general:
            self._compile(self.general)

    def _compile(self, idxs):
        ck = tuple(idxs)
        rx = self._cache.get(ck)
        if rx is None:
            parts = ["(?P<n%d>%s)" % (i, self.bodies[i]) for i in idxs]
            try:
                rx = re.compile(r"(?<![^\W_])(?:%s)(?![^\W_])" % "|".join(parts), re.IGNORECASE)
            except re.error:
                raise ScanError("could not compile the names file into a pattern")
            self._cache[ck] = rx
        return rx

    def _rx_for_word(self, word):
        if word.isascii():
            idxs = self.by_key.get(word.lower())
            if idxs is None:
                idxs = ()
            if self.general:
                idxs = sorted(set(idxs) | set(self.general))
            if not idxs:
                return None
            return self._compile(idxs)
        idxs = self.by_len.get(len(word))
        if not idxs:
            return None
        return self._compile(sorted(set(idxs) | set(self.general)))

    def _matches(self, text):
        """Non-overlapping (start, end, term index), the same ones a single alternation's finditer gives."""
        cands = []
        for m in _WORD_START.finditer(text):
            rx = self._rx_for_word(m.group(0))
            if rx is not None:
                mm = rx.match(text, m.start())
                if mm:
                    cands.append((m.start(), mm.end(), int(mm.lastgroup[1:])))
        if self.punct:
            rx = self._compile(self.punct)
            pos = 0
            while pos <= len(text):
                mm = rx.search(text, pos)
                if not mm:
                    break
                cands.append((mm.start(), mm.end(), int(mm.lastgroup[1:])))
                pos = mm.start() + 1
            cands.sort(key=lambda c: c[0])
        out, last = [], 0
        for start, end, idx in cands:
            if start >= last:
                out.append((start, end, idx))
                last = end
        return out

    def _redact_one(self, text):
        text = unicodedata.normalize("NFC", text)
        parts, last = [], 0
        for start, end, _idx in self._matches(text):
            parts.append(text[last:start])
            parts.append("[name]")
            last = end
        parts.append(text[last:])
        return "".join(parts)

    def redact(self, text):
        """Return text with every match replaced by [name] (for printing paths safely)."""
        view = disguise_view(text)
        if view is not None and self._matches(unicodedata.normalize("NFC", view)):
            return self._redact_one(view)
        return self._redact_one(text)

    def _scan_one(self, text, seen):
        text = unicodedata.normalize("NFC", text)
        for start, _end, idx in self._matches(text):
            line = text.count("\n", 0, start) + 1
            key = (line, self.orig[idx])
            if key in seen:
                continue
            seen.add(key)
            cat, nl = self.meta[idx]
            yield line, cat, nl

    def scan(self, text):
        """Yield (line, category, names_file_line) for each match, in the text as written and again with
        disguises undone. Never yields the term."""
        seen = set()
        for hit in self._scan_one(text, seen):
            yield hit
        view = disguise_view(text)
        if view is not None:
            for hit in self._scan_one(view, seen):
                yield hit


def load_names(path):
    path = os.path.expanduser(path)
    try:
        st = os.stat(path)
    except OSError:
        raise ScanError("names file not found or unreadable: %s (use --generic-only to skip it)" % path)
    if not os.path.isfile(path):
        raise ScanError("names file is not a regular file: %s" % path)
    if st.st_mode & 0o077:
        raise ScanError("names file is readable by group or others; run: chmod 600 %s" % path)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw_lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        raise ScanError("names file could not be read as UTF-8 text: %s" % path)
    terms = []
    cat = "uncategorised"
    for n, raw in enumerate(raw_lines, 1):
        s = raw.strip()
        if not s:
            continue
        if s.startswith("#"):
            cat = s.lstrip("#").strip() or "uncategorised"
            continue
        s = unicodedata.normalize("NFC", s)
        words = [w for w in re.split(r"[\s_\-]+", s) if w]
        if words:
            terms.append((words, cat, n))
    if not terms:
        raise ScanError("names file has no terms: %s (an empty file would scan nothing)" % path)
    return Names(terms)


# --------------------------------------------------------------------------- generic rules

_WHO = r"([^/\\\s\"'`<>:;,)\]}]*)"
HOME_RE = re.compile(r"(?<![\w.\-])/(?:Users|home)/" + _WHO)
# the same folders reached other ways: WSL drives, ostree systems, Windows drive letters, mounted disks, ~name
HOME_RES = [
    HOME_RE,
    re.compile(r"(?<![\w.\-])/(?:mnt/[A-Za-z]|c|d|var)/(?:Users|home)/" + _WHO, re.IGNORECASE),
    re.compile(r"(?<![\w])[A-Za-z]:(?:\\+|/+)Users(?:\\+|/+)" + _WHO, re.IGNORECASE),
    re.compile(r"(?<![\w.\-])/Volumes/" + _WHO),
    re.compile(r"(?<![\w~$/.\-])~([A-Za-z][\w.\-]*)(?=/)"),
]
HOME_OK = {"you", "user", "me", "example", "name", "username", "yourname", "your-name",
           "public", "default", "shared"}

DOTTED_RE = re.compile(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3})(?![\w]|\.\d)")
TSNET_RE = re.compile(r"(?<![\w.\-])(?:[A-Za-z0-9\-]+\.)+ts\.net(?![\w\-])", re.IGNORECASE)

EMAIL_RE = re.compile(
    r"(?<![\w.%+\-])([A-Za-z0-9][A-Za-z0-9._%+\-]*)@"
    r"([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})")

# ssh/scp/rsync/sftp destinations (`user@host`, host with no dot), and scp-style `user@host:path` anywhere
SSH_LINE_RE = re.compile(r"(?<![\w\-])(?:ssh|scp|sftp|rsync|mosh)(?![\w\-])")
DEST_RE = re.compile(r"(?<![\w.%+\-])([A-Za-z0-9_][\w.\-]*)@([A-Za-z0-9][\w\-]*)(?![\w.@\-])")
SCP_RE = re.compile(r"(?<![\w.%+\-])([A-Za-z0-9_][\w.\-]*)@([A-Za-z0-9][\w\-]*):(?=[~/.]|[\w\-]+/)")
DEST_USER_OK = {"user", "username", "you", "me", "name", "yourname", "your-name", "someone", "foo", "bar", "alice",
                "bob", "pat", "dev"}
DEST_HOST_OK = {"host", "hostname", "server", "remote", "example", "localhost", "yourhost", "your-host",
                "yourserver", "your-server", "myserver", "my-server", "machine", "box", "remotehost", "remote-host"}
# names that end like a home network's: foo.local, foo.lan, foo.internal, foo.home.arpa
LOCALNET_RE = re.compile(
    r"(?<![\w.\-@/])((?:[A-Za-z0-9][A-Za-z0-9\-]*\.)+(?:local|lan|internal|home\.arpa))(?![\w\-]|\.\w)",
    re.IGNORECASE)
LOCALNET_OK_FIRST = {"threading", "self", "cls", "this", "os", "sys", "ctx", "args", "kwargs", "claude", "settings", "env",
                     "config", "example", "test", "tests", "foo", "bar", "name", "host", "hostname", "server"}
# default machine names: a first name before MacBook, iMac, iPhone and the like, or a Windows DESKTOP-/LAPTOP- name
MACHINE_RE = re.compile(
    r"(?<![\w])([A-Za-z0-9][A-Za-z0-9]*)-(?:MacBook|iMac|Mac-?mini|Mac-?Studio|Mac-?Pro|iPhone|iPad|ThinkPad|Surface)"
    r"(?![A-Za-z])[\w\-]*"
    r"|(?<![\w])([A-Z][A-Za-z]+)['\u2019]s[ \t]+(?:MacBook|iMac|Mac[ \t]+mini|Mac[ \t]+Studio|iPhone|iPad)(?![A-Za-z])"
    r"|(?<![\w])(?:DESKTOP|LAPTOP)-[A-Z0-9]{7}(?![\w])")
MACHINE_OK_FIRST = {"your", "my", "the", "example", "name", "hostname", "user", "foo", "apple", "a", "an"}

PRIVKEY_RE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
TOKEN_RES = [
    ("sk-ant-", re.compile(r"(?<![A-Za-z0-9])sk-ant-[A-Za-z0-9_\-]{8,}")),
    ("sk-", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}")),
    ("ghp_", re.compile(r"(?<![A-Za-z0-9])ghp_[A-Za-z0-9]{16,}")),
    ("gho_", re.compile(r"(?<![A-Za-z0-9])gho_[A-Za-z0-9]{16,}")),
    ("github_pat_", re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{16,}")),
    ("xox", re.compile(r"(?<![A-Za-z0-9])xox[abpr]-[A-Za-z0-9\-]{10,}")),
    ("AKIA", re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("AIza", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{30,}")),
]
HEX_RE = re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{40,}(?![0-9A-Za-z])")
B64_RE = re.compile(r"(?<![A-Za-z0-9+/_\-=])[A-Za-z0-9+/_\-]{60,}={0,2}(?![A-Za-z0-9+/_\-])")
HASH_PREFIXES = ("sha256:", "sha512:", "sha256-", "sha384-", "sha512-", "sha256=", "sha512=")
LOCK_NAMES = {"uv.lock", "poetry.lock", "package-lock.json", "cargo.lock", "pipfile.lock",
              "yarn.lock", "pnpm-lock.yaml"}

PHONE_NA_RE = re.compile(
    r"(?<![\w.\-+/])(?:\+?1[ .\-])?(?:\([2-9]\d{2}\)[ .\-]?|[2-9]\d{2}[ .\-])\d{3}[ .\-]\d{4}"
    r"(?![\w\-]|\.\d)")
PHONE_INTL_RE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .\-]?\(?\d{1,4}\)?){2,5}(?![\w])")

# national phone formats with no +: 020 7946 0958, 01632 960123
PHONE_NAT_RE = re.compile(r"(?<![\w.\-+/])0\d{2,4}[ .\-]\d{3,4}[ .\-]?\d{3,4}(?![\w\-]|\.\d)")
# numbers Ofcom reserves for drama use
PHONE_NAT_FICTION = ("02079460", "07700900", "01632960", "03069990", "0161496", "0191498", "0113496", "0114496",
                     "0115496", "0116496", "0117496", "0118496", "0121496", "0131496", "02896496", "02920180")

US_STATES = ("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC "
             "ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR GU VI").split()
ZIP_RE = re.compile(r"(?<![\w])(?:" + "|".join(US_STATES) + r")[ \t]*,?[ \t]+(\d{5}(?:-\d{4})?)(?![\w\-]|\.\d)")
ZIP_OK = {"00000", "12345", "54321", "99999", "11111", "90210"}
UK_POSTCODE_RE = re.compile(r"(?<![\w])[A-Z]{1,2}\d[A-Z\d]?[ ]\d[A-Z]{2}(?![\w])")
CA_POSTCODE_RE = re.compile(r"(?<![\w])[ABCEGHJ-NPRSTVXY]\d[A-CEGHJ-NPRSTV-Z][ ]\d[A-CEGHJ-NPRSTV-Z]\d(?![\w])")
POSTCODE_OK = {"A1 1AA", "AA1 1AA", "AA11 1AA", "A11 1AA", "X1 1XX", "XX1 1XX", "XX11 1XX", "A1A 1A1", "X1X 1X1"}

URL_RE = re.compile(r"(?<![\w])(?:https?|wss?|ftp|sftp)://(?:[^/\s@]*@)?([A-Za-z0-9][A-Za-z0-9.\-]*\.[A-Za-z]{2,})(?::\d+)?")
# hosts the project really uses; reserved example/test names are always fine
URL_HOSTS_OK = ("example.com", "example.org", "example.net", "localhost", "127.0.0.1", "0.0.0.0",
                "api.wisprflow.ai", "lokalbot.com", "ntfy.sh", "astral.sh", "claude.com", "claude.ai", "anthropic.com",
                "pypi.org", "pythonhosted.org", "www.apple.com", "www.w3.org", "www.python.org", "tailscale.com")
URL_TLDS_OK = ("example", "test", "invalid", "localhost")
# The one github.com address allowed: a file uploaded to GitHub (the README's demo video), whose path is a random id that names
# no one. Exactly https, the bare host, the id and nothing after it but the end of the address. Every other github.com address
# still counts (they usually carry a username).
GITHUB_UPLOAD_RE = re.compile(r"https://github\.com/user-attachments/assets/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
                              r"-[0-9a-f]{12}(?=$|[\s)\]\"'>,;]|\.(?:\s|$))")


# The project's invented tailnets, exact literals only: <name>.tail0000.ts.net, <name>.tail1111.ts.net, <name>.example.ts.net.
RESERVED_TAILNETS = ("tail0000", "tail1111", "example")


def reserved_tailnet(host):
    """True for a host that is exactly <one or more labels>.<reserved tailnet>.ts.net and nothing more."""
    labels = host.lower().rstrip(".").split(".")
    return len(labels) >= 4 and labels[-2:] == ["ts", "net"] and labels[-3] in RESERVED_TAILNETS \
        and all(re.fullmatch(r"[a-z0-9][a-z0-9\-]*", x) for x in labels[:-3])


def url_ok(host):
    h = host.lower().rstrip(".")
    if reserved_tailnet(h):
        return True
    if h.rsplit(".", 1)[-1] in URL_TLDS_OK:
        return True
    return any(h == ok or h.endswith("." + ok) for ok in URL_HOSTS_OK)


STREET_RE = re.compile(
    r"(?<![\w$#.,/\-])(\d{1,6})[ \t]+((?:[A-Z][A-Za-z'\-]*[ \t]+){1,3}?)"
    r"(?i:(St|Street|Rd|Road|Ave|Avenue|Lane|Ln|Dr|Drive|Blvd|Boulevard|Way|Ct|Court|Hwy|Highway))\b")
STREET_OK = {"example", "main", "elm", "maple", "oak", "sample"}

SESSION_LINE_RE = re.compile(r"^[ \t>*\-]*Claude-Session:", re.IGNORECASE)
SESSION_URL_RE = re.compile(r"claude\.ai/code/session_", re.IGNORECASE)


def mask(s):
    return "%s...(%d chars)" % (s[:4], len(s))


def email_ok(local, domain):
    d = domain.lower()
    for ok in ("example.com", "example.org", "example.net"):
        if d == ok or d.endswith("." + ok):
            return True
    # A GitHub noreply address carries a username: fine as a commit identity (checked by leakscan.allowedEmail),
    # never in file contents or messages.
    return d == "anthropic.com" and local.lower() == "noreply"


def classify_ip(text):
    try:
        a, b, _c, _d = [int(x) for x in text.split(".")]
    except ValueError:
        return None
    if any(int(x) > 255 for x in text.split(".")):
        return None
    if a == 100 and 64 <= b <= 127:
        return "tailnet (CGNAT 100.64/10) address"
    if a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168):
        return "private network address"
    return None


def scan_line(line, basename):
    """Return a list of (rule, detail) for one line of text."""
    out = []
    if "/" in line or "\\" in line:
        for rx in HOME_RES:
            for m in rx.finditer(line):
                who = m.group(1)
                low = who.lower()
                if not who or low in HOME_OK or who[0] in "<$.{%~" or who.startswith("..."):
                    continue
                out.append(("home-path", "home folder path %s" % m.group(0)))
    if "." in line:
        for m in TSNET_RE.finditer(line):
            if reserved_tailnet(m.group(0)) and not re.match(r"\.[A-Za-z0-9]", line[m.end():m.end() + 2]):
                continue   # an invented tailnet, and not the front of a longer host
            out.append(("tailnet", "tailnet name %s" % m.group(0)))
        for m in DOTTED_RE.finditer(line):
            kind = classify_ip(m.group(1))
            if kind:
                out.append(("tailnet", "%s %s" % (kind, m.group(1))))
    if "@" in line:
        for m in EMAIL_RE.finditer(line):
            if not email_ok(m.group(1), m.group(2)):
                out.append(("email", "email address %s" % m.group(0)))
        dests = list(SCP_RE.finditer(line))
        if SSH_LINE_RE.search(line):
            dests += list(DEST_RE.finditer(line))
        for m in dests:   # dotted hosts are the email rule's business
            if m.group(1).lower() in DEST_USER_OK or m.group(2).lower() in DEST_HOST_OK:
                continue
            out.append(("ssh-target", "login target %s" % m.group(0)))
    if "://" in line:
        for m in URL_RE.finditer(line):
            if GITHUB_UPLOAD_RE.match(line, m.start()):
                continue
            if not url_ok(m.group(1)):
                out.append(("web-address", "web address on %s (not in the list of hosts this project uses)" % m.group(1)))
    if "." in line:
        for m in LOCALNET_RE.finditer(line):
            first = m.group(1).split(".", 1)[0].lower()
            if first in LOCALNET_OK_FIRST or "example" in m.group(1).lower():
                continue
            out.append(("local-host", "home-network host name %s" % m.group(1)))
    for m in MACHINE_RE.finditer(line):
        first = (m.group(1) or m.group(2) or "").lower()
        if first in MACHINE_OK_FIRST:
            continue
        out.append(("machine-name", "machine name %s" % m.group(0)))
    if basename.lower() not in LOCK_NAMES:
        if "-----BEGIN" in line and PRIVKEY_RE.search(line):
            out.append(("secret", "private key block"))
        for label, rx in TOKEN_RES:
            for m in rx.finditer(line):
                out.append(("secret", "token shape %s (%s)" % (label, mask(m.group(0)))))
        if len(line) >= 40:
            for m in HEX_RE.finditer(line):
                pre = line[max(0, m.start() - 8):m.start()].lower()
                if pre.endswith(HASH_PREFIXES):
                    continue
                if basename == ALLOW_FILE and pre.endswith("@") and len(m.group(0)) == 40:
                    continue  # an exact-version entry's blob id, `path@BLOB`
                out.append(("secret", "long hex string (%s)" % mask(m.group(0))))
            for m in B64_RE.finditer(line):
                s = m.group(0)
                pre = line[max(0, m.start() - 8):m.start()].lower()
                if pre.endswith(HASH_PREFIXES):
                    continue
                if (re.search(r"[A-Z]", s) and re.search(r"[a-z]", s) and re.search(r"\d", s)
                        and not HEX_RE.fullmatch(s)):
                    out.append(("secret", "long base64-like string (%s)" % mask(s)))
    for m in PHONE_NA_RE.finditer(line):
        digits = re.sub(r"\D", "", m.group(0))
        if digits[-7:-4] == "555" and digits[-4:-2] == "01":
            continue  # the fictional 555-01xx block is reserved for invented numbers
        out.append(("phone", "phone number %s" % m.group(0)))
    if "+" in line:
        for m in PHONE_INTL_RE.finditer(line):
            n = len(re.sub(r"\D", "", m.group(0)))
            if 8 <= n <= 15:
                out.append(("phone", "phone number %s" % m.group(0)))
    if any(ch.isdigit() for ch in line):
        for m in PHONE_NAT_RE.finditer(line):
            digits = re.sub(r"\D", "", m.group(0))
            if digits.startswith(PHONE_NAT_FICTION):
                continue
            out.append(("phone", "phone number %s" % m.group(0)))
        for m in ZIP_RE.finditer(line):
            if m.group(1)[:5] not in ZIP_OK:
                out.append(("postcode", "US ZIP code %s" % m.group(0)))
        for rx in (UK_POSTCODE_RE, CA_POSTCODE_RE):
            for m in rx.finditer(line):
                if m.group(0) not in POSTCODE_OK:
                    out.append(("postcode", "postcode %s" % m.group(0)))
        for m in STREET_RE.finditer(line):
            words = set(w.lower() for w in re.findall(r"[A-Za-z']+", m.group(2)))
            if words & STREET_OK:
                continue
            out.append(("street-address", "street address %s" % m.group(0)))
    if "laude" in line or "LAUDE" in line or "ession" in line:
        if SESSION_LINE_RE.match(line):
            out.append(("session-link", "Claude-Session line"))
        if SESSION_URL_RE.search(line):
            out.append(("session-link", "Claude session URL"))
    return out


DISGUISE_RULES = ("email", "ssh-target", "home-path", "local-host", "machine-name", "tailnet")


def scan_text_generic(text, basename):
    """Yield (line_no, rule, detail)."""
    for i, line in enumerate(text.split("\n"), 1):
        if len(line) < 6:
            continue
        found = scan_line(line, basename)
        for rule, detail in found:
            yield i, rule, detail
        view = disguise_line(line)
        if view != line:
            have = set(found)
            for rule, detail in scan_line(view, basename):
                if rule in DISGUISE_RULES and (rule, detail) not in have:
                    yield i, rule, detail + " (after undoing disguise)"


# --------------------------------------------------------------------------- images

def _u16(buf, off, bo):
    return struct.unpack_from(bo + "H", buf, off)[0]


def _u32(buf, off, bo):
    return struct.unpack_from(bo + "I", buf, off)[0]


def tiff_flags(buf, off):
    """Parse a TIFF/EXIF block at buf[off:]. Return (has_exif_ifd_or_gps, has_gps). May raise."""
    hdr = bytes(buf[off:off + 2])
    if hdr == b"II":
        bo = "<"
    elif hdr == b"MM":
        bo = ">"
    else:
        raise ValueError("no TIFF header")
    if _u16(buf, off + 2, bo) != 42:
        raise ValueError("bad TIFF magic")
    ifd = off + _u32(buf, off + 4, bo)
    n = _u16(buf, ifd, bo)
    gps = exif = False
    for i in range(min(n, 4096)):
        tag = _u16(buf, ifd + 2 + 12 * i, bo)
        if tag == 0x8825:
            gps = True
        elif tag == 0x8769:
            exif = True
    return exif or gps, gps


def find_tiff_blocks(data):
    """Return list of offsets of EXIF TIFF blocks in an image, or [] if none."""
    offs = []
    if data[:2] == b"\xff\xd8":  # JPEG
        i = 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if marker == 0xFF:
                i += 1
                continue
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            if marker == 0xDA:
                break
            seglen = struct.unpack_from(">H", data, i + 2)[0]
            if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
                offs.append(i + 10)
            i += 2 + seglen
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        i = 8
        while i + 8 <= len(data):
            ln = struct.unpack_from(">I", data, i)[0]
            typ = data[i + 4:i + 8]
            if typ == b"eXIf":
                start = i + 8
                if data[start:start + 6] == b"Exif\x00\x00":
                    start += 6
                offs.append(start)
            if typ == b"IEND":
                break
            i += 12 + ln
    elif data[:4] in (b"II*\x00", b"MM\x00*"):  # TIFF
        offs.append(0)
    elif data[4:8] == b"ftyp":  # HEIC / HEIF
        j = data.find(b"Exif\x00\x00")
        while j != -1 and not offs:
            for k in range(j + 6, min(j + 40, len(data) - 4)):
                if data[k:k + 4] in (b"II*\x00", b"MM\x00*"):
                    offs.append(k)
                    break
            j = data.find(b"Exif\x00\x00", j + 6)
    return offs


def image_kind(data):
    if data[:2] == b"\xff\xd8" or data[:8] == b"\x89PNG\r\n\x1a\n" \
            or data[:4] in (b"II*\x00", b"MM\x00*"):
        return True
    return data[4:8] == b"ftyp" and data[8:12] in (
        b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis")


def scan_image(data):
    """Return (gps_detail or None, exif_warning or None)."""
    if b"GPSLatitude" in data or b"GPSLongitude" in data:
        return "GPS metadata (XMP)", None
    try:
        blocks = find_tiff_blocks(data)
    except (struct.error, IndexError):
        return "image metadata could not be parsed", None
    has_exif = False
    for off in blocks:
        try:
            _ex, gps = tiff_flags(data, off)
        except (ValueError, struct.error):
            return "EXIF block could not be parsed", None
        if gps:
            return "GPS location in EXIF", None
        has_exif = True
    if has_exif:
        return None, "image carries EXIF metadata (strip it before committing)"
    return None, None


# --------------------------------------------------------------------------- scanning core

class Scanner:
    def __init__(self, names):
        self.names = names
        self.findings = []   # (path, line, rule, detail)
        self.warnings = []
        self.display = {}    # path -> printable path, when the path itself holds a names term
        self.blob = None     # git blob id of the file being scanned, for exact-version allow entries
        self.finding_blobs = []  # one per finding: the blob id it was found in, or None

    def shown(self, path):
        return self.display.get(path, path)

    def add(self, path, line, rule, detail):
        self.findings.append((path, line, rule, detail))
        self.finding_blobs.append(self.blob)

    def _names_text(self, path, text, line_offset=0):
        if self.names is None:
            return
        for line, cat, nl in self.names.scan(text):
            self.add(path, line + line_offset, "names", "category '%s' (names file line %d)" % (cat, nl))

    def scan_path_name(self, path):
        base = path.rsplit("/", 1)[-1]
        for _i, rule, detail in scan_text_generic(path, base):
            self.add(path, 0, rule, detail + " (in file name)")
        if self.names is not None:
            for _l, cat, nl in self.names.scan(path):
                self.add(path, 0, "names", "category '%s' (names file line %d) (in file name)" % (cat, nl))
                self.display[path] = self.names.redact(path)

    def scan_file(self, path, data):
        self.blob = blob_id(data)
        try:
            self._scan_file(path, data)
        finally:
            self.blob = None

    def _scan_file(self, path, data):
        self.scan_path_name(path)
        text = decode_text(data)
        if text is None:
            # Not text: its contents cannot be read, so it is refused unless `.leakscan-allow` lists it.
            if image_kind(data):
                gps, warn = scan_image(data)
                if gps:
                    self.add(path, 0, "exif-gps", gps)
                if warn:
                    self.warnings.append((path, 0, "exif-warn", warn))
            self.add(path, 0, "binary-file",
                     "binary file whose contents cannot be scanned (list it in %s if it is intended)" % ALLOW_FILE)
            return
        base = path.rsplit("/", 1)[-1]
        for line, rule, detail in scan_text_generic(text, base):
            self.add(path, line, rule, detail)
        self._names_text(path, text)

    def scan_message(self, label, text):
        for line, rule, detail in scan_text_generic(text, ""):
            self.add(label, line, rule, detail)
        self._names_text(label, text)


def blob_id(data):
    """The id git gives this content as a blob (`git hash-object`, SHA-1 object names)."""
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


_EXACT = re.compile(r"^(.+)@([0-9a-f]{40})$")


def decode_text(data):
    """Text of a file, or None if it is binary. UTF-16 that starts with a byte-order mark is decoded."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if image_kind(data) or b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def parse_allow(text, source):
    """Return (entries, problems). entries: list of (pattern, rule)."""
    entries, problems = [], []
    for n, raw in enumerate(text.split("\n"), 1):
        body = raw.split("#", 1)[0].strip()
        if not body:
            continue
        parts = body.split()
        if len(parts) != 2:
            problems.append((source, n, "allow-file", "expected `path rule-id  # reason`; entry ignored"))
            continue
        if re.search(r"@[0-9A-Fa-f]+$", parts[0]) and not _EXACT.match(parts[0]):
            problems.append((source, n, "allow-file",
                             "an exact version is `path@` and a 40-character lowercase blob id; entry ignored"))
            continue
        if parts[1] in ("names", "identity", "commit-date"):
            problems.append((source, n, "allow-file", "%s findings cannot be allowed; entry ignored" % parts[1]))
            continue
        if any(c in parts[0].split("/", 1)[0] for c in "*?["):
            problems.append((source, n, "allow-file",
                             "a wildcard in the first path segment would cover the whole repo; entry ignored"))
            continue
        entries.append((parts[0], parts[1]))
    return entries, problems


def _entry_matches(pattern, rule, path, f_rule, blob):
    if rule != f_rule:
        return False
    m = _EXACT.match(pattern)
    if m:  # one exact version of a file: the finding must come from that very blob
        pattern = m.group(1)
        if blob != m.group(2):
            return False
    return pattern == path or fnmatch.fnmatchcase(path, pattern)


def apply_allow(findings, entries, blobs=None):
    """`blobs`, when given, holds the blob id each finding was found in (None outside a file)."""
    if not entries:
        return findings
    keep = []
    for i, f in enumerate(findings):
        path, _l, rule, _d = f
        if rule in ("names", "identity", "commit-date", "allow-file"):
            keep.append(f)
            continue
        blob = blobs[i] if blobs is not None and i < len(blobs) else None
        if any(_entry_matches(p, r, path, rule, blob) for p, r in entries):
            continue
        keep.append(f)
    return keep


# --------------------------------------------------------------------------- git helpers

def git(args, cwd=None, check=True, input_bytes=None):
    try:
        p = subprocess.run(["git"] + args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           input=input_bytes)
    except OSError:
        raise ScanError("git is not available")
    if check and p.returncode != 0:
        msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ScanError("git %s failed: %s" % (args[0], msg[0] if msg else "unknown error"))
    return p


def dec(b):
    return b.decode("utf-8", errors="replace")


class CatFile:
    def __init__(self):
        self.p = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def read(self, sha):
        self.p.stdin.write(sha.encode() + b"\n")
        self.p.stdin.flush()
        head = self.p.stdout.readline().split()
        if len(head) != 3:
            raise ScanError("object %s not found" % sha)
        size = int(head[2])
        data = self.p.stdout.read(size)
        self.p.stdout.read(1)
        return data

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


def scan_tree(scanner, rev, cat, seen):
    """Scan the tree of `rev`. Returns allow entries for that tree."""
    out = git(["ls-tree", "-r", "-z", "--full-tree", rev]).stdout
    entries = []
    for rec in out.split(b"\x00"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        mode, typ, sha = dec(meta).split()
        if typ != "blob":
            continue
        entries.append((mode, sha, dec(path)))
    allow, problems = [], []
    for _mode, sha, path in entries:
        if path == ALLOW_FILE:
            allow, problems = parse_allow(dec(cat.read(sha)), ALLOW_FILE)
    for mode, sha, path in entries:
        key = (sha, path)
        if key in seen:
            continue
        seen.add(key)
        scanner.scan_file(path, cat.read(sha))
    return allow, problems


# --------------------------------------------------------------------------- modes

def allowed_emails():
    p = git(["config", "--get-all", "leakscan.allowedEmail"], check=False)
    return set(l.strip().lower() for l in dec(p.stdout).splitlines() if l.strip())


def remote_ref_shas(remote):
    """Object names of the remote-tracking refs we hold for `remote` (empty: a new remote, or one never fetched)."""
    if not remote:
        return []
    p = git(["for-each-ref", "--format=%(objectname) %(symref)", "refs/remotes/%s/" % remote], check=False)
    shas = []
    for l in dec(p.stdout).splitlines():
        parts = l.split()
        if len(parts) == 1 and len(parts[0]) >= 40:
            shas.append(parts[0])
    return shas


def scan_ref_names(scanner, *refs):
    for ref in refs:
        if ref and ref != "(delete)":
            scanner.scan_message("ref-name", ref)


def scan_tag(scanner, sha, cat, allowed, check_identity):
    """An annotated tag publishes its own message and tagger, as a commit does."""
    text = dec(cat.read(sha))
    head, _, msg = text.partition("\n\n")
    label = "tag-" + sha[:12]
    scanner.scan_message(label + "/message", msg)
    for line in head.split("\n"):
        if not line.startswith("tagger "):
            continue
        ident = line[len("tagger "):]
        em = re.search(r"<([^>]*)>", ident)
        email = em.group(1).strip().lower() if em else ""
        who = ident.rsplit(">", 1)[0] + ">" if em else ident
        is_known = bool(allowed) and email in allowed
        if scanner.names is not None and not is_known:
            for _l, c, nl in scanner.names.scan(who):
                scanner.add(label + "/tagger", 0, "names", "category '%s' (names file line %d)" % (c, nl))
        if check_identity and allowed and email not in allowed:
            scanner.add(label + "/tagger", 0, "identity", "tagger email %s is not in leakscan.allowedEmail" % email)


def run_pre_push(scanner, check_identity, hook_args=(), check_dates=False):
    """hook_args are git's own pre-push arguments: the remote's name and URL. Only that remote's refs count as
    already published; a remote with no refs gets every commit's files, message and identities scanned."""
    remote = hook_args[0] if hook_args else None
    known = remote_ref_shas(remote)
    lines = [l.split() for l in sys.stdin.read().splitlines() if l.strip()]
    allowed = None
    if check_identity:
        allowed = allowed_emails()
    if check_identity and not allowed:
        scanner.add("git-config", 0, "identity",
                    "leakscan.allowedEmail is empty; run tools/dev-setup.sh")
    cat = CatFile()
    seen = set()
    all_allow = []
    problems = []
    seen_commits = set()
    try:
        for parts in lines:
            if len(parts) < 4:
                raise ScanError("unexpected pre-push input line")
            _lref, lsha, _rref, rsha = parts[:4]
            if lsha == ZERO_SHA:
                continue  # deleting a ref pushes nothing
            a, pr = scan_tree(scanner, lsha, cat, seen)
            all_allow += a
            problems += pr
            scan_ref_names(scanner, _lref, _rref)
            if git(["cat-file", "-t", lsha], check=False).stdout.strip() == b"tag":
                scan_tag(scanner, lsha, cat, allowed, check_identity)
            excl = list(known)
            if rsha != ZERO_SHA and git(["cat-file", "-e", rsha + "^{commit}"], check=False).returncode == 0:
                excl.append(rsha)
            fmt = "%H%n%an%n%ae%n%cn%n%ce%n%ad%n%cd%n%B"
            revs = (lsha + "\n" + "".join("^%s\n" % x for x in excl)).encode()
            log = git(["log", "-z", "--date=raw", "--format=" + fmt, "--stdin"], input_bytes=revs).stdout
            for rec in log.split(b"\x00"):
                rec = rec.lstrip(b"\n")
                if not rec.strip():
                    continue
                f = dec(rec).split("\n", 7)
                while len(f) < 8:
                    f.append("")
                sha, an, ae, cn, ce, ad, cd, msg = f
                if sha in seen_commits:
                    continue
                seen_commits.add(sha)
                scan_tree(scanner, sha, cat, seen)   # every published commit's files, not only the tip's
                tag = "commit-" + sha[:12]
                scanner.scan_message(tag + "/message", msg)
                for who, nm, em, when in (("author", an, ae, ad), ("committer", cn, ce, cd)):
                    if check_dates:
                        off = when.split()[-1] if when.split() else ""
                        if off != "+0000":
                            scanner.add("%s/%s" % (tag, who), 0, "commit-date",
                                        "%s date has the time-zone offset %s (must be +0000)" % (who, off or "?"))
                    # The maintainer's own name is necessarily on every commit: an allowed identity is checked by email
                    # only, so a names file may list the owner (to catch the name in content) without blocking every push.
                    is_known = bool(allowed) and em.strip().lower() in allowed
                    if scanner.names is not None and not is_known:
                        for _l, c, nl in scanner.names.scan("%s <%s>" % (nm, em)):
                            scanner.add("%s/%s" % (tag, who), 0, "names",
                                        "category '%s' (names file line %d)" % (c, nl))
                    if check_identity and allowed and em.strip().lower() not in allowed:
                        scanner.add("%s/%s" % (tag, who), 0, "identity",
                                    "%s email %s is not in leakscan.allowedEmail" % (who, em))
    finally:
        cat.close()
    return all_allow, problems


def run_tree(scanner, rev):
    cat = CatFile()
    try:
        return scan_tree(scanner, rev, cat, set())
    finally:
        cat.close()


def repo_root():
    p = git(["rev-parse", "--show-toplevel"], check=False)
    if p.returncode != 0:
        return None
    return dec(p.stdout).strip()


def read_disk_allow(root):
    path = os.path.join(root, ALLOW_FILE)
    if not os.path.isfile(path):
        return [], []
    with open(path, "rb") as fh:
        return parse_allow(dec(fh.read()), ALLOW_FILE)


def scan_disk_file(scanner, shown, full):
    try:
        if os.path.islink(full) or not os.path.isfile(full):
            scanner.scan_path_name(shown)
            return
        with open(full, "rb") as fh:
            data = fh.read()
    except OSError:
        raise ScanError("cannot read %s" % shown)
    scanner.scan_file(shown, data)


def run_worktree(scanner):
    root = repo_root()
    if root is None:
        raise ScanError("--worktree needs a git repository")
    out = git(["ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root).stdout
    for rel in sorted(set(dec(p) for p in out.split(b"\x00") if p)):
        scan_disk_file(scanner, rel, os.path.join(root, rel))
    return read_disk_allow(root)


def run_paths(scanner, paths):
    root = repo_root() or os.getcwd()
    for p in paths:
        if os.path.isdir(p):
            for dp, dns, fns in os.walk(p):
                dns[:] = [d for d in dns if d != ".git"]
                for fn in fns:
                    _shown(scanner, os.path.join(dp, fn), root)
        elif os.path.exists(p):
            _shown(scanner, p, root)
        else:
            raise ScanError("no such file: %s" % p)
    return read_disk_allow(root)


def _shown(scanner, full, root):
    rel = os.path.relpath(os.path.realpath(full), os.path.realpath(root))
    if rel.startswith(".."):
        rel = full
    scan_disk_file(scanner, rel.replace(os.sep, "/"), full)


# --------------------------------------------------------------------------- main

def build_parser():
    ap = argparse.ArgumentParser(prog="leakscan", description="Block real-world identifying data from the repo.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--pre-push", action="store_true", help="scan what a push would publish (git stdin)")
    g.add_argument("--tree", nargs="?", const="HEAD", metavar="REV", help="scan a committed tree (default HEAD)")
    g.add_argument("--worktree", action="store_true", help="scan tracked and untracked-not-ignored files")
    g.add_argument("--paths", nargs="+", metavar="FILE", help="scan these files")
    ap.add_argument("--generic-only", action="store_true", help="skip the private names file")
    ap.add_argument("--no-identity", action="store_true", help="skip the commit email check")
    ap.add_argument("--dates", action="store_true",
                    help="with --pre-push: also require author and committer time-zone offsets of +0000 (off by default)")
    ap.add_argument("hook_args", nargs="*", help=argparse.SUPPRESS)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    names = None
    if not args.generic_only:
        names = load_names(os.environ.get("MIDSTORY_NAMES_FILE") or DEFAULT_NAMES)
    scanner = Scanner(names)
    if args.pre_push:
        allow, problems = run_pre_push(scanner, not args.no_identity, args.hook_args, args.dates)
    elif args.tree is not None:
        allow, problems = run_tree(scanner, args.tree)
    elif args.worktree:
        allow, problems = run_worktree(scanner)
    else:
        allow, problems = run_paths(scanner, args.paths)
    findings = apply_allow(scanner.findings, allow, scanner.finding_blobs) + problems
    seen, uniq = set(), []
    for f in findings:
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    for path, line, rule, detail in uniq:
        print("%s:%d: %s: %s" % (scanner.shown(path), line, rule, detail))
    for path, line, rule, detail in scanner.warnings:
        print("%s:%d: %s: %s (warning)" % (scanner.shown(path), line, rule, detail))
    if uniq:
        print("leakscan: %d finding(s)" % len(uniq))
        return 1
    print("leakscan: clean" + (" (%d warning(s))" % len(scanner.warnings) if scanner.warnings else ""))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ScanError as e:
        print("leakscan: error: %s" % e, file=sys.stderr)
        sys.exit(2)
    except BrokenPipeError:
        sys.exit(2)
    except Exception as e:  # fail closed, and never echo content that might hold a name
        print("leakscan: internal error (%s)" % type(e).__name__, file=sys.stderr)
        sys.exit(2)

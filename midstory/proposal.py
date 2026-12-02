"""The proposal: a job's only output (CONTRACTS.md section 1), its schema, and its checks.

The agent fills the agent fields; the runner overwrites `schema`, `run_id`, `module` and every op's `base`.
`validate` refuses a proposal that breaks a shape, path, content or size rule. Over a limit is refused, never truncated.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from midstory.errors import ProposalError
from midstory.names import fold

SCHEMA = "midstory.proposal/1"
OP_KINDS = ("create", "append", "replace")
REFUSED_NAMES = frozenset(n.casefold() for n in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", "SKILL.md"))

MAX_OPS = 50
MAX_OP_BYTES = 200 * 1024
MAX_TOTAL_BYTES = 1024 * 1024
MAX_NOTES = 3
MAX_SUMMARY = 200  # a summary must be shorter than this
MAX_TITLE = 80 # a title must be shorter than this
MAX_BODY = 600  # a body must be shorter than this

HEADING = re.compile(r"^(#{1,6}) (.*)$")


@dataclass(frozen=True)
class Op:
    op: str
    path: str
    content: str = ""
    why: str = ""
    under: str | None = None
    create_if_missing: bool = False
    base: str | None = None  # runner field: SHA-256 of the staged note, `replace` only


@dataclass(frozen=True)
class UserNote:
    title: str
    body: str


@dataclass(frozen=True)
class Source:
    kind: str
    ref: str


@dataclass(frozen=True)
class Proposal:
    schema: str
    run_id: str
    module: str
    summary: str
    ops: tuple[Op, ...] = ()
    notes_for_user: tuple[UserNote, ...] = ()
    sources: tuple[Source, ...] = ()

    @classmethod
    def from_agent(
        cls, data: dict, run_id: str, module: str, bases: dict[str, str] | None = None
    ) -> "Proposal":
        """Build a proposal from the agent's output. Runner fields the agent sent are discarded and replaced."""
        if not isinstance(data, dict):
            raise ProposalError("The proposal must be a JSON object.")
        folded = {fold(k): v for k, v in (bases or {}).items()}
        ops_in = data.get("ops", [])
        if not isinstance(ops_in, list) or not all(isinstance(o, dict) for o in ops_in):
            raise ProposalError("The proposal's ops must be a list of objects.")
        ops = []
        for o in ops_in:
            kind, path = o.get("op"), o.get("path")
            base = None
            if kind == "replace" and isinstance(path, str):
                base = folded.get(fold(path))
            ops.append(
                Op(
                    op=kind,
                    path=path,
                    content=o.get("content", ""),
                    why=o.get("why", ""),
                    under=o.get("under"),
                    create_if_missing=o.get("create_if_missing", False),
                    base=base,
                )
            )
        notes = _items(data.get("notes_for_user", []), "notes_for_user", UserNote, ("title", "body"))
        sources = _items(data.get("sources", []), "sources", Source, ("kind", "ref"))
        return cls(SCHEMA, run_id, module, data.get("summary", ""), tuple(ops), notes, sources)

    @classmethod
    def load(cls, data: dict) -> "Proposal":
        """Read a stored proposal; a schema other than `midstory.proposal/1` is refused."""
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ProposalError(f'A stored proposal must have schema "{SCHEMA}"; this one is not a version this program knows.')
        for key in ("run_id", "module"):
            if not isinstance(data.get(key), str):
                raise ProposalError(f"The stored proposal's {key} must be text.")
        p = cls.from_agent(data, data["run_id"], data["module"])
        ops_in = data.get("ops", [])
        ops = tuple(
            Op(o.op, o.path, o.content, o.why, o.under, o.create_if_missing, src.get("base"))
            for o, src in zip(p.ops, ops_in)
        )
        return cls(SCHEMA, p.run_id, p.module, p.summary, ops, p.notes_for_user, p.sources)

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "run_id": self.run_id,
            "module": self.module,
            "summary": self.summary,
            "ops": [
                {
                    "op": o.op,
                    "path": o.path,
                    "content": o.content,
                    "why": o.why,
                    "under": o.under,
                    "create_if_missing": o.create_if_missing,
                    "base": o.base,
                }
                for o in self.ops
            ],
            "notes_for_user": [{"title": n.title, "body": n.body} for n in self.notes_for_user],
            "sources": [{"kind": s.kind, "ref": s.ref} for s in self.sources],
        }


def _items(value: Any, name: str, kind: type, keys: tuple[str, str]) -> tuple:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ProposalError(f"The proposal's {name} must be a list of objects.")
    return tuple(kind(v.get(keys[0], ""), v.get(keys[1], "")) for v in value)


def agent_schema() -> dict:
    """JSON Schema of the agent fields only, for `claude --json-schema`. No runner fields appear in it."""
    text = {"type": "string"}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary", "ops", "notes_for_user", "sources"],
        "properties": {
            "summary": {"type": "string", "maxLength": MAX_SUMMARY - 1},
            "ops": {
                "type": "array",
                "maxItems": MAX_OPS,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["op", "path", "content", "why"],
                    "properties": {
                        "op": {"type": "string", "enum": list(OP_KINDS)},
                        "path": text,
                        "content": text,
                        "why": text,
                        "under": text,
                        "create_if_missing": {"type": "boolean"},
                    },
                },
            },
            "notes_for_user": {
                "type": "array",
                "maxItems": MAX_NOTES,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["title", "body"],
                    "properties": {
                        "title": {"type": "string", "maxLength": MAX_TITLE - 1},
                        "body": {"type": "string", "maxLength": MAX_BODY - 1},
                    },
                },
            },
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind", "ref"],
                    "properties": {"kind": text, "ref": text},
                },
            },
        },
    }


# ---------------------------------------------------------------- paths


def _has_control(text: str, allowed: str = "") -> bool:
    """True if `text` has a control character (Unicode category Cc: C0, DEL and C1) other than those in `allowed`."""
    return any(unicodedata.category(c) == "Cc" and c not in allowed for c in text)


def path_problem(path: object) -> str | None:
    """Return a plain sentence naming what is wrong with a notes path, or None if the path is acceptable."""
    if not isinstance(path, str) or not path:
        return "A path must be text and not empty."
    if _has_control(path):
        return f"The path {path!r} has a control character; use plain file names."
    if "\\" in path:
        return f"The path {path!r} has a backslash; separate folders with /."
    if path.startswith("/"):
        return f"The path {path!r} starts with /; paths are relative to the notes folder."
    segments = path.split("/")
    for seg in segments:
        if seg == "":
            return f"The path {path!r} has an empty part; remove the doubled or trailing /."
        if seg == "..":
            return f"The path {path!r} uses ..; paths cannot leave the notes folder."
        if seg.startswith("."):
            return f"The path {path!r} has a part starting with a dot; hidden names are not allowed."
    if not path.endswith(".md"):
        return f"The path {path!r} must end in .md; only Markdown notes can be changed."
    if fold(segments[-1]) in REFUSED_NAMES:
        return f"The file name {segments[-1]!r} is reserved for tool instructions and can never be written."
    return None


# ---------------------------------------------------------------- executable content

_FENCE = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d{1,9}[.)])[ \t>]+)*(?:`{3,}|~{3,})[ \t]*([^\s]*)")
# Fence languages that are only shown as plain text; the one place to widen later. Everything else is refused: plugins run blocks
# named for them (dataviewjs, datacorejs, meta-bind-js-view, templater, js-engine, run-*, button ...), `mermaid` and `dataview`
# are drawn or queried rather than shown, and programming and shell languages are left off on purpose. Jobs tag code `text`.
SAFE_FENCE_LANGUAGES = frozenset("text txt plain plaintext markdown md json yaml yml toml csv tsv diff".split()) | {""}
_BARE_CR = re.compile(r"\r(?!\n)")  # a lone carriage return can start a line in a renderer but not in our line split
_INLINE_JS = re.compile(r"`\s*\$=")  # one backtick is enough; `+ was quadratic on a long run of backticks
# Any `![` is an image unless it is exactly an Obsidian wiki embed `![[name]]` with no `(` or `[` straight after it. Labels and
# definitions are not parsed: renderers differ on nesting, escapes, line breaks and list items.
_IMG_START = re.compile(r"!\[(?!\[[^\[\]\n]*\]\](?![(\[]))")
_REMOTE_ANY = re.compile(r"https?:|//", re.I)
_REF_DEF = re.compile(r"^[ \t>]*\[[^\]\n]+\]:\s*<?\s*(\S*)", re.M)
_BAD_LINK_INLINE = re.compile(r"\]\(\s*<?\s*(?:file|obsidian|javascript):", re.I)
_BAD_LINK_AUTO = re.compile(r"<\s*(?:file|obsidian|javascript):", re.I)
_BAD_LINK_ATTR = re.compile(r"\b(?:href|src)\s*=\s*[\"']?\s*(?:file|obsidian|javascript):", re.I)
_BAD_TAGS = ("<%", "<script", "<iframe", "<object", "<embed")


_GAP = r"[\t\r\n]*"  # browsers drop tabs and newlines inside a URL scheme
_BAD_SCHEME = re.compile(
    "(?:" + _GAP.join("javascript") + _GAP + ":|" + _GAP.join("obsidian") + _GAP + ":)(?=\\S)|" + _GAP.join("file") + _GAP + ":" + _GAP + "/",
    re.I,
)
_TAG_START = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)(?=[\s/>])")
_HREF_ONLY = re.compile(r"""\A\s*href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))\s*/?\s*\Z""", re.I)
_BANNED_TAGS = frozenset(
    "script style iframe frame frameset object embed applet link meta base form input button textarea select "
    "svg math video audio source track picture template img".split()
)
_URL_JUNK = re.compile(r"[\x00-\x20\x7f]")


def _tags(text: str):
    """Yield (closing slash, tag name, attribute text) for each HTML tag in one pass, so unclosed tags can't be slow."""
    pos, n = 0, len(text)
    while True:
        m = _TAG_START.search(text, pos)
        if m is None:
            return
        j, quote = m.end(), ""
        while j < n:
            c = text[j]
            if quote:
                if c == quote:
                    quote = ""
            elif c in "\"'":
                quote = c
            elif c == ">":
                break
            j += 1
        yield m.group(1), m.group(2), text[m.end() : j]
        pos = j + 1


def _html_problem(text: str) -> str | None:
    for closing, tag_name, attrs in _tags(text):
        name = tag_name.lower()
        if name in _BANNED_TAGS:
            return f"The text has a <{name}> tag, which can run or load code; remove it."
        if closing or attrs.strip() in ("", "/"):
            continue
        href = _HREF_ONLY.match(attrs) if name == "a" else None
        if href is None:
            return f"The text has a <{name}> tag with attributes; only plain tags and simple links are allowed."
        url = _URL_JUNK.sub("", next(g for g in href.groups() if g is not None))
        scheme = re.match(r"([a-zA-Z][a-zA-Z0-9+.-]*):", url)
        if (scheme and scheme.group(1).lower() not in ("https", "http", "mailto")) or url.startswith("//"):
            return "The text has a link that is not https:, http:, mailto: or a relative path; remove it."
    return None


def _executable_problem_once(text: str) -> str | None:
    low = text.lower()
    if _BARE_CR.search(text):
        return "The text has a lone carriage return (\\r); use ordinary line breaks."
    for line in text.split("\n"):
        m = _FENCE.match(line)
        if m:
            word = m.group(1).lower()
            if word not in SAFE_FENCE_LANGUAGES:
                return f"The text has a code block tagged {word!r}, which a plugin may run; use the tag text."
    if _INLINE_JS.search(text):
        return "The text has inline Dataview JavaScript; notes written by jobs cannot hold code."
    for tag in _BAD_TAGS:
        if tag in low:
            return f"The text has {tag}, which can run or load code; remove it."
    defs = [m.group(1) for m in _REF_DEF.finditer(text)]
    if _IMG_START.search(text) and _REMOTE_ANY.search(text):
        return "The text embeds a remote image or file; only local notes can be embedded."
    for url in defs:
        if re.match(r"(?:file|obsidian|javascript):", url, re.I):
            return "The text has a file:, obsidian: or javascript: link; remove it."
    if _BAD_LINK_INLINE.search(text) or _BAD_LINK_AUTO.search(text) or _BAD_LINK_ATTR.search(text):
        return "The text has a file:, obsidian: or javascript: link; remove it."
    if _BAD_SCHEME.search(text):
        return "The text has a file:, obsidian: or javascript: link; remove it."
    return _html_problem(text)


def adds_remote_image_half(text: str) -> bool:
    """True if `text` has an image start or a remote target: either half of a remote image split across ops."""
    return any(_IMG_START.search(t) or _REMOTE_ANY.search(t) for t in (text, html.unescape(text)))


def executable_problem(text: str) -> str | None:
    """Return a plain sentence if `text` has executable or self-loading parts (CONTRACTS.md section 1), else None.

    The text is checked as written and again with HTML entities decoded, as a renderer would show it.
    """
    problem = _executable_problem_once(text)
    if problem is None:
        decoded = html.unescape(text)
        if decoded != text:
            problem = _executable_problem_once(decoded)
    return problem


def _counts_once(text: str) -> dict[str, int]:
    """How many matches of each executable pattern `text` holds (the patterns of `_executable_problem_once`, one key each)."""
    out: dict[str, int] = {}

    def add(key: str, n: int) -> None:
        if n:
            out[key] = out.get(key, 0) + n

    low = text.lower()
    add("cr", len(_BARE_CR.findall(text)))
    for line in text.split("\n"):
        m = _FENCE.match(line)
        if m and m.group(1).lower() not in SAFE_FENCE_LANGUAGES:
            add("fence:" + m.group(1).lower(), 1)
    add("inline-js", len(_INLINE_JS.findall(text)))
    for tag in _BAD_TAGS:
        add("tag:" + tag, low.count(tag))
    if _REMOTE_ANY.search(text):
        add("image", len(_IMG_START.findall(text)))
    add("ref-def", sum(1 for m in _REF_DEF.finditer(text) if re.match(r"(?:file|obsidian|javascript):", m.group(1), re.I)))
    add("link-inline", len(_BAD_LINK_INLINE.findall(text)))
    add("link-auto", len(_BAD_LINK_AUTO.findall(text)))
    add("link-attr", len(_BAD_LINK_ATTR.findall(text)))
    add("scheme", len(_BAD_SCHEME.findall(text)))
    for closing, tag_name, attrs in _tags(text):
        name = tag_name.lower()
        if name in _BANNED_TAGS:
            add("html:" + name, 1)
        elif not closing and attrs.strip() not in ("", "/"):
            add("html-attrs:" + name, 1)
    return out


_FENCE_MARK = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d{1,9}[.)])[ \t>]+)*(`{3,}|~{3,})[ \t]*([^\s]*)[ \t]*$")


def ends_in_unsafe_fence(text: str) -> bool:
    """True if `text` ends inside an open code fence whose language is not a safe one (an append there would sit in that block)."""
    open_mark = ""
    lang = ""
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = _FENCE_MARK.match(line)
        if not m:
            continue
        mark, word = m.group(1), m.group(2).lower()
        if not open_mark:
            open_mark, lang = mark, word
        elif mark[0] == open_mark[0] and len(mark) >= len(open_mark) and not word:
            open_mark = ""
    return bool(open_mark) and lang not in SAFE_FENCE_LANGUAGES


def executable_grew(before: str, after: str) -> bool:
    """True if `after` holds more matches of any executable pattern than `before` did, whatever `before` already held.

    Counted per pattern, on the text as written and with HTML entities decoded. A note that already has a ```dataview block
    therefore still refuses a change that adds one more thing a plugin could run (CONTRACTS.md section 1).
    """
    def both(text: str) -> tuple[dict[str, int], dict[str, int]]:
        return _counts_once(text), _counts_once(html.unescape(text))

    old_raw, old_dec = both(before)
    new_raw, new_dec = both(after)
    return any(n > old_raw.get(k, 0) for k, n in new_raw.items()) or any(n > old_dec.get(k, 0) for k, n in new_dec.items())


# ---------------------------------------------------------------- validate


def _need(ok: bool, message: str) -> None:
    if not ok:
        raise ProposalError(message)


def validate(proposal: Proposal, untrusted: bool = True) -> None:
    """Raise ProposalError naming the first problem; return None if the proposal is acceptable."""
    p = proposal
    for name in ("schema", "run_id", "module", "summary"):
        _need(isinstance(getattr(p, name), str), f"The proposal's {name} must be text.")
    _need(not _has_control(p.summary), "The proposal's summary has a control character; use plain text on one line.")
    _need(len(p.summary) < MAX_SUMMARY, f"The proposal's summary must be under {MAX_SUMMARY} characters.")
    _need(p.schema == SCHEMA, f'The proposal must have schema "{SCHEMA}".')
    _need(isinstance(p.ops, tuple) and isinstance(p.notes_for_user, tuple) and isinstance(p.sources, tuple),
          "The proposal's ops, notes_for_user and sources must be lists.")
    _need(len(p.ops) <= MAX_OPS, f"The proposal has {len(p.ops)} ops; the most allowed is {MAX_OPS}.")
    total = 0
    for i, o in enumerate(p.ops, 1):
        label = f"Op {i}"
        _need(isinstance(o, Op), f"{label} is not a valid op.")
        _need(o.op in OP_KINDS, f"{label} has op {o.op!r}; only create, append and replace exist.")
        problem = path_problem(o.path)
        _need(problem is None, f"{label}: {problem}")
        _need(isinstance(o.content, str), f"{label}: content must be text.")
        _need(isinstance(o.why, str), f"{label}: why must be text.")
        _need(not _has_control(o.content, "\t\n\r"), f"{label}: content has a control character; use plain text.")
        _need(not _has_control(o.why, "\t\n\r"), f"{label}: why has a control character; use plain text.")
        _need(o.under is None or isinstance(o.under, str), f"{label}: under must be text.")
        _need(isinstance(o.create_if_missing, bool), f"{label}: create_if_missing must be true or false.")
        _need(o.base is None or isinstance(o.base, str), f"{label}: base must be text.")
        if o.under is not None:
            _need(o.op == "append", f"{label}: under is only allowed on append.")
            m = HEADING.match(o.under)
            _need(m is not None and m.group(2).strip() != "" and not _has_control(o.under),
                  f'{label}: under must be one heading line such as "## Log".')
        _need(not (o.create_if_missing and o.op != "append"), f"{label}: create_if_missing is only allowed on append.")
        try:
            size = len(o.content.encode("utf-8"))
        except UnicodeEncodeError:
            raise ProposalError(f"{label}: content has characters that cannot be saved as UTF-8.") from None
        _need(size <= MAX_OP_BYTES, f"{label}: content is over {MAX_OP_BYTES // 1024} KB; split it up.")
        total += size
        if untrusted:
            problem = executable_problem(o.content)
            _need(problem is None, f"{label}: {problem}")
    _need(total <= MAX_TOTAL_BYTES, f"The proposal's content is over {MAX_TOTAL_BYTES // 1024 // 1024} MB in all; send less.")
    _need(len(p.notes_for_user) <= MAX_NOTES, f"The proposal has more than {MAX_NOTES} notes for the user.")
    for n in p.notes_for_user:
        _need(isinstance(n, UserNote) and isinstance(n.title, str) and isinstance(n.body, str),
              "Each note for the user needs a text title and body.")
        _need(not _has_control(n.title), "A note's title has a control character; use plain text on one line.")
        _need(not _has_control(n.body, "\t\n\r"), "A note's body has a control character; use plain text.")
        _need(len(n.title) < MAX_TITLE, f"A note's title must be shorter than {MAX_TITLE} characters.")
        _need(len(n.body) < MAX_BODY, f"A note's body must be shorter than {MAX_BODY} characters.")
        if untrusted:
            problem = executable_problem(n.title) or executable_problem(n.body)
            _need(problem is None, f"A note for the user: {problem}")
    for s in p.sources:
        _need(isinstance(s, Source) and isinstance(s.kind, str) and isinstance(s.ref, str),
              "Each source needs a text kind and ref.")

"""Pairing: which phones and browsers may use the Lookout.

A person opens a one-time link printed by `midstory lookout` or `midstory lookout pair`. The link holds a random code, good
for 10 minutes and for one use. Opening it hands that device a random token in a cookie. Neither the code nor the token is
ever stored in plain text: `state/pairing-codes.json` and `state/lookout-devices.json` (both mode 600) hold SHA-256 hashes.

A paired app device may also ask for a **page code** (60 seconds, once, tied to that app) and redeem it in its own web view. That
makes a `browser` device that is the app's child: one per app, removed when the app is forgotten, outside the device cap, and
with a session cookie only. A page code is never an ordinary code: `use_code` and `code_is_open` do not see it.

The server and the command-line tools are separate processes, so both files are re-read on every use and every change happens
under an advisory lock (`state/lookout-pairing.lock`).
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from midstory.errors import MidstoryError
from midstory.storage.fsio import write_atomic

CODE_TTL = timedelta(minutes=10)
PAGE_CODE_TTL = timedelta(seconds=60)
COOKIE = "midstory_device"
COOKIE_MAX_AGE = 10 * 365 * 24 * 3600
_TOUCH_EVERY = timedelta(minutes=1)
_MAX_DEVICES = 50
_MAX_CODES = 20
_ID_MIN = 4
_NAME_MAX = 40
KINDS = ("browser", "app")
PAGE_KIND = "page"  # a code's kind (never a device's): a page code, minted for one app device's own pages
PLATFORMS = ("mac", "iphone", "linux", "other")


class PairingError(MidstoryError):
    """Pairing or unpairing could not be done. The message is one plain sentence."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest()


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(text) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _state(home: Path) -> Path:
    folder = Path(home) / "state"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@contextmanager
def _locked(home: Path):
    fd = os.open(_state(home) / "lookout-pairing.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing releases the lock


def _read(path: Path, key: str) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get(key) if isinstance(data, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _write(path: Path, key: str, items: list[dict]) -> None:
    write_atomic(path, (json.dumps({"schema": 1, key: items}, indent=2) + "\n").encode("utf-8"), 0o600)


def _codes_file(home: Path) -> Path:
    return _state(home) / "pairing-codes.json"


def _devices_file(home: Path) -> Path:
    return _state(home) / "lookout-devices.json"


# ------------------------------------------------------------------ codes


def _fresh_code() -> str:
    """192 random bits as URL-safe text that never starts with `-`, so `midstory lookout pair --revoke <code>` can't read a code
    as an option."""
    while True:
        code = secrets.token_urlsafe(24)
        if not code.startswith("-"):
            return code


def new_code(home: Path, now: datetime | None = None, ttl: timedelta | None = None, kind: str | None = None) -> str:
    """A fresh one-time code (at least 128 bits). Only its hash is saved. It lives 10 minutes, or `ttl` (at most 10 minutes;
    a QR code shown on screen uses 2). With `kind` set, the code pairs only that kind of device (browser or app); without it,
    either."""
    now = _now(now)
    if kind is not None and kind not in KINDS:
        raise PairingError("A device is either a browser or an app.")
    if ttl is None:
        ttl = CODE_TTL
    if not timedelta(seconds=1) <= ttl <= CODE_TTL:
        raise PairingError("A pairing code can live from 1 second to 10 minutes (600 seconds).")
    code = _fresh_code()
    with _locked(home):
        live = [c for c in _read(_codes_file(home), "codes") if (_parse(c.get("expires")) or now) > now]
        live.append({"sha256": _hash(code), "expires": _iso(now + ttl), **({"kind": kind} if kind else {})})
        _write(_codes_file(home), "codes", live[-_MAX_CODES:])
    return code


def revoke_code(home: Path, code: str) -> bool:
    """Spend a code without pairing anyone (the QR view closed). True when it was there. Accepts the bare code or a full link."""
    given = _hash(str(code).strip().rstrip("/").rsplit("/", 1)[-1])
    with _locked(home):
        codes = _read(_codes_file(home), "codes")
        kept = [c for c in codes if not hmac.compare_digest(str(c.get("sha256", "")), given)]
        if len(kept) == len(codes):
            return False
        _write(_codes_file(home), "codes", kept)
        return True


def code_is_open(home: Path, code: str, now: datetime | None = None) -> bool:
    """True when `code` is a pairing code that is unused and unexpired. Spends nothing: opening the link only shows the
    "Pair this device" button, so a link preview can't use the code up."""
    now = _now(now)
    given = _hash(code)
    with _locked(home):
        for c in _read(_codes_file(home), "codes"):
            expires = _parse(c.get("expires"))
            if hmac.compare_digest(str(c.get("sha256", "")), given) and expires is not None and expires > now:
                return c.get("kind") != PAGE_KIND  # a page code is redeemed by the app's own request, never shown as a button
    return False


def new_page_code(home: Path, device_id: str, now: datetime | None = None) -> tuple[str, datetime] | None:
    """A page code for the paired `app` device `device_id`: lives 60 seconds, works once, and is tied to that device. An earlier
    live page code of the same device is replaced. Returns the code and when it ends, or None when no such app device is paired
    (it was forgotten). Only the hash is saved."""
    now = _now(now)
    code = _fresh_code()
    ends = now + PAGE_CODE_TTL
    with _locked(home):
        parent = _app_by_id(_read(_devices_file(home), "devices"), device_id)
        if parent is None:
            return None
        parent_hash = str(parent["sha256"])
        live = [
            c for c in _read(_codes_file(home), "codes")
            if (_parse(c.get("expires")) or now) > now and not (c.get("kind") == PAGE_KIND and c.get("parent") == parent_hash)
        ]
        live.append({"sha256": _hash(code), "expires": _iso(ends), "kind": PAGE_KIND, "parent": parent_hash})
        _write(_codes_file(home), "codes", live[-_MAX_CODES:])
    return code, ends.replace(microsecond=0)


def use_page_code(home: Path, code: str, now: datetime | None = None, *, platform: str | None = None) -> str | None:
    """Spend a page code and make a `browser` device that is a child of the app device that asked for it. Returns the child's
    token (for its session cookie), or None when the code is wrong, used, expired, not a page code, or its parent was forgotten.
    One child per parent: an earlier child of that parent is removed. A child is not counted toward the device cap, and is named
    after its parent ("<name> pages")."""
    if platform is not None and platform not in PLATFORMS:
        raise PairingError("A device's platform is mac, iphone, linux or other.")
    now = _now(now)
    given = _hash(code)
    with _locked(home):
        codes = _read(_codes_file(home), "codes")
        match = None
        kept = []
        for c in codes:
            if hmac.compare_digest(str(c.get("sha256", "")), given):
                match = c
            elif (_parse(c.get("expires")) or now) > now:
                kept.append(c)
        if match is None or match.get("kind") != PAGE_KIND:  # an ordinary code is not a page code, and is not spent here
            return None
        _write(_codes_file(home), "codes", kept)  # spent, whatever happens next
        expires = _parse(match.get("expires"))
        if expires is None or expires <= now:
            return None
        devices = _read(_devices_file(home), "devices")
        wanted = str(match.get("parent", ""))
        parent = next((d for d in devices if _kind_of(d) == "app" and hmac.compare_digest(str(d.get("sha256", "")), wanted)), None)
        if parent is None:
            return None
        token = secrets.token_urlsafe(32)
        name = clean_name(f"{parent.get('name') or parent.get('label') or 'App'} pages")
        devices = [d for d in devices if d.get("parent") != wanted]  # the earlier child goes
        devices.append({
            "sha256": _hash(token), "label": name, "name": name, "kind": "browser", "platform": platform or "other",
            "paired": _iso(now), "last_seen": _iso(now), "parent": wanted,
        })
        _write(_devices_file(home), "devices", devices)
        return token


def _app_by_id(devices: list[dict], short_id: str) -> dict | None:
    short_id = str(short_id).strip().lower()
    if len(short_id) != 8 or not re.fullmatch(r"[0-9a-f]+", short_id):
        return None
    for d in devices:
        if _kind_of(d) == "app" and str(d.get("sha256", "")).startswith(short_id):
            return d
    return None


def clean_name(text: object) -> str:
    """A device name for display: letters, digits, spaces and `-` only (anything else is dropped, whitespace becomes one space),
    at most 40 characters."""
    kept = "".join(" " if c.isspace() else c for c in str(text or "") if c.isalnum() or c == "-" or c.isspace())
    return " ".join(kept.split())[:_NAME_MAX].strip()


def platform_from_agent(agent: str | None) -> str:
    """mac, iphone, linux or other, from a User-Agent header. An iPad counts as iphone (it is the same family of app)."""
    agent = agent or ""
    if "iPhone" in agent or "iPad" in agent:
        return "iphone"
    if "Android" in agent:
        return "other"
    if "Macintosh" in agent:
        return "mac"
    if "Linux" in agent:
        return "linux"
    return "other"


def use_code(
    home: Path, code: str, label: str, now: datetime | None = None, *, kind: str = "browser", platform: str | None = None
) -> str | None:
    """Spend a code and pair a device. Returns the device's new token (for its cookie), or None when the code is wrong,
    already used or expired. When the device cap is reached it raises PairingError and spends nothing, so the same link
    works again once a device is forgotten. `label` becomes the device's name; `kind` is browser or app."""
    if kind not in KINDS:
        raise PairingError("A device is either a browser or an app.")
    if platform is not None and platform not in PLATFORMS:
        raise PairingError("A device's platform is mac, iphone, linux or other.")
    now = _now(now)
    given = _hash(code)
    with _locked(home):
        codes = _read(_codes_file(home), "codes")
        match = None
        kept = []
        for c in codes:
            same = hmac.compare_digest(str(c.get("sha256", "")), given)
            expires = _parse(c.get("expires"))
            if same:
                match = c
            elif expires is not None and expires > now:
                kept.append(c)
        if match is None or match.get("kind", kind) != kind:  # a code made for one kind of device pairs no other, and is not spent
            return None
        expires = _parse(match.get("expires"))
        devices = _read(_devices_file(home), "devices")
        counted = len([d for d in devices if not d.get("parent")])  # a page child is not counted toward the cap
        if expires is not None and expires > now and counted >= _MAX_DEVICES:
            raise PairingError(
                f"Midstory already has {counted} device{'' if counted == 1 else 's'} paired. "
                "Forget a device first (`midstory lookout devices`)."
            )
        _write(_codes_file(home), "codes", kept)  # spent, whatever happens next
        if expires is None or expires <= now:
            return None
        token = secrets.token_urlsafe(32)
        name = clean_name(label)
        devices.append({
            "sha256": _hash(token), "label": name, "name": name, "kind": kind, "platform": platform or "other",
            "paired": _iso(now), "last_seen": _iso(now),
        })
        _write(_devices_file(home), "devices", devices)
        return token


# ------------------------------------------------------------------ devices


def authenticate(home: Path, token: str, kind: str | None = None, now: datetime | None = None) -> dict | None:
    """The paired device that owns `token`, as `list_devices` shows it (never the hash), or None. With `kind` set, only a device
    of that kind counts: a browser's cookie is no bearer token and an app's bearer token is no cookie. Notes the visit (at
    most once a minute per device)."""
    if not token:
        return None
    now = _now(now)
    given = _hash(token)
    devices = _read(_devices_file(home), "devices")
    hit = None
    for d in devices:  # no early exit: every hash is compared
        if hmac.compare_digest(str(d.get("sha256", "")), given):
            hit = d
    if hit is None:
        return None
    if kind is not None and _kind_of(hit) != kind:
        return None
    seen = _parse(hit.get("last_seen"))
    if seen is None or now - seen >= _TOUCH_EVERY:
        try:
            with _locked(home):
                fresh = _read(_devices_file(home), "devices")
                for d in fresh:
                    if hmac.compare_digest(str(d.get("sha256", "")), given):
                        d["last_seen"] = _iso(now)
                        _write(_devices_file(home), "devices", fresh)
                        break
        except OSError:
            pass  # not being able to note a visit must not lock the person out
    return _listed(hit)


def check_device(home: Path, token: str, now: datetime | None = None, kind: str | None = None) -> bool:
    """True when `token` belongs to a paired device (of `kind`, when given)."""
    return authenticate(home, token, kind, now) is not None


def check_cookie(home: Path, token: str, now: datetime | None = None) -> bool:
    """A page's cookie: only a `browser` device's token counts."""
    return check_device(home, token, now, "browser")


def check_bearer(home: Path, token: str, now: datetime | None = None) -> dict | None:
    """The API's bearer token: only an `app` device's token counts. Returns the device record."""
    return authenticate(home, token, "app", now)


def proof_key(home: Path, short_id: str) -> str | None:
    """The stored hash of the `app` device with this id: the key for `/api/v1/proof`. Only the real Lookout and an app that holds
    the token (and so can hash it) know it. Never shown to anyone."""
    short_id = str(short_id).strip().lower()
    if len(short_id) != 8 or not re.fullmatch(r"[0-9a-f]+", short_id):
        return None
    for d in _read(_devices_file(home), "devices"):
        if str(d.get("sha256", "")).startswith(short_id) and _kind_of(d) == "app":
            return str(d["sha256"])
    return None


def _kind_of(d: dict) -> str:
    return d["kind"] if d.get("kind") in KINDS else "browser"


def device_id(device: dict) -> str:
    return str(device.get("sha256", ""))[:8]


def list_devices(home: Path) -> list[dict]:
    """Paired devices, oldest first: id, label, name, kind, platform, paired, last_seen. Never a token or a full hash.
    Records from before kind and platform existed read as a browser on "other"."""
    return [_listed(d) for d in _read(_devices_file(home), "devices")]


def _listed(d: dict) -> dict:
    label = str(d.get("label", ""))
    platform = d.get("platform")
    listed = {
        "id": device_id(d), "label": label, "name": clean_name(d.get("name", label)),
        "kind": _kind_of(d), "platform": platform if platform in PLATFORMS else "other",
        "paired": str(d.get("paired", "")), "last_seen": str(d.get("last_seen", "")),
    }
    if d.get("parent"):  # a page child: the id of the app device it belongs to
        listed["parent"] = str(d["parent"])[:8]
    return listed


def forget(home: Path, short_id: str) -> str:
    """Unpair the device whose id starts with `short_id`. Returns its label."""
    short_id = short_id.strip().lower()
    if len(short_id) < _ID_MIN or not re.fullmatch(r"[0-9a-f]+", short_id):
        raise PairingError("Give the device id shown by `midstory lookout devices` (at least 4 letters or digits).")
    with _locked(home):
        devices = _read(_devices_file(home), "devices")
        hits = [d for d in devices if str(d.get("sha256", "")).startswith(short_id)]
        if not hits:
            raise PairingError("No paired device has that id; run `midstory lookout devices` to see them.")
        if len(hits) > 1:
            raise PairingError("More than one device starts with that; give more of the id.")
        gone = str(hits[0].get("sha256", ""))
        # a page child goes with its parent
        _write(_devices_file(home), "devices", [d for d in devices if d is not hits[0] and d.get("parent") != gone])
        return str(hits[0].get("label", ""))


def label_from_agent(agent: str | None) -> str:
    """A short, harmless label for a device from its User-Agent header."""
    agent = agent or ""
    os_name = next(
        (name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"), ("Windows", "Windows"), ("Linux", "Linux")) if key in agent),
        "",
    )
    browser = next(
        (name for key, name in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("CriOS/", "Chrome"), ("Safari/", "Safari")) if key in agent),
        "",
    )
    return " ".join(x for x in (browser, "on" if browser and os_name else "", os_name) if x) or "Unknown device"

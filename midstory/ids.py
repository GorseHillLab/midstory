"""Ids (CONTRACTS.md, words used): a run id is UTC time plus 8 random hex characters, `20261202T121503Z-3f9a0c1e`; an id a
person or a phone can submit (an ask, a card) is 128-bit random, 26 characters of lowercase base32.

Every function that takes an id from outside checks it with `is_run_id` or `is_id` first, so an id can never be a path trick.
"""

from __future__ import annotations

import base64
import re
import secrets
from datetime import datetime, timezone

_RUN_ID = re.compile(r"\A\d{8}T\d{6}Z-[0-9a-f]{8}\Z")
_ID = re.compile(r"\A[a-z2-7]{26}\Z")


def new_run_id(now: datetime | None = None) -> str:
    """A new run id for the given moment (default: now). `now` must carry a UTC offset."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("new_run_id needs a time with a UTC offset")
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)


def is_run_id(value: object) -> bool:
    return isinstance(value, str) and _RUN_ID.match(value) is not None


def new_id() -> str:
    """128 random bits as 26 lowercase base32 characters, no padding."""
    return base64.b32encode(secrets.token_bytes(16)).decode("ascii").rstrip("=").lower()


def is_id(value: object) -> bool:
    return isinstance(value, str) and _ID.match(value) is not None

"""Name comparison shared by paths and write policies (CONTRACTS.md section 2): NFC-normalised and case-folded."""

from __future__ import annotations

import unicodedata


def fold(name: str) -> str:
    """The comparison form of a file or folder name: NFC, case-folded, NFC again."""
    nfc = unicodedata.normalize("NFC", name)
    return unicodedata.normalize("NFC", nfc.casefold())


def match_name(wanted: str, names_on_disk: list[str]) -> list[str]:
    """Return the names on disk that are the same name as `wanted` under NFC and case-folding.

    One result: use that name. None: the name is new. Two or more: ambiguous, the caller refuses.
    """
    target = fold(wanted)
    return [n for n in names_on_disk if fold(n) == target]

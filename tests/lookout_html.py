"""Shared checks on the Lookout's HTML: nothing inline (the page's CSP forbids it, and the pages must not need it)."""

import re

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)", re.I)  # the one allowed script is the file /static/lookout.js
HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)  # onclick= and the like
STYLE_ATTR = re.compile(r"\sstyle\s*=", re.I)


def assert_no_inline_code(page: str, where: str = "") -> None:
    assert not INLINE_SCRIPT.search(page), f"inline script {where}"
    assert not HANDLER.search(page), f"event handler attribute {where}"
    assert not STYLE_ATTR.search(page) and "<style" not in page, f"inline style {where}"

"""Builders for invented Claude Code stream-json lines of the Wispr fetcher (design section 7). Invented data only.

The shape of the tool results was confirmed by the 12-02 sign-in test (see `parse_tool_result` in midstory/feeds/wispr.py);
`meeting`, `search_text`, `marker` and `page_text` here follow it.
"""

import json

from midstory.feeds import wispr

S = f"mcp__{wispr.SERVER_NAME}__"
LIST = S + wispr.LIST_TOOL
FETCH = S + wispr.FETCH_TOOL


def _line(obj) -> str:
    return json.dumps(obj)


def init_event(status="connected", tools=None, servers=None) -> str:
    if servers is None:
        servers = [{"name": wispr.SERVER_NAME, "status": status}]
    if tools is None:
        tools = [LIST, FETCH, "StructuredOutput"]
    return _line({"type": "system", "subtype": "init", "mcp_servers": servers, "tools": tools})


def call(cid, name, inp, parent=None) -> str:
    return _line({
        "type": "assistant", "parent_tool_use_id": parent,
        "message": {"role": "assistant", "content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]},
    })


def result(cid, text, is_error=False) -> str:
    return _line({
        "type": "user", "parent_tool_use_id": None,
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": cid, "content": [{"type": "text", "text": text}], "is_error": is_error}]},
    })


def final(ok=True, cost=0.01, output=None) -> str:
    ev = {"type": "result", "subtype": "success" if ok else "error_during_execution", "is_error": not ok,
          "total_cost_usd": cost}
    if output is not None:
        ev["structured_output"] = output
    return _line(ev)


def hook_event() -> str:
    return _line({"type": "system", "subtype": "hook_started", "hook_name": "invented"})


def stream(*lines) -> str:
    return "\n".join(lines) + "\n"


def meeting(mid, title="Budget review", start="2026-12-01T14:00:00Z", end="2026-12-01T15:00:00Z",
            has_transcript=True, shared=None, finalized=True, attendees=("Pat Example", "Sam Sample")) -> dict:
    """One listed meeting in the real shape: attendees are strings, and there is no `shared` key unless asked for."""
    m = {"id": mid, "title": title, "content_excerpt": "An invented excerpt.", "finalized": finalized,
         "has_transcript": has_transcript, "attendees": list(attendees), "start": start,
         "modified_at": "2026-12-01T15:30:00Z", "share_link": "https://example.com/shared/abc"}
    if shared is not None:
        m["shared"] = shared
    if end:
        m["end"] = end
    return m


def search_text(meetings, has_more=False) -> str:
    ms = list(meetings)
    return json.dumps({"meetings": ms, "count": len(ms), "has_more": has_more, "note": "An invented note."})


END_LINE = "<<<END TRANSCRIPT>>>"


def marker(offset, remaining=1000) -> str:
    return f"\n\n(...truncated, {remaining} chars remaining; continue with view_transcript.start_char={offset}...)"


def page_text(text, next_offset=None, mid=None, shared=None, summary="Wispr's own summary, never stored.",
              end_line=True) -> str:
    """A `get_meeting` result in the real shape: attendees are objects; a cut page ends with the note, then the END line."""
    body = text + (marker(next_offset) if next_offset is not None else "") + ("\n" + END_LINE if end_line else "")
    d = {"id": mid or "m1", "title": "Budget review", "content": "Invented notes.", "summary": summary, "finalized": True,
         "has_transcript": True,
         "attendees": [{"name": "Pat Example", "response": "accepted", "organizer": True}],
         "todos": [], "start": "2026-12-01T14:00:00Z", "end": "2026-12-01T15:00:00Z",
         "modified_at": "2026-12-01T15:30:00Z", "share_link": "https://example.com/shared/abc", "transcript": body}
    if mid is None:
        del d["id"]
    if shared is not None:
        d["shared"] = shared
    return json.dumps(d)


def list_stream(meetings, args, cost=0.01, status="connected", cid="L1") -> str:
    return stream(init_event(status), call(cid, LIST, args), result(cid, search_text(meetings)),
                  final(True, cost, {"count": len(list(meetings))}))


def fetch_args(mid, start=0, page_chars=wispr.PAGE_CHARS) -> dict:
    return {"meeting_id": mid, "view_content": {"start_char": 0, "char_limit": 1},
            "view_transcript": {"start_char": start, "char_limit": page_chars}}


def fetch_stream(mid, pages, cost=0.02, offsets=None, extra=()) -> str:
    """One fetch run. `pages` are texts; page k's marker points at the start of page k+1 (or at `offsets[k]`)."""
    lines = [init_event()]
    start = 0
    for k, text in enumerate(pages):
        last = k == len(pages) - 1
        nxt = None if last else (offsets[k] if offsets else start + len(text))
        lines += [call(f"F{k}", FETCH, fetch_args(mid, start)), result(f"F{k}", page_text(text, nxt, mid))]
        start = nxt
    lines += list(extra)
    lines.append(final(True, cost, {"pages": len(pages), "complete": True}))
    return stream(*lines)

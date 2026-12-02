# Demo data

Everything in this folder is invented. The people are Pat Example, Sam Sample, Alex Placeholder and Jordan Test; the
organisation is Example Corp; rooms are "Room 2" and "Main Street Office"; links and emails use example.com or example.org.

- `notes/` is a small Obsidian-style notes folder (front matter, `[[wikilinks]]`, `## Log` and `## Meetings` headings). `notes/Commitments/Open.md` is the Commitments module's list, with `me: Jordan Test`, one item due on 2026-12-02 and one overdue.
- `feeds/transcripts/` holds two meeting transcripts from 2026-12-01 (WebVTT and speaker-labelled Markdown).
- `feeds/calendar/` holds the 2026-12-02 calendar feed, one line per event.
- `recorded/` holds agent output for the demo runs (one file per job: meeting-notes, morning-brief, commitments daily and weekly), in the agent fields only (`agent_schema()` in `midstory/proposal.py`).
  `tests/test_demo_data.py` checks that each one matches that schema and passes the storage check with no refusals.

The prompt-injection fixtures are in `tests/fixtures/injection/`, not here.

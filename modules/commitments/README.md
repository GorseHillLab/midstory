Keeps what you owe and what others owe you in one note, from your meeting notes and daily notes, with a weekly nudge.

## The note

One note, `Commitments/Open.md`:

```
---
me: Jordan Test
tags: [commitments]
---

# Open commitments

## I owe

- [ ] Jordan Test: send the onboarding notes (due 2026-12-02) from [[2026-12-01 Weekly planning]]

## Owed to me

- [ ] [[Pat Example]]: send the Q3 numbers (due 2026-12-04) from [[2026-12-01 Budget review]]
```

- `me:` in the front matter is your name as it appears in your notes. Add it yourself; the job asks once if it is missing.
- The line format is `- [ ] <who>: <what> (due <YYYY-MM-DD>) from [[<source note>]]`. `<who>` is the person who does the thing,
  in both sections; the section says which way it runs. The due part is left off when no day was said.
- A line is done when it starts `- [x]`. You can tick it yourself; the daily job also ticks a line when its source note shows
  the item done. Ticked lines stay in the note.

## The jobs

- `daily` (07:45, after the meeting notes job): adds new follow-ups from `Meetings` and `Daily` notes of the last 30 days,
  never twice, and proposes the change to tick items that a note shows done. It adds with `append`, and ticks with `replace`,
  which the kernel always asks you about.
- `weekly` (Monday 08:00): proposes no changes. It turns what is due this week or overdue into up to three information cards.

Both read only `Meetings`, `Daily` and `Commitments` notes and write only in `Commitments`. They start in shadow like every job.
Demo data is in `demo/notes/Commitments/` and `demo/recorded/`.

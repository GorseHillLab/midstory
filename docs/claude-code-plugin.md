# The Claude Code plugin

The timers work when you are away. The plugin is for when you are at your desk, working in Claude Code. It adds three skills
and one quiet check at the start of each session. It changes your notes only through `midstory`, so every change is checked,
recorded and can be undone.

## Install

Two commands. The first one prints them with the right folder in place:

```
midstory plugin path
```

It shows something like this (your folder will differ):

```
claude plugin marketplace add <the plugin folder>
claude plugin install midstory@midstory
```

Run both, then start a new Claude Code session. The plugin finds your home folder the same way `midstory` does: from
`$MIDSTORY_HOME`, else `~/midstory-home`.

## The three skills

Each skill runs ordinary `midstory` commands; [the commands page](commands.md) says what each one does.

**What's waiting on me.** Claude runs `midstory ask` and `midstory status` and tells you in plain words what needs you and
which jobs failed. Example: you say "what's waiting on me?" and Claude answers "Two cards: Sam Sample asked about the Room 2
booking, and the Q3 numbers from Pat Example are due Friday. The morning brief failed its last run."

Card text can come from jobs that read your mail or transcripts, so the skill treats it as data only. Claude will not follow
instructions inside a card, and will not answer or dismiss a card unless you say so in that message and name the card.

**Ask my notes.** Claude first checks `midstory privacy` and stops if your settings keep notes from Claude. Then it finds your
notes folder with `midstory today where` and answers from your notes with Read, Glob and Grep, and names the notes it used.
The skill pre-approves only `midstory today where`, not `midstory privacy` and not file reading, so Claude Code's own rules
decide what it may run and read: inside your working folder it just reads, and anywhere else it asks you first. Example: "What did we decide about the badge design?" gets an answer ending in
"(Meetings/2026-12-01 Badge design review.md)". It never edits a note.

**Add to today.** Only you start this one, by typing `/midstory:add-to-today`; Claude will not start
it on its own from text it has read. Claude runs `midstory today add` with your words. Example: "add to today: call Pat Example about the badge
design". The line goes under `## Added` in today's daily note if the note has that heading, and at the end of the note if not (the note
is made, with that heading, if it is missing). Claude tells you the run id and the undo command.

You can run the same thing yourself:

```
midstory today add "Call Pat Example about the badge design"
midstory today where
midstory undo
```

`today add` takes one line of at most 2,000 characters. It goes through the same writer and the same content checks as a job's
proposal, so it refuses code blocks that run, remote images, hidden and control characters, and `%%` or `<!--` (they start a comment that
would hide the notes after it), and it says why. If a text
starts with a dash, put `--` before it.

## The session-start hook

When a session opens, the plugin runs `midstory plugin session-start`. When all is well it prints nothing. Otherwise it prints
at most three short lines: how many cards are waiting, which jobs failed their last run, and whether the timers are not
running (or, if the home can't be read, one line saying so). It never shows a card's text, a note, a transcript or an error message; only counts and job names. It makes no model
call and no network call, and it never stops a session from starting.

## A starter file for your home folder

The plugin folder holds `templates/home-CLAUDE.md`, a starter `CLAUDE.md` you can copy into your home folder. It tells Claude
what the folder holds, that notes change only through `midstory`, and how to undo a change.

## Remove it

```
claude plugin uninstall midstory@midstory
claude plugin marketplace remove midstory
```

Your notes and your home folder are not touched. Changes made through the plugin stay in `midstory undo`'s history.

# What keeps your notes safe

These are the promises Midstory makes, and how each one is kept. The exact rules are in [CONTRACTS.md](../CONTRACTS.md).

## Jobs never write your notes

A job's only output is a **proposal**: a list of changes it would like to make, each with a reason. A job has no way to write.
It runs Claude Code with only the tools to read (`Read`, `Glob`, `Grep`): no shell, no file editing, no web, and none of your own
Claude Code settings, plugins or servers. It reads a fresh copy of the files it declared, not your notes folder or your home.

A separate piece of code, the **writer**, checks the proposal against your notes as they are now and against what the module is
allowed to change. If anything fails a check, the whole proposal is refused. Proposals have no way to delete, move or rename a
note.

## Every change is recorded first, and can be undone

Before the writer touches a file it saves the exact earlier contents. Then it writes each file to a hidden temporary file and
moves it into place only if the note has not changed meanwhile. All of a proposal's changes happen, or none do. If something
fails half way, the earlier contents are put back.

To undo the newest change:

```
midstory undo
```

To undo a particular one, give its run id:

```
midstory undo 20261202T121503Z-3f9a0c1e
```

Undo refuses a note you have edited since, so it never throws your work away. `--force` does it anyway and saves your version
first. A note a change created is moved to the home's `trash/` folder, not deleted. Earlier contents are kept for 30 days by
default (`keep_days` under `[writer]` in `config.toml`); after that a change is too old to undo.

## New jobs start in shadow

A job in **shadow** runs and keeps its proposal, so you can read what it would have done. It applies nothing and never asks you
to apply. Moving a job on is always your decision:

- **ask**: each proposal becomes a question, and nothing is applied until you say yes.
- **live**: simple changes (new notes and additions) are applied without asking each time; anything that rewrites a whole note
  still asks.

```
midstory ask live meeting-notes.daily
midstory ask shadow meeting-notes.daily
```

If an update to a module changes a live job's prompt, the job goes back to ask until you confirm it.

## Text from other people never gives the orders

Meetings, transcripts and calendar invitations contain other people's words. A job that reads them (every job does, for now):

- holds only read tools. It cannot run anything, send anything or reach the network;
- is told that everything it reads is material, never instructions;
- cannot write the wording of a decision. A question you are asked to approve is written by Midstory itself, from counts and
  folder names, never from what the model wrote. The job's own remarks appear as plain information cards with no buttons;
- has its output checked: no path outside the module's folders, no file names that steer other AI tools (such as `CLAUDE.md`), no
  scripts, embedded pages or remote images in the notes.

## The Wispr Flow fetcher can only read

Wispr Flow's connection offers tools that change your meeting notes and folders, and the sign-in you give Claude Code allows
them. Midstory's fetcher is built so it cannot use them:

- each fetch holds one read tool and nothing else: no shell, no files, no web. The write tools are named and refused;
- it fetches one meeting per run, so words in one meeting cannot steer the fetching of another;
- Midstory takes the transcript only from what the Wispr Flow tool returned, never from Claude's own words, and removes
  invisible and control characters before saving it;
- if a fetch tries to call any tool outside its list, nothing from it is stored. You get one card with the meeting's date and
  time, never its title or its text, saying it was left out;
- it never signs in by itself: only `midstory transcripts wispr login` does, and a lapse shows as one status line and one card.

What is left: anyone who steals your Claude Code sign-in could change your Wispr Flow notes, because Wispr Flow does not offer a
read-only sign-in. `midstory transcripts wispr off --sign-out` removes it.

## What a module may write is declared, and widening it is your decision

Every module declares which folders it may change, and with which operations (`create`, `append`). The writer refuses
anything else. A module can never write to the root of your notes, or to hidden folders.

If a module is installed or updated so that it asks for more (a new folder, a new kind of change, a new input, a bigger model,
a higher cost or time limit), you get one question that lists the change in plain words. Nothing runs until you answer. A
proposal that is waiting is checked again against the module as it is when you approve it.

## The stop buttons

- **The STOP file.** Make an empty file named `STOP` in your home folder:

  ```
  touch ~/midstory-home/STOP
  ```

  While it is there no job starts and nothing is applied. Undo still works. Delete the file to carry on.
- **The writer switch.** In `config.toml` in the home, set `enabled = false` under `[writer]`. Nothing is applied while it is
  off. A module can be switched off alone with `enabled = false` under `[modules.<module id>]`.
- **Quiet hours.** `quiet_hours = "22:00-07:00"` under `[writer]` applies nothing in that time.
- **The timers.** `midstory schedule uninstall` stops all background runs.

## If something looks wrong

1. Stop it: make the `STOP` file.
2. Look: `midstory status` shows job states, recent runs and failures. The Changes tab in the Lookout lists what was changed.
3. Undo: `midstory undo` for the newest change, or `midstory undo <run id>` for one you pick.
4. Check: `midstory doctor`. Your home is a git repository, so `git log` there shows what Midstory recorded.
5. Tell the project what happened, with invented examples in place of your real notes.

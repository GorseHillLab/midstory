# Your first hour

This is the path to follow the first time. Each step says what it does, and what it does not do. Where something is not built
yet, it says "coming".

## No terminal after install

Prefer a window to a terminal? Install Midstory ([install](install.md)), then run one command:

```
midstory setup
```

It opens a setup page in your browser, on this computer only. Pick your notes folder and press **Set up Midstory**, and you
are in the Lookout with this browser paired. The **SETUP**, **SOURCES**, **PRIVACY** and **JOBS** pages (the page keys along the top) then do what steps 2 to
9 below do with commands: the checks and the demo (2 and 3), allowing modules (4, on the WAITING page), the calendar and
transcripts (5 and 6), the timers (7) and moving a job on (9). Changes are made from this computer only; from a phone those
pages are read-only. See [the Lookout on your desktop](lookout-on-your-desktop.md). The steps below are the terminal path, and
every one still works.

## 1. Install and make your home

Follow [install](install.md), then:

```
midstory init ~/midstory-home --vault ~/Notes
```

Nothing in `~/Notes` changes. The output ends with the same next steps as this page, and a table of what may leave your
computer (see [privacy](privacy.md)). In that table, "allowed to run with Claude" only means your privacy settings let
that kind of data go to Claude. It does not mean the module is switched on; step 4 does that.

## 2. Run `doctor`

```
midstory doctor
```

One line per check. A line starts with one of three words:

- `ok:` this is in place.
- `note:` something is waiting for you, and nothing is broken. For example, a module waiting for you to allow it, or the timers
  not installed yet.
- `PROBLEM:` something is wrong, and the line says what to do. `doctor` exits with an error if there is any.

It checks Python and git, that the home opens, that your notes folder exists, can be written and names this home as its
writer, that files in `secrets/` are private, the time zone, the timers, and Claude Code. To also prove your Claude sign-in
works with one tiny real call, add `--live`:

```
midstory doctor --live
```

If `--live` says the test call failed, run `claude` by itself in a terminal, sign in, and run `doctor --live` again. Do this
before step 9: a job that cannot reach Claude shows up only as "failed".

## 3. Run the demo

```
midstory demo
```

The demo copies invented notes (Pat Example, Example Corp and so on) into a temporary folder and runs the built-in jobs on
them. The model's answers are recorded in advance, so there is no model call and no network. For each job it shows what it
proposes as a diff, asks "Apply these changes to the demo notes?", applies them if you say yes, and then undoes everything and
checks the notes are back exactly as they were. Nothing of yours is touched. Add `--yes` to skip the questions, or `--keep` to
keep the demo folder to look at.

## 4. Allow the modules

A **module** is a feature: a set of jobs, with a list of the folders it may change and what it reads. Midstory comes with
three: `meeting-notes`, `morning-brief` and `commitments`. Nothing runs until you allow each one.

```
midstory ask
```

lists what is waiting for you. Each question shows an id (the first six characters) and the options. Answer one with:

```
midstory ask answer q7k2m9 allow
```

(use your own id, and one of the options the question lists: `allow` or `not-now`). Do this for each of the three. When
`midstory ask` says "Nothing is waiting on you", you are done. You can answer the same questions in the Lookout, see step 8.

Allowing a module does not let it write. Its jobs start in **shadow**: they run, and Midstory keeps what they would have done,
but changes nothing. See [safety](safety.md).

## 5. Connect a calendar

Midstory reads your calendar from a private link ("secret address in iCal format"). Most calendar apps have one: look in the
calendar's settings for "secret address", "subscribe" or "publish", and copy the link that starts with `https://` or
`webcal://`. The link is a password for your calendar, so Midstory reads it from standard input, not from the command line.
That keeps it out of your shell history:

```
midstory calendar add
```

The command waits. Paste the link, press Enter, then Ctrl-D. Midstory keeps it in `secrets/calendar.urls` in the home, readable
only by you. Only `https:` and `webcal:` links are used; anything else, including `http://`, is refused. To fetch the calendar
now:

```
midstory calendar refresh
```

After this, the timers refresh it every half hour. `midstory calendar remove` forgets every saved link.

## 6. Choose where meeting transcripts come from

Midstory does not record meetings. It reads transcript files your transcription app already saves: a folder of `.md`, `.txt`,
`.vtt` or `.srt` files. Point it at that folder:

```
midstory transcripts folder ~/Transcripts
midstory transcripts sync
```

`sync` copies new and changed transcripts into the home now. The timers do it every minute after that. Your original files
are only read.

Use LokalBot (the free, open-source meeting recorder)? Turn on its "Meeting note export", pick a folder, and tell Midstory
the files come from LokalBot:

```
midstory transcripts folder ~/LokalBot-Export --app lokalbot
midstory transcripts sync
```

Midstory then takes only the meeting exports in that folder (anything else LokalBot writes there is ignored) and adds a short
header above each one with its title, date, start time in your time zone and participants. The export itself is not changed. A
file LokalBot is still writing waits until it has been quiet for 10 seconds, and a file that cannot be read as an export is
named once. `doctor` says how many exports it found. This was built from LokalBot's public description of the export, so if
`doctor` finds none, check that the file names start with the date and that each file begins with a front matter block.

No transcription app? Drop recordings (`.m4a`, `.mp3`, `.wav` and similar) into a folder and Midstory transcribes them on
this computer with a speech-to-text program you install yourself (`parakeet-mlx` or `mlx_whisper` on a Mac, `whisper-cli` or
`whisper` elsewhere). The recordings never leave the computer and are never changed or deleted:

```
midstory transcripts audio ~/Recordings
midstory transcripts audio-run
```

`doctor` says which program it found, or how to install one.

## 7. Start the timers

```
midstory schedule install
```

This installs one timer that runs `midstory tick` every minute: it syncs your sources and runs the jobs that are due. It also
keeps the Lookout (step 8) running in the background (add `--no-lookout` to skip that; on a computer that uses cron there is no
background service, so start it yourself, see step 8). To see the files it would write and the commands it would run first,
without changing anything, add `--dry-run`. If the Mac app already set up the timers for this home, it refuses unless you add `--take-over`. See what runs when:

```
midstory schedule show
```

Check on things any time:

```
midstory status
```

Jobs are in shadow, so the timers change none of your notes yet.

## 8. Open the Lookout

```
midstory lookout open
```

This opens a one-time pairing page in your browser (it needs the background service from step 7; if you skipped it, run
`midstory lookout` in a spare terminal first). If the Lookout isn't running, the command says how to start it and opens
nothing. The first time, a device has to be paired: the page
shows a **Pair this device** button, and pressing it pairs that browser (one press, within 10 minutes; `midstory lookout open`
makes a new link, and `midstory lookout pair` prints one instead of opening it).
Then it looks like an old control console: four lamps at the top, and one page key for each page, along the top too (F1 to F9 on
a keyboard): WAITING (your decisions, one at a time, with Prev and Next), TODAY, STATUS, CHANGES, JOBS, SOURCES, PRIVACY and
SETUP. A lamp stays dark while all is well, glows amber when something needs a look and red when something is wrong. To keep it as an app with its own window and icon, follow
[the Lookout on your desktop](lookout-on-your-desktop.md). To answer from your phone, follow
[the Lookout on your phone](lookout-on-your-phone.md).

## 9. Your first decision

A job in shadow runs by itself on its schedule (see `midstory schedule show`). To see what one would do right now, run it by
hand. This calls Claude with your own sign-in, so it needs the sign-in from step 2, and it takes a minute or two:

```
midstory run meeting-notes.daily --dry-run
```

`--dry-run` prints the changes it would make and changes nothing. (Without it, a job in shadow keeps the proposal and
changes nothing.) If the run fails, Midstory says the cause when it knows it: Claude Code is not signed in (see step 2), its
usage limit is reached, or `claude` was not found. It also prints the path of the run's log. If it says "refused", the message names the note or folder it could not
change.

To let a job act, ask to move it on. The careful step is **ask**: each proposal becomes a question like "File 5 changes from
Meeting notes?", with a count of what changes and where. The Lookout shows the diff to read; in the terminal, `midstory ask`
lists the questions and `midstory ask show ID` prints one in full, with the whole diff. Nothing is applied until you say yes.

```
midstory ask confirm meeting-notes.daily
```

Or, once you trust a job, **live**: it files new notes and additions on its own (replacing a note still asks), and each run
prints the id to undo it with (step 10).

```
midstory ask live meeting-notes.daily
```

Either command raises one question; nothing changes until you answer it yes (`midstory ask`, then `midstory ask answer <id> yes`).
After that, run the job again (`midstory run meeting-notes.daily`) or wait for its next scheduled run. It then raises the
question "File 5 changes from Meeting notes?", and your yes applies them. The offer that comes after a clean week (step 11)
gives you the same two choices.

## 10. Undo

Every change made is recorded first. To put back the newest one:

```
midstory undo
```

Or name a run (the id is in the Changes tab, or printed when the change was made):

```
midstory undo 20261202T121503Z-3f9a0c1e
```

If you edited a note after the change, undo refuses rather than overwrite your edit. `--force` undoes it anyway, saving your
version first.

## 11. After a clean week in shadow

Watch a job in shadow for a week. When it has run cleanly for seven days (at least five good runs, none failed or refused),
Midstory asks you once whether to let it file its changes: **ask** (it asks before each change), **live** (it files new notes
and additions on its own; replacing a note still asks) or **not now** (asked again in two weeks). You don't have to wait for
the offer:

```
midstory ask live meeting-notes.daily
```

To go back at any time:

```
midstory ask shadow meeting-notes.daily
```

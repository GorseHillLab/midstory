# Your first hour

This is the path to follow the first time. Each step says what it does, and what it does not do. Where something is not built
yet, it says "coming".

**A phone is optional.** Everything here works on the computer alone. To answer from a phone you also need Tailscale on both the
computer and the phone (step 8 and [the phone guide](lookout-on-your-phone.md)). The iPhone and Watch apps are not available to
testers yet; on a phone, use the Lookout in the phone's browser.

## Two ways to follow this page

**In a terminal.** Every step below is a command. [The commands page](commands.md) lists them all.

**In the Mac app.** The app does steps 1, 7 and 8 for you and shows the rest as pages in its window. Where the app does a step
differently, the step has a line that starts "In the Mac app:". The app is for Apple-silicon Macs with macOS 14 or newer.
[The apps guide](apps.md) covers its window and menus, and the iPhone and Watch apps (which testers can't install yet).

The newest signed release is **Midstory 0.1.5**, signed and notarized by Apple, so it opens like any other app. It is an early
preview: download `Midstory-0.1.5.zip` from the Releases page of the Midstory repository on GitHub. Open the zip and drag
**Midstory** into **Applications**. If you
open it from Downloads instead, it offers to move itself there and asks first; it never moves without your yes. **From 0.1.5
the app updates itself**: **Check for Updates…** offers each new version and installs it when you say yes.

When you open the app for the first time it asks where Midstory should keep its home (the folder for its settings, records and
undo history; not your notes). Press **Make a new home…** (the folder panel suggests the name `midstory-home`) or **Choose an
existing home…**. The app remembers the choice. Then the window shows the setup page: press **Start setting up**, pick your
notes folder, check the time zone and press **Set up Midstory**. The window carries on as the Lookout, already paired. Then
press **Install the timers and the Lookout service** on the Setup page. If the window instead says "Midstory's background
services aren't running", press **Install background services**.

## No terminal after install

You can also do the whole first hour from pages, with one command to start. Install Midstory ([install](install.md)), then run:

```
midstory setup
```

The page it opens first looks like this:

<img src="images/desktop-setup-start.png" alt="The first-run setup page on a computer with no Midstory home yet: a title tab reading Set up Midstory, a sentence saying Midstory will make its own folder, and a Start setting up button" width="600">

It opens a setup page in your browser, on this computer only. Press **Start setting up**, pick your notes folder and press
**Set up Midstory**, and you are in the Lookout with this browser paired. Then press **Install the timers and the Lookout
service** on the Setup page, so the Lookout keeps running without the terminal. The **Setup**, **Sources**, **Privacy** and
**Jobs** pages (listed on **More**) then do what steps 2 to 9 below do with commands: the checks and the demo (2 and
3), allowing modules (4, on the Waiting page), the calendar and transcripts (5 and 6), the timers (7) and moving a job on (9).
Changes are made from this computer only; from a phone those pages are read-only. See
[the Lookout on your desktop](lookout-on-your-desktop.md). The steps below are the terminal path, and every one still works.

The Mac app has no terminal at all. Its menu has **Install the midstory command**, which links `midstory` into
`~/.local/bin`, if you want the commands too (open a new Terminal window after, and `~/.local/bin` must be on your path).

## 1. Install and make your home

Follow [install](install.md), then:

```
midstory init ~/midstory-home --vault ~/Notes
```

Nothing in `~/Notes` changes. The output ends with the same next steps as this page, and a table of what may leave your
computer (see [privacy](privacy.md)). In that table, "allowed to run with Claude" only means your privacy settings let
that kind of data go to Claude. It does not mean the module is switched on; step 4 does that.

In the Mac app: the home you chose at first launch and the setup page do this step. There is no table; the **Privacy** page (on
**More**) shows the same thing.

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

In the Mac app: the **Setup** page (on **More**) shows the same checks, with a button to check your Claude sign-in (one tiny real
call, only when you press it). If the app can't find the `claude` command, a banner says so and tells you to install Claude Code
before the jobs run.

## 3. Run the demo

```
midstory demo
```

The demo copies invented notes (Pat Example, Example Corp and so on) into a temporary folder and runs two built-in jobs on
them, `meeting-notes.daily` and `morning-brief.daily`. The model's answers are recorded in advance, so there is no model call and no network. For each job it shows what it
proposes as a diff, asks "Apply these changes to the demo notes?", applies them if you say yes, and then undoes everything and
checks the notes are back exactly as they were. Nothing of yours is touched. Add `--yes` to skip the questions, or `--keep` to
keep the demo folder to look at.

In the Mac app: the **Setup** page (on **More**) has a **Try the demo** button. It runs the same demo.

## 4. Allow the modules

A **module** is a feature: a set of jobs, with a list of the folders it may change and what it reads. Midstory comes with
three: `meeting-notes`, `morning-brief` and `commitments`. Nothing runs until you allow each one.

```
midstory ask
```

lists what is waiting for you. Each question shows an id in square brackets (six characters) and the options. Answer one with:

```
midstory ask answer q7k2m9 allow
```

(use your own id, and one of the options the question lists: `allow` or `not-now`). Do this for each of the three. When
`midstory ask` says "Nothing is waiting on you", you are done. You can answer the same questions in the Lookout, see step 8.

In the Mac app: open the **Waiting** page in the window and answer each question there. The tray icon in the menu bar shows how
many questions are waiting; choosing its first line opens the window on the Waiting page.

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

In the Mac app: use the **Sources** page (on **More**). Paste the link there once; the page never shows it again and says how many
links are saved.

<img src="images/desktop-sources.png" alt="The Sources page: a calendar card with a box for a private link and a Save the link button, then a transcripts card with a folder box, a choice of app and a Save the folder button, then the audio recordings card" width="600">

## 6. Choose where meeting transcripts come from

Midstory does not record meetings. It reads the transcripts your transcription app already saves.

**We recommend [LokalBot](https://lokalbot.com).** It is free and open source, records and transcribes meetings on your
computer (no bot joins the call), and also does dictation: hold **⌥ Space**, talk, and your words appear at the cursor, in your
notes app or anywhere else. On a Mac it needs Apple silicon and macOS 15 or newer (Midstory itself runs on macOS 14); it also
has Windows and Linux versions, still in alpha. Its site has the download and the other ways to install it.

In LokalBot, turn on **Meeting note export** (Settings > Meetings) and pick a folder. Then tell Midstory the files come from
LokalBot:

```
midstory transcripts folder ~/LokalBot-Export --app lokalbot
midstory transcripts sync
```

`sync` copies new and changed meeting notes into the home now. The timers do it every minute after that. Your original files
are only read. Midstory takes only the meeting notes in that folder (anything else there is ignored) and adds a short header
above each one with its title, date, start time in your time zone and participants. The note itself is not changed. A file
LokalBot is still writing waits until it has been quiet for 10 seconds, and a file that cannot be read as a meeting note is
named once. `doctor` says how many it found. This was built from LokalBot's public description of the export, so if `doctor`
finds none, check that the file names start with the date and that each file begins with a front matter block.

Use another app? Point Midstory at the folder where it saves transcripts (`.md`, `.txt`, `.vtt` or `.srt` files):

```
midstory transcripts folder ~/Transcripts
midstory transcripts sync
```

No transcription app? Drop recordings (`.m4a`, `.mp3`, `.wav` and similar) into a folder and Midstory transcribes them on
this computer with a speech-to-text program you install yourself (`parakeet-mlx` or `mlx_whisper` on a Mac, `whisper-cli` or
`whisper` elsewhere). The recordings never leave the computer and are never changed or deleted:

```
midstory transcripts audio ~/Recordings
midstory transcripts audio-run
```

`doctor` says which program it found, or how to install one.

**`whisper-cli` needs a speech model.** Unlike the others it does not come with one. Download a Whisper model file in the
`ggml` format (the `ggml-base.en.bin` file from the whisper.cpp project's model downloads is a good size to start with), put it
anywhere on this computer, then tell Midstory where it is, either with the `MIDSTORY_WHISPER_MODEL` environment variable (the
path to the file) or with `whisper_model = "<path>"` under `[audio]` in `config.toml`. Until you do, the Sources page says "The
speech-to-text program is installed, but it has no speech model yet", and `doctor` and `transcripts audio-run` give the
exact setting to add.

In the Mac app: the **Sources** page (on **More**) sets the transcripts folder, the app that wrote it (LokalBot is listed
first, as **LokalBot, recommended (free, open source and private)**) and the audio folder.

## 7. Start the timers

```
midstory schedule install
```

This installs a timer that runs `midstory tick` every minute: it syncs your sources and runs the jobs that are due. It also
installs a second background service that keeps the Lookout (step 8) running (add `--no-lookout` to skip that; on a computer
that uses cron there is no background service, so start it yourself, see step 8). To see the files it would write and the commands it would run first,
without changing anything, add `--dry-run`. If the Mac app already set up the timers for this home, it refuses unless you add `--take-over`. See what runs when:

```
midstory schedule show
```

Check on things any time:

```
midstory status
```

Jobs are in shadow, so the timers change none of your notes yet.

In the Mac app: press **Install the timers and the Lookout service** on the Setup page (or **Install background services** in
the window, if it offers that). It is the same step. **Remove background services** in the app's menu takes them away again;
do that before you put the app in the Trash. If you later run `midstory schedule install` in a terminal, it refuses while the
app owns the timers, unless you add `--take-over`.

<img src="images/desktop-setup.png" alt="The Setup page scrolled down: the Timers and the Lookout service card with the Install the timers and the Lookout service button, then Connect your data and Try it, with the four buttons down the left" width="600">

## 8. Open the Lookout

```
midstory lookout open
```

This opens a one-time pairing page in your browser (it needs the background service from step 7; if you skipped it, run
`midstory lookout` in a spare terminal first). If the Lookout isn't running, the command says how to start it and opens
nothing. The first time, a device has to be paired: the page
shows a **Pair this device** button, and pressing it pairs that browser (one press, within 10 minutes; `midstory lookout open`
makes a new link, and `midstory lookout pair` prints one instead of opening it).
Then it looks like a pocket organizer: a small screen with the page's name in a tab, and four buttons (F1 to F4 on a keyboard):
Waiting (your decisions, one at a time, with Prev and Next), Today, Changes and More. **More** lists Status, Jobs, Sources,
Privacy and Setup. One quiet line under the tab reads "Timer · Lookout · Claude" while all is well, and turns into a dark block
that says what is wrong when something needs a look. To keep it as an app with its own window and icon, follow
[the Lookout on your desktop](lookout-on-your-desktop.md). To answer from your phone, follow
[the Lookout on your phone](lookout-on-your-phone.md). This is the Today page on a phone:

<img src="images/phone-today.png" alt="The Today page on a phone: a title tab reading Today, the day's calendar, the Commitments list with checkboxes and Add a note links, and the four-button bar along the bottom" width="240">

In the Mac app: there is nothing to open. The window is the Lookout, and the app has already paired it. It has the same four
buttons as the browser. The menu bar tray shows how many questions are waiting. To pair a phone, press **Pair a phone…** in the
toolbar; it shows a code that works once, for two minutes, and needs a Tailscale name set up first (since 0.1.4 the app has a **Set up Tailscale for my phone** button that does it for you; see the phone guide). **Devices…** in the app's menu lists what is paired.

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

When jobs fail like this on their own schedule, the status says the cause once, however many jobs it stopped, with what to do:
sign in again, or wait for the limit to reset. The jobs run again at their next time, so you don't need to start them by hand.

To let a job act, ask to move it on. The careful step is **ask**: each proposal becomes a question like "File 5 changes from
Meeting notes?", with a count of what changes and where. The Lookout shows the diff to read; in the terminal, `midstory ask`
lists the questions and `midstory ask show ID` prints one in full, with the whole diff. Nothing is applied until you say yes.

<img src="images/phone-decision.png" alt="A decision card on a phone, with a title tab, File them and Not these buttons above the four-button bar" width="240"> <img src="images/phone-change.png" alt="The changes shown line by line on a phone before you approve them" width="240">

```
midstory ask confirm meeting-notes.daily
```

Or, once you trust a job, **live**: it files new notes and additions on its own (replacing a note still asks), and each run
prints the id to undo it with (step 10). **Back up your notes first** (a copy of the folder, or git) before you let a job file
changes on its own.

```
midstory ask live meeting-notes.daily
```

Either command raises one question; nothing changes until you answer it yes (`midstory ask`, then `midstory ask answer <id> yes`).
After that, run the job again (`midstory run meeting-notes.daily`) or wait for its next scheduled run. It then raises the
question "File 5 changes from Meeting notes?", and your yes applies them. The offer that comes after a clean week (step 11)
gives you the same two choices.

In the Mac app: the **Jobs** page (on **More**) has **Ask before each change**, **Let it file changes** and **Back to shadow**.
Each raises the same question on the Waiting page. The page has no button to run a job now, so to try `run --dry-run` use a
terminal (see **Install the midstory command** above), or wait for the job's next scheduled run.

## 10. Undo

Every change made is recorded first. To put back the newest one:

```
midstory undo
```

Or name a run (the id is on the Changes page, or printed when the change was made):

```
midstory undo 20261202T121503Z-3f9a0c1e
```

If you edited a note after the change, undo refuses rather than overwrite your edit. `--force` undoes it anyway, saving your
version first.

In the Mac app: the **Changes** page has an **Undo** button for each run.

<img src="images/phone-undo.png" alt="The Changes page on a phone, with an Undo button on each recent change" width="240">

## 11. After a clean week in shadow

Watch a job in shadow for a week. When it has run cleanly for seven days (at least five good runs, none failed or refused),
Midstory asks you whether to let it file its changes: **ask** (it asks before each change), **live** (it files new notes and
additions on its own; replacing a note still asks) or **not now** (asked again in two weeks). If you don't answer, the
question closes after a week with nothing changed and is asked again within a day, so after a few weeks away there is still
one question per job, and the job stays in shadow. In the Mac app and the browser, the **Jobs** page (on **More**) shows each
job's state, with the buttons for these choices:

<img src="images/desktop-jobs.png" alt="The Jobs page: a card for each job with its state, when it runs next and its last result, and buttons such as Ask before each change, Let it file changes and Back to shadow" width="600">

You don't have to wait for the offer:

```
midstory ask live meeting-notes.daily
```

To go back at any time:

```
midstory ask shadow meeting-notes.daily
```

Like the other two, this raises a question: the job moves back to shadow when you answer it yes.

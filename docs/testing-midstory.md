# Testing Midstory: a guide for testers

Thank you for trying Midstory. This page says what to try, what to write down, and how to send a report that helps without
sharing your notes or accounts.

What we want to learn is simple: can you get to the end of [your first hour](first-hour.md) in under an hour, and are the
jobs still running a week later? Anything that slows you down, confuses you or breaks is useful to us. You do not need to
fix it or work out why.

## Getting Midstory

**On a Mac (Apple silicon, macOS 14 or newer):** use the app.

1. On the repository's **Releases** page on GitHub, download `Midstory-0.1.5.zip`. You don't need a GitHub account.
2. Open the zip. You get **Midstory**.
3. Drag **Midstory** into your **Applications** folder *before* you open it. The app won't set up its background services
   from Downloads, a disk image or a temporary folder, because the services would point there and break. If you open it from
   one of those places, it offers to copy itself into Applications and open the new copy; say yes.
4. Open it from Applications. It is signed and checked by Apple, so macOS asks once whether you want to open an app you
   downloaded from the internet. Say yes.

What the first launch asks:

- where its **home** goes: **Make a new home…** or **Choose an existing home…**. The home is a folder for Midstory's own
  settings and records, not your notes;
- whether Midstory may send you notifications (macOS asks; the count of what is waiting also shows in the menu bar);
- then it shows the setup page in its window. Pick your notes folder there and carry on. This takes the place of
  `midstory setup` in [your first hour](first-hour.md).

If Claude Code is not found, a banner says so. Install it and sign in before the jobs run.

**Updates come through the app from 0.1.5.** Install 0.1.5 by hand once; after that, **Check for Updates…** in the menu (or
the app's own daily check, if you allow it) offers each new version and installs it when you say yes. Earlier previews (0.1.4
and before) have no update feed: to get 0.1.5, download its zip, quit Midstory, drag the new **Midstory** into
**Applications** and choose **Replace**, then open it. (If you end up with a second copy called "Midstory 2" instead, drag the old **Midstory** to the
Trash and drag the new one in again.) Your home and settings stay as they are. On its first launch the new copy brings the
background services onto the new version by itself, if you had installed them, so you don't set anything up again.

**The terminal commands on this page** need the `midstory` command ([every command](commands.md) lists them all). In the app's menu bar item choose **Install the midstory
command** (optional). The app's home is the one you chose, not `~/midstory-home`, so add `--home <your home folder>` to each
command, or set `MIDSTORY_HOME` to it.

**On Linux, or to use only the terminal on a Mac:** install from a clone of the repository. [Install](install.md) has the
steps.

## Before you start

- Midstory never changes your notes in the first week. New jobs start in **shadow**: they run, and Midstory keeps what they
  would have done, but writes nothing. Your notes are only read. See [safety](safety.md).
- Midstory sends data to Claude only as far as your privacy settings allow. See [privacy](privacy.md).
- Have Claude Code installed and signed in. If you don't, [install](install.md) tells you how.
- If you want Midstory to read your meetings, install [LokalBot](https://lokalbot.com), the app we recommend for meeting
  transcripts and dictation, and turn on its **Meeting note export** before step 6 of the first hour.

## 1. The first hour

Follow [your first hour](first-hour.md) from the top, in order. Start a clock when you begin. Use the terminal steps, or
`midstory setup` if you would rather click. (In the Mac app, the setup page in its window is the same thing.)

While you go, write down:

- the time you started, and the time you finished (or the step you gave up on);
- every step where you stopped to think, re-read something or looked for help, and what you were unsure about;
- anything the page told you to expect that did not happen;
- any message you did not understand. Copy it as it was written.

Don't worry about wording. A line such as "step 5: didn't know where to find the calendar link" is enough.

## 2. A week of the timers

The timers are what make Midstory a chief of staff and not a program you remember to run, so this week matters as much as the
first hour. Install them (step 7 of the first hour) and then carry on with your week as usual.

Once a day, or whenever you remember, run:

```
midstory status
```

It stays quiet when all is well. Note down the day of any failure, and any question that turned up in the Lookout or in
`midstory ask` that you did not understand. When you are not sure whether the timers are still running, check:

```
midstory schedule show
midstory doctor
```

At the end of the week, write down:

- did the jobs run every day, as far as you can tell?
- did any of them fail, and did the failure fix itself?
- what did the shadow runs propose, and would you have wanted it? (Read the proposals yourself. Don't send them to us unless
  you are happy to.)
- did you ever feel unsure what Midstory was doing, or what it could see?

## 3. When something goes wrong: send a report

Run:

```
midstory report
```

It writes one plain-text file in the `logs` folder of your Midstory home and tells you where. It also prints a short summary
of what is inside. To choose where the file goes:

```
midstory report --out ~/midstory-report.txt
```

The report holds:

- the versions of Midstory, Python, your operating system and Claude Code;
- whether the timers and the Lookout service are installed and running;
- the lines `midstory doctor` prints;
- each module and job, with its state and schedule, and for its last 10 runs: how it ended, how long it took, what it cost
  and the kind of error;
- how many questions and cards are waiting, and how many input files were handed to jobs, counted by kind;
- the last 50 lines of each log file.

It is built so that it does **not** hold your notes, note or folder names, meeting transcripts, calendar events or links, the
titles or text of questions, what jobs proposed, your ntfy topic, device codes, email addresses, user or host names, IP
addresses, or any path on your computer (paths show as `<home>/...`, `<notes>/...` or `<path>`).

**Read it before you send it.** Open the file in any text editor. The facts and numbers are taken only from fields Midstory
writes itself, but the doctor lines and the logs are free text, and a clean-up by pattern can miss something, such as a
person's name in the middle of a sentence. If you see anything you would rather not share, delete that line. Nothing breaks if
you do.

Then send the file, with your written notes from steps 1 and 2, to the person who asked you to test. Don't send your home
folder, your `secrets` folder or screenshots of the Lookout without looking at them first.

## 4. Removing Midstory afterwards

Stop the timers and the Lookout service first. They are the only things Midstory leaves running:

```
midstory schedule uninstall
```

If you used the Mac app, follow "If you used the Mac app" in [install](install.md#removing-midstory) instead; it also covers the
app's keychain items and the app itself.

Then, if you want Midstory's saved copies of any change it made, keep the home folder; if not, delete it. In the first
week nothing was written to your notes, so there is nothing to undo. If you did let a job go live and want to undo its changes,
do that before you delete the home (see [safety](safety.md)).

```
rm -r ~/midstory-home
```

Use the folder you gave to `midstory init` (or the home you chose in the app) if it was not that one. Remove the `.midstory-writer` marker file from your notes
folder if you like (it is a small file that says which home may write there), and then the program itself:

```
uv tool uninstall midstory
```

(or `pipx uninstall midstory`). The calendar link and ntfy topic live only in the home's `secrets` folder, so deleting the home
deletes them. If you shared a calendar link or a phone notification topic only for this test, you may also want to turn that
link off in your calendar app.

## The demo video

The repo can make its own demo video, about three minutes long: the Mac app and a phone, a proposal, the change shown, your yes,
the note updated, then undo. It has captions, and it can carry a voice. From a checkout of the repo:

```
uv run python tools/demo_video.py
```

It needs Chrome (or Chromium) and `ffmpeg` on your computer; give their paths with `--chrome` and `--ffmpeg` if it cannot find
them. Options: `--dark` for the dark look, `--frames-only` to stop after the pictures (no `ffmpeg`), `--out DIR` to write
somewhere else and `--narration DIR` to add a voice (below). Without `--narration` the video is silent.

What it does: it builds the same demo home as `midstory demo` (invented notes, recorded agent answers), starts a Lookout on this
computer only, and drives a headless Chrome through it, so no window opens. The yes and the undo are real button presses in the
page, the same form posts a phone makes. Each phone scene is a phone-sized screenshot beside its caption on a 1920 by 1080
picture. A Mac scene is the real Lookout page at desktop width inside a window that is drawn around it (the three window buttons,
the title "Midstory" and the **Pair a phone…** button), not a picture of the app. `ffmpeg` joins the scenes with short
cross-fades. The scenes and their captions are one list near the top of `tools/demo_video.py`.

### The pictures in the README and the guides

`uv run python tools/demo_video.py --stills DIR` makes no video. It writes the README's and the guides' pictures into `DIR`:
phone and desktop shots of the real Lookout pages on the demo's invented notes, and the first-run setup page on a second
temporary home. It needs Chrome (or Chromium), and runs the same leak check on each page first. To remake them:

1. Write into a temporary folder, never straight into `docs/images`.
2. Open every picture and look at it: invented data only, nothing from your own computer, nothing cut off, and the button the
   guide names in view.
3. Copy into `docs/images` only the pictures you meant to change. Another run makes slightly different bytes for the rest.

### Adding a voice

The captions are also the lines to read, and they stay on screen, so the video still works with the sound off.

1. Record the lines. Pick a folder outside the repo, for example `~/Movies/midstory-narration`:
   ```
   uv run python tools/record_narration.py --out ~/Movies/midstory-narration
   ```
   This works on a Mac only. It records with macOS's own recorder, a small Swift program in `tools/` that is built the first time
   (it needs `swiftc`, from Apple's command line tools: `xcode-select --install`), from the input chosen in System Settings,
   Sound, Input. The first time, macOS asks whether your terminal app (Terminal, or the editor you run it in) may use the
   microphone: say yes, then record that first line again (if you said no, switch that app on in System Settings, Privacy &
   Security, Microphone). For each scene it shows the line and what is on screen. Press Enter, wait for "Recording", read the
   line, press Enter again. It plays the clip back; press Enter to keep it, `r` to record it again, `s` to skip or `q` to quit.
   Scenes that already have a clip are skipped unless you add `--redo`, and `--scene ID` records one line. The clips are
   `<scene id>.wav` files, one for each scene.

   You can also record the lines any other way, for example as Voice Memos on a phone: give each file its scene's id
   (`title.m4a`, `privacy.m4a` and so on; the ids are in the storyboard) and put them in one folder.
2. Make the video with the voice:
   ```
   uv run python tools/demo_video.py --narration ~/Movies/midstory-narration
   ```
   Every scene needs a clip (the title and closing cards too). If one is missing, the tool lists them and stops (exit 2) before it
   renders anything; a file that matches no scene gets a warning, because a renamed scene leaves its clip behind. Clips named
   `<scene id>.wav`, `.m4a`, `.aif`, `.aiff` or `.mp3` all work. Your files are never changed: the tool trims the silence at both
   ends of a copy in the work folder, along with the tap that starts or stops a phone recording. No file's tags reach the video
   (a voice memo's title can be the place where it was recorded).

Each scene lasts as long as its line takes to say, plus a short lead-in after the fade, a short tail and half the pause it has
in the silent video. The clips are mixed into one track and set to a steady volume, and the audio is in the same `midstory-demo.mp4`. The tool prints the
video's length and warns if it is outside 150 to 200 seconds.

The README's video is this tool's narrated output, uploaded to GitHub rather than kept in git (a new render would add megabytes to
the history each time). To replace it, drop the new `midstory-demo.mp4` into the comment box of a new issue on GitHub without
posting it, copy the `user-attachments/assets` address GitHub writes there, and swap it into the README. The leak scanner lets that
one kind of GitHub address through (a random id that names no one) and still refuses every other GitHub address.

It uses only invented data (Pat Example and friends), calls no model and sends nothing anywhere. Before each screenshot it checks
the page for a file path, this computer's names, your user name and a network name, and stops if one is there; pages that show
paths (Setup) are not in the video. The output stays in `build/demo-video/` (the `midstory-demo.mp4` and the frames it was made
from), which git ignores. The tests cover the scenes, the check, the window frame, the clip handling, the `ffmpeg` commands and the
recorder's loop, but never render the whole video or use a microphone.

# Testing Midstory: a guide for testers

This page is for anyone trying Midstory. It says what to try, what to write down, and how to send a report that helps without
sharing your notes or accounts.

What we want to learn is simple: can you get to the end of [your first hour](first-hour.md) in under an hour, and are the
jobs still running a week later? Anything that slows you down, confuses you or breaks is useful to us. You do not need to
fix it or work out why.

## Getting Midstory

**On a Mac (Apple silicon, macOS 14 or newer):** use the app.

1. [Download `Midstory-0.1.5.zip` from the latest release](../../../releases/latest). You don't need a GitHub account.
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

**On a phone:** the iPhone and Watch apps are not available to testers yet. Use the Lookout in the phone's browser (see
[the Lookout on your phone](lookout-on-your-phone.md)); it needs Tailscale on both devices.

**On Linux, or to use only the terminal on a Mac:** install from a clone of the repository. [Install](install.md) has the
steps.

## Before you start

- Midstory never changes your notes in the first week. New jobs start in **shadow**: they run, and Midstory keeps what they
  would have done, but writes nothing. Your notes are only read. See [safety](safety.md).
- Midstory sends data to Claude only as far as your privacy settings allow. See [privacy](privacy.md).
- Have Claude Code installed and signed in, on a plan or account that includes it. The jobs use your own Claude usage. If you
  don't have it, [install](install.md) tells you how.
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

Then send it. Open an issue with the **Tester report** form: [open the form](../../../issues/new/choose). Paste the report's text into
its last box, after you have read it, and add your written notes from steps 1 and 2 in the other boxes.

- **An issue is public.** Anyone can read it. Never post transcripts, calendar links, ntfy addresses or screenshots of the
  Lookout without checking them first. Don't post your home folder or your `secrets` folder at all.
- **For a security problem, never open an issue.** Use private reporting instead (see [SECURITY.md](../SECURITY.md)).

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

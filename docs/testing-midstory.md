# Testing Midstory: a guide for testers

Thank you for trying Midstory. This page says what to try, what to write down, and how to send a report that helps without
sharing your notes or accounts.

What we want to learn is simple: can you get to the end of [your first hour](first-hour.md) in under an hour, and are the
jobs still running a week later? Anything that slows you down, confuses you or breaks is useful to us. You do not need to
fix it or work out why.

## Before you start

- Midstory never changes your notes in the first week. New jobs start in **shadow**: they run, and Midstory keeps what they
  would have done, but writes nothing. Your notes are only read. See [safety](safety.md).
- Midstory sends data to Claude only as far as your privacy settings allow. See [privacy](privacy.md).
- Have Claude Code installed and signed in. If you don't, [install](install.md) tells you how.

## 1. The first hour

Follow [your first hour](first-hour.md) from the top, in order. Start a clock when you begin. Use the terminal steps, or
`midstory setup` if you would rather click.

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

Then, if you want Midstory's saved copies of any change it made, keep the home folder; if not, delete it. In the first
week nothing was written to your notes, so there is nothing to undo. If you did let a job go live and want to undo its changes,
do that before you delete the home (see [safety](safety.md)).

```
rm -r ~/midstory-home
```

Use the folder you gave to `midstory init` if it was not that one. Remove the `.midstory-writer` marker file from your notes
folder if you like (it is a small file that says which home may write there), and then the program itself:

```
uv tool uninstall midstory
```

(or `pipx uninstall midstory`). The calendar link and ntfy topic live only in the home's `secrets` folder, so deleting the home
deletes them. If you shared a calendar link or a phone notification topic only for this test, you may also want to turn that
link off in your calendar app.

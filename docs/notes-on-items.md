# Add a note to one line

Sometimes you only want to tell Midstory one thing about one line: "also bring the Q3 numbers", or "say send the budget to Pat by
Friday". Every note is tied to one line, so Midstory never has to guess which line you mean. There are two kinds.

- **Detail.** Added at once, as an indented sub-line under the line:

  ```text
  - Send the agenda to Sam Sample
    - also bring the Q3 numbers
  ```

  The sub-line is indented the way the note already is: under a numbered item such as `10. Call Pat` it nests four spaces, in a
  note that indents list lines with tabs it uses a tab, and a second detail lines up under the first.

  It is your own change, so it goes through the same guarded writer as `midstory today add`: the same content checks, a record,
  a line in history, and `midstory undo RUN` puts the file back exactly as it was. In the Lookout, the Changes page has an Undo
  button for it.
- **Reword.** Not applied by this step. Midstory keeps your wording as a request for the job that owns the line. On its next run
  the job proposes a change to that one line, and you see the difference and answer yes or no, as with any change. For now only
  lines in your Commitments note (`Commitments/Open.md`) can be reworded; anything else can take a detail.

## From the Lookout (including a phone)

On the Today page, each line of your Commitments and each line of today's daily note has a small **Add a note** link. It opens a
page with the line, one text box (the phone keyboard's microphone works in it) and two buttons: **Add as detail** and **Ask to
reword** (only on Commitments lines). Adding a note is allowed from a paired phone because it is your own change and can be undone,
like answering a question. Changing setup is still only done from the computer.

A note can be at most 2,000 characters, on one line, as plain text. It is refused if it holds a code block, a remote image, a
risky link or control characters. A note that already holds code is not rewritten: Midstory tells you, and changes nothing.

## From the command line

```text
midstory note items                  # today's lines and their ids
midstory note detail ITEM "text"     # add a sub-line now (undoable)
midstory note reword ITEM "text"     # keep a request to reword the line
```

An item id is the note's path, an `@`, and a short code made from the line's text, such as `Commitments/Open.md@1c908498`. It
stays the same for as long as the line does. If the line has changed or moved since you listed it, or the same line appears twice in
the note, Midstory says so in plain words and changes nothing.

## What a reword request does

- It is stored in your Midstory home, in `requests/commitments/`, one file per request, readable only by you.
- It is shown only to the Commitments daily job, as data: the line as it is now and your words, in quotes. The job's prompt tells it
  to use your words only to reword that one line, and to ignore anything else in them. Because the job can only write to
  `Commitments/` and only as the module allows, a request cannot widen what it may write, whatever it says.
- The job proposes one `replace` of `Commitments/Open.md`. Like any replace, it needs your yes, and the WAITING page shows the
  difference first.
- **A run that was shown a request never applies anything without asking you**, whatever the job's state. A job you have let
  file its changes without asking (`live`) raises a question for that run, so words in a request can never make a job write on
  their own. The rule is one function the runner always passes through (`state_for_run`).
- **A new job in `shadow` asks about the lines you asked about, and only those.** If the job proposed a change to just the lines
  you asked to reword in a note, you get one question for that note ("Reword this line in Commitments?", or "Reword these 3 lines
  in Commitments?") with the difference shown; nothing else the job proposed is asked or applied. Yes changes those lines together,
  and you can undo them together; either answer closes the requests the question covers. If the job proposed nothing for a line,
  that request stays open for another run; if its changes to a note also touched other lines, nothing is asked for that note and its
  requests stay open. Status and the Voice notes page say so. This is an exception to "shadow first" that you decided, limited to
  the lines you asked about.
- A request is used once: after a run in which the job answered, it is closed. (A `shadow` run keeps it open until you answer the question about it.) A dry run does not use it, and a run that failed
  keeps it for the next.
- A request whose line changed before the run is dropped, with a card. A request a week old that no run used is dropped, with a card.
- Your words are the same kind of data as your answers to a module's questions (`own_answers` in `[privacy]`), because the job
  sends them to the model. If your privacy settings do not allow that kind to go to Claude, the Commitments job will ask you first.

## From a paired app

A paired Midstory app uses the same two kinds through the API. `GET /api/v1/targets` lists the open questions and cards (by id and
title) and at most 50 lines of the two notes, each with its item id and whether it can be reworded. `POST /api/v1/note` takes
`{"item", "intent", "text"}` with `intent` set to `detail` or `reword`, and follows the same rules as the page. A line outside the
two notes is refused (422), and so is a line that changed since the app listed it (409). The server, not the app, says where a
change came from.

## Where a change came from

Every change made this way records where it came from (`via`): `cli` for the command line, `lookout` for the page, and
`app-iphone` (and so on) for a paired app. It shows in the app's list of changes. A change a job made has none.

The Commitments module now reads `requests` as well. Changing what a module reads means you are asked to allow the module again; that
is expected.

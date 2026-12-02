# Add a note to one line

Sometimes you only want to tell Midstory one thing about one line: "also bring the Q3 numbers", or "say send the budget to Pat by
Friday". Every note is tied to one line, so Midstory never has to guess which line you mean. There are two kinds.

- **Detail.** Added at once, as an indented sub-line under the line:

  ```text
  - Send the agenda to Sam Sample
    - also bring the Q3 numbers
  ```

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
- The job proposes one `replace` of `Commitments/Open.md`. Like any replace, it needs your yes, and the Waiting page shows the
  difference first.
- A request is used once: after a run in which the job answered, it is closed. A run in shadow (a new job) or a dry run does not use
  it, and a run that failed keeps it for the next.
- A request whose line changed before the run is dropped, with a card. A request a week old that no run used is dropped, with a card.
- Your words are the same kind of data as your answers to a module's questions (`own_answers` in `[privacy]`), because the job
  sends them to the model. If your privacy settings do not allow that kind to go to Claude, the Commitments job will ask you first.

The Commitments module now reads `requests` as well. Changing what a module reads means you are asked to allow the module again; that
is expected.

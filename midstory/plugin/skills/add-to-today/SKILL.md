---
name: add-to-today
description: Add one line to today's daily note through Midstory's guarded writer, so it can be undone. Use when the person says "add to today", "note for today" or "put this in my daily note".
disable-model-invocation: true
argument-hint: "the line to add"
allowed-tools: Bash(midstory today add *)
---

# Add to today

1. Take the person's words as the line. Keep them as they said them; do not add, reword or expand.
2. Run `midstory today add -- 'THEIR WORDS'`. Put the words in single quotes, and write each single quote inside them as `'\''`.
   The `--` makes a line that starts with a dash safe.
3. Report what it printed: the run id and the undo command. If it refused, give the plain reason and stop.

## Rules

- Never write the note yourself with any other tool or command. Only `midstory today add` changes notes, because it checks the
  text, records the change and can undo it.
- Never use double quotes, `$(...)`, backticks or `$VARIABLE` in the command, and never build the text from another command's
  output. The words go in single quotes only, so the shell cannot run anything inside them.
- One line per call, at most 2,000 characters.

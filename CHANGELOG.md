# Changelog

Newest first. `tools/release.py changelog` adds a section for each release; a person edits it before the release is made
(see [releasing](docs/releasing.md)).

## Unreleased

Midstory is pre-release and is not published to a package index. What exists today:

- **The kernel.** Configuration, a scheduler, a job runner, and one guarded writer. No job writes notes directly; the writer
  applies only what you approved, records each change before making it, and `midstory undo` puts your notes back. New jobs
  start in shadow, showing what they would have done.
- **Asks.** Decisions wait as cards you answer from the terminal or from your phone. Status stays quiet unless it matters.
- **Privacy.** Each job declares the data it reads, and a privacy check runs before any model call. Only what a job declares,
  of kinds you allowed, goes to Claude through your own Claude Code.
- **Commands.** `init`, `doctor`, `demo`, `undo`, `run`, `status`, `privacy`, `ask`, `tick`, `schedule`, `calendar`,
  `transcripts`, `notify`, `setup`, `lookout`, `today` and `plugin`.
- **The Lookout.** A small local web app for setup and for answering asks from a desktop or a phone.
- **Modules.** Three built-in modules: morning brief, meeting notes and commitments. A module is a folder with a manifest and
  prompts; see [writing a module](docs/writing-a-module.md).
- **Sources.** Calendar feeds and transcript folders.
- **Demo.** Invented demo notes, and a `demo` command that runs the whole loop (proposal, diff, approval, change, undo) in a
  temporary folder without touching your notes.
- **A Claude Code plugin.** Skills to see what is waiting, ask questions of your notes, and add a line to today's note, all
  through the guarded writer.
- **Safety tooling.** A leak scanner that runs on every push, and `tools/release.py` for the version, the changelog and a
  check of the built wheel.

The built-in jobs' prompts are still being written.

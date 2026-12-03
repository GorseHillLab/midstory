# Midstory: rules for Claude Code sessions in this repo

Midstory is a local-first, open-source chief of staff for people who keep their notes in Markdown. Scheduled AI jobs propose
changes, decisions wait as cards the user answers from a phone, and one guarded writer applies what was approved, reversibly.
This file is public: it holds no personal details. If `CLAUDE.local.md` exists (untracked), read it too; it holds the maintainer's
private paths and build tools.

**Read before writing code:** `CONTRACTS.md` (the five interfaces the kernel enforces) and `ROADMAP.md`.

## Never let real data in

- **Invented data only.** Every fixture, example, prompt, doc and test uses invented people, places and accounts: "Pat Example",
  "Example Corp", `example.com`, `Notes/` and so on. Never a real person, employer, client, address, host name, network name,
  account, email address or a path from anyone's machine (no `/Users/...` or `/home/...`).
- **Nothing comes in from the maintainer's own life:** not notes, mail, messages, calendars, Claude memory, other projects or
  their code, not even as "just an example". Write fresh.
- **A leak scanner runs on every push** (`tools/leakscan.py`, through the pre-push hook in `.githooks/`). Never bypass it
  (`--no-verify`) and never weaken a pattern to get a push through; fix the content, or ask.

## Commits

- Use the repo's local git identity as set; never change it, and never use another email.
- End each commit message with a `Co-Authored-By:` line. **Never add a `Claude-Session:` line or any session link** to commits,
  pull requests, code or docs.
- Small commits, one change each, with tests passing.

## Code

- Python 3.10 or newer, run through uv: `uv run pytest`. The product targets macOS and Linux.
- The principles the code enforces are in `CONTRACTS.md`: no job writes notes directly; every write is reversible; new jobs start in
  shadow; decisions are asks; no send, delete or purchase ability; each job declares the data it reads and the privacy check runs
  before any model call; status is quiet unless it matters.
- A job that reads untrusted text (mail, transcripts, web pages) never holds shell, write, send or network tools. Every new input
  path gets a prompt-injection test with invented data.
- Tests never touch the network, the real home folder or a real notes folder: they use temporary folders and invented fixtures.
- **Build and document together.** A change that adds, removes or changes something a user or tester can see also updates, in the
  same merge, the guide that covers it and the "Unreleased" list in `CHANGELOG.md`. A change that finishes a roadmap item or a
  build phase updates `ROADMAP.md`, and a release updates every page that mentions what is available. Every brief says which docs
  the change must touch, and the orchestrator checks the docs before every merge, as part of the tests.

## How the build is run

One orchestrating session plans, reviews diffs, runs tests, merges and pushes. Helper runs (separate `claude -p` runs, each in
its own git worktree) do the volume:
- **Haiku** for mechanical work: skeletons from a spec, renames, fixtures, running tests and summarising failures, scans, formatting.
- **Sonnet** for product code and its tests, docs prose, fixing review findings.
- **Opus** only where a mistake is costly: contract and safety reviews, the leak second reader, a design call two Sonnet runs
  disagree on.

Helpers never ask the maintainer anything, never push and never merge. Anything that needs the maintainer goes at the end of the
report, one line per item, in the form the helper's own instructions give. Briefs name the files and the section of the contracts or roadmap; no helper reads the whole repo.

**Pacing:** check the usage meter before every launch. Pick each helper's model by what the task needs, never by how much of the
window is left. Under 80% of the 5-hour window, launch what the work needs; from 80% to 93%, fewer, smaller runs (one at a time,
Haiku or a short Sonnet fix); at 93% of the window or 97% of the week, nothing new starts and running helpers are stopped.

## Talking to the maintainer

- Plain language, short sentences, no jargon he doesn't need.
- Start every final message with **Needs you** (or "nothing") and name what is waiting.
- If work can't continue without an answer, ask with AskUserQuestion and stop. Never ask questions in text between tool calls.

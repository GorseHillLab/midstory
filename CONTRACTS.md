# Midstory contracts

The five interfaces the kernel enforces. Code, modules and tests follow this page; a change to it is a reviewed change on its own.
Status: draft 1, 2026-12-01, for review before any kernel code is written.

Words used below:
- **home**: the user's private Midstory folder made by `midstory init` (config, state, asks, logs). A git repo the user owns.
- **notes root**: the folder of Markdown notes Midstory may change (an Obsidian vault, any Markdown folder, or the managed folder).
- **run**: one execution of one job, with an id like `2026-12-02T0715-meeting-notes.daily-3f9a`.

## 1. Proposal (what a job produces)

A job never writes notes. Its only output is one proposal, checked against `schemas/proposal.schema.json` and then against the
module's manifest. Anything that fails either check is rejected whole and the run is marked failed.

```json
{
  "schema": "midstory.proposal/1",
  "run_id": "2026-12-02T0715-meeting-notes.daily-3f9a",
  "module": "meeting-notes",
  "summary": "File 2 meeting notes from yesterday",
  "ops": [
    {"op": "create",  "path": "Meetings/2026-12-01 Budget review.md", "content": "...", "why": "transcript budget-review.vtt"},
    {"op": "append",  "path": "Daily/2026-12-02.md", "under": "## Meetings", "content": "- [[2026-12-01 Budget review]]"},
    {"op": "replace", "path": "People/Pat Example.md", "base_sha256": "9c1e...", "content": "..."}
  ],
  "asks": [],
  "sources": [{"kind": "transcript", "ref": "budget-review.vtt"}]
}
```

- **Ops in v0.1:** `create` (fails if the file exists), `append` (to an existing file, at the end or at the end of the section under
  heading `under`; fails if the file or heading is missing), `replace` (whole file; fails unless the file's current SHA-256 equals
  `base_sha256`). No delete, move or rename op exists.
- **Paths:** relative to the notes root, `/`-separated, NFC-normalised, `.md` only, no `..`, no leading `/`, no hidden segments; the
  resolved real path (symlinks followed) must stay inside the notes root.
- **Limits:** at most 50 ops and 1 MB of content per proposal; at most 200 KB per op. Over a limit means rejected, never truncated.
- `run_id` and `module` must match the run that produced it; the runner fills them, the agent's values are ignored.
- `asks`: decisions the job wants to raise, in the ask format (section 5) minus `id` and `created`, which the kernel fills.

## 2. Storage interface (how notes are read and changed)

Every read and write of notes goes through one interface. v0.1 has one backend, plain files; a SQLite backend may follow.

| Call | Does |
|---|---|
| `read(path) -> Note \| None` | Text, SHA-256 and modified time of one note |
| `list(folder, glob) -> [path]` | Notes under a folder, sorted |
| `check(proposal, policy) -> Plan` | Validates every op against the module's write policy and the notes as they are now; returns a per-op unified diff and a list of refusals. Changes nothing. |
| `apply(plan, run_id) -> Change` | Applies a checked plan, all ops or none |
| `undo(run_id, force=False) -> Change` | Restores every file the run touched to its exact prior bytes (a created file is removed) |
| `history(n) -> [Change]` | The change log, newest first |

What `apply` guarantees:
- **One writer at a time:** an exclusive lock in the home; a second writer waits up to 60 s, then fails.
- **Re-check under the lock:** the plan is checked again against the files as they are at that moment; if anything moved since
  `check` (a hash differs), nothing is applied and the plan goes back for a new check.
- **All or none:** each file is written to a temp file in the same folder, then renamed into place; on any error every renamed file
  is put back from its prior copy before the lock is released.
- **Prior copies and a log:** before writing, the exact prior bytes of every touched file are saved in the home under
  `changes/<run_id>/`, with a manifest of path, op, hash before and hash after. That record, not git, is what `undo` uses, so undo
  works on a notes folder that is not a git repo. The home's git commits the manifest as the audit trail.
- **Undo is safe:** `undo` refuses a file whose current hash differs from the hash after the run (someone edited it since) unless
  `force`; it reports each refusal by path.
- **Stops:** nothing is applied when the global kill switch is on (`[writer] enabled = false`, or a file `STOP` in the home), when the
  module's kill switch is on, or inside the configured quiet hours.

## 3. Job contract (how the runner runs an agent)

Declared per job in the module manifest (section 4); the runner refuses to start a job whose declaration is incomplete.

| Field | Meaning |
|---|---|
| `id` | `module.job`, e.g. `meeting-notes.daily` |
| `schedule` | `"07:15"`, `"hourly"`, `"weekly mon 08:00"`; turned into launchd or systemd timers |
| `prompt` | Prompt file in the module; the user may override it in the home |
| `inputs` | Data the runner stages before the agent starts: `calendar`, `transcripts`, `notes:<folder>`, `asks` |
| `data_kinds` | Kinds of data the inputs contain: `calendar`, `transcripts`, `notes`, `mail_headers`, `mail_bodies`, `contacts` |
| `model` | `small`, `medium` or `large` (Haiku, Sonnet, Opus by default; mapped in config) |
| `max_minutes`, `max_usd` | Hard limits per run; over a limit, the run is stopped and marked failed |
| `untrusted` | `true` when any input can contain text from other people (mail, transcripts, web); default `true` |

How a run happens:
1. **Privacy check first.** Each of the job's `data_kinds` must allow the job's model in the user's `[privacy]` config (for example
   `mail_bodies = ["local"]`). A mismatch refuses the run and raises one ask; nothing is sent anywhere.
2. **Staging.** The runner (plain code, no AI) copies the declared inputs into a fresh run folder in the home. Nothing else is
   readable there.
3. **The agent.** The runner calls the user's Claude Code with the run folder as its only working directory: `claude -p` with
   `--tools "Read,Glob,Grep"`, `--permission-mode dontAsk`, no MCP servers (`--strict-mcp-config`), `--max-budget-usd`,
   `--json-schema` set to the proposal schema, and the time limit. No shell, no edit or write tools, no web tools, no network
   writes. In API-key mode it also passes `--bare`.
4. **Output.** The agent's structured result is the proposal. The runner fills `run_id` and `module`, validates it (section 1) and
   checks it against the module's write policy (section 2, `check`).
5. **Then by the job's state:** `shadow` keeps the proposal and its diff for the Hub's "would have done" view and applies nothing;
   `ask` raises one ask to apply it; `live` applies it if every op is `create` or `append`, and raises an ask for any `replace`.
   A new job starts in `shadow`. Moving to `ask` or `live` is itself an ask.
6. **Record.** Status, cost, duration, the proposal, the diff and the log go to the home's run record; failures go to status.

## 4. Module manifest (`module.toml`)

```toml
[module]
id = "meeting-notes"            # lowercase, a-z 0-9 and -, unique
name = "Meeting notes"
version = "0.1.0"
summary = "Turns meeting transcripts into notes with decisions and follow-ups."

[writes]                        # notes-root folders this module may change, and how
"Meetings" = "create"           # create | append | replace (replace includes append and create)
"Daily" = "append"

[[jobs]]
id = "daily"
schedule = "07:15"
prompt = "prompts/daily.md"
inputs = ["transcripts", "notes:People", "notes:Meetings"]
data_kinds = ["transcripts", "notes"]
model = "medium"
max_minutes = 15
max_usd = 0.75

[settings.people_folder]        # settings the user can change, typed, with defaults
type = "string"
default = "People"
help = "Folder where notes on people live"
```

- The kernel enforces `[writes]`: a proposal op outside the declared folders or above the declared mode is refused.
- A folder may be declared by more than one module; the stricter mode wins only within each module.
- Installing a module, or an update that widens `[writes]`, `inputs` or `data_kinds`, raises an ask listing the change in plain
  words before anything runs.
- Optional: `hub.toml` for the module's Hub page (cards and lists drawn from its state; no custom code runs in the Hub in v0.1).

## 5. Ask (one decision)

One file per ask in the home, `asks/open/<id>.json`; answered asks move to `asks/done/`.

```json
{
  "schema": "midstory.ask/1",
  "id": "k3f9qa",
  "created": "2026-12-02T07:16:40-05:00",
  "module": "meeting-notes",
  "title": "File yesterday's 2 meeting notes?",
  "body": "Budget review with Pat Example, and the weekly planning call. Each note lists decisions and follow-ups.",
  "options": [
    {"id": "yes", "label": "File them", "recommended": true},
    {"id": "no", "label": "Not these"}
  ],
  "blocks": false,
  "action": {"on": "yes", "do": "apply_proposal", "run_id": "2026-12-02T0715-meeting-notes.daily-3f9a"},
  "expires": "2026-12-09T07:16:40-05:00",
  "answer": null
}
```

Rules the kernel checks when an ask is added:
- **One decision per ask;** written to the person in plain sentences; `title` under 80 characters, `body` under 600.
- **No file paths, ids or code in `title` or `body`.**
- **2-4 options,** exactly one `recommended`, plus a free-text answer the Hub always offers.
- `blocks: true` only when a job cannot continue without the answer; blockers sort first in the Hub.
- **Actions come from a fixed kernel list, never from a module:** `apply_proposal`, `discard_proposal`, `set_job_state`,
  `set_setting`, `approve_module_change`. A module cannot make an answer run anything else.
- **Answering** writes `answer` (`option`, optional `text`, `at`, `via`), runs the action through the writer, and moves the file.
  An action that fails leaves the ask open with the reason shown.
- **Expired asks** close as unanswered and their proposal is discarded; nothing is applied by default.

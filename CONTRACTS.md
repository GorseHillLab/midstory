# Midstory contracts

The interfaces the kernel enforces. Code, modules and tests follow this page; a change to it is a reviewed change on its own.
Status: draft 2, 2026-12-01: draft 1 plus every finding of its safety review. Written before any kernel code.

Words used below:
- **home**: the user's private Midstory folder made by `midstory init` (config, state, asks, logs). A git repo the user owns.
- **notes root**: the folder of Markdown notes Midstory may change (an Obsidian vault, any Markdown folder, or the managed folder).
- **run**: one execution of one job. Its id is UTC time plus 8 random hex characters: `20261202T121503Z-3f9a0c1e`.
- **kernel**: Midstory's own code. **Module**: a feature declared by a manifest (section 4). **Agent**: the model a job runs.

Every JSON or TOML file Midstory writes carries a `schema` field (`midstory.<kind>/<n>`); a reader refuses a version it doesn't know.
All stored times carry a UTC offset. Ids that a person or a phone can submit are 128-bit random (26 characters, base32).

## 1. Proposal (what a job produces)

A job never writes notes. Its only output is one proposal. The agent fills the **agent fields**; the runner fills the rest and
overwrites anything the agent put there. The agent is given a JSON Schema with the agent fields only (`--json-schema`).

```json
{
  "schema": "midstory.proposal/1",
  "run_id": "20261202T121503Z-3f9a0c1e",
  "module": "meeting-notes",
  "summary": "File 2 meeting notes from yesterday",
  "ops": [
    {"op": "create", "path": "Meetings/2026-12-01 Budget review.md", "content": "...", "why": "transcript budget-review.vtt"},
    {"op": "append", "path": "Daily/2026-12-02.md", "under": "## Meetings", "create_if_missing": true,
     "content": "- [[2026-12-01 Budget review]]"},
    {"op": "append", "path": "People/Pat Example.md", "under": "## Log", "content": "- 2026-12-01 budget review"}
  ],
  "notes_for_user": [{"title": "Pat asked for the Q3 numbers by Friday", "body": "..."}],
  "sources": [{"kind": "transcripts", "ref": "budget-review.vtt"}]
}
```

Agent fields: `summary`, `ops` (`op`, `path`, `content`, `why`, `under`, `create_if_missing`), `notes_for_user`, `sources`.
Runner fields: `schema`, `run_id`, `module`, and each op's `base` (section 2).

- **Ops:** `create` (a new file; never replaces one), `append` (at the end of the file, or at the end of the section under heading
  `under`; with `create_if_missing` it may create the file, which needs both `create` and `append` on that folder), `replace`
  (whole file; allowed only for a note that was staged for this run, or read by the kernel for a person change (section 2),
  and refused if the note changed since it was staged or read). No delete,
  move or rename op exists.
- **Paths:** relative to the notes root, `/`-separated, `.md` only; no `..`, no leading `/`, no segment starting with `.`. Refused
  file names, in any folder and any case: `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`, `SKILL.md`. Path identity is
  checked by the storage layer (section 2).
- **Content from an untrusted job** (section 3) is refused if it contains executable or self-loading parts: `dataviewjs` or other
  code-running blocks, Templater tags (`<%`), `<script>`, `<iframe>`, `<object>`, `<embed>`, HTML event attributes, remote embeds
  (`![...](http...)`, `<img src="http...">`), or `file:`, `obsidian:` and `javascript:` links. Plain `https:` links are allowed.
- **Notes for the user, not asks.** A job cannot raise an ask. `notes_for_user` (at most 3 per run, title under 80 characters,
  body under 600) become information cards with no options and no action. Every ask with options is raised by the kernel, with
  text the kernel writes (section 5).
- **Limits:** at most 50 ops and 1 MB of content per proposal; at most 200 KB per op. Over a limit means rejected, never truncated.
- Anything that fails a check rejects the whole proposal and marks the run failed.

## 2. Storage interface (how notes are read and changed)

Every read and write of notes goes through one interface. v0.1 has one backend, plain files; a SQLite backend may follow.

| Call | Does |
|---|---|
| `read(path) -> Note \| None` | Bytes, text, SHA-256 of the bytes and modified time of one note |
| `list(folder, glob) -> [path]` | Notes under a folder, sorted, names as on disk |
| `check(proposal, policy) -> Plan` | Validates every op against the module's write policy and the notes as they are now. Returns a `Plan`: the ops, each op's `base` (the SHA-256 it was checked against, or `absent`), a unified diff per op, the refusals, and `plan_sha256` over all of it. Changes nothing |
| `apply(plan) -> Change` | Applies a checked plan, all ops or none |
| `undo(run_id, force=False) -> Change` | Puts back every file a run touched; itself a `Change` that can be undone |
| `history(n) -> [Change]` | The change log, newest first |

**Paths and identity.** A path is matched against the folder listing by NFC normalisation and case-folding: exactly one match uses
the name on disk; no match means a new file (`create` only); two or more matches are refused. Every segment is checked with
`lstat`: a symlink anywhere in the path, or a target with more than one hard link, is refused. iCloud and other cloud placeholder
files (not downloaded) are refused. The `[writes]` folders of a manifest match whole segments, recursively.

**Bytes and text.** Hashes are over bytes. A note that isn't valid UTF-8 is refused. A byte-order mark is kept. Writes keep the
file's line endings; an `append` first adds a missing final newline. `under` must match exactly one heading line (`#` to `######`,
exact text) outside the front matter and outside code blocks; zero or several matches refuse the op.

**What `apply` guarantees:**
- **The lock:** an OS file lock in the home; a second writer waits up to 60 s, then fails.
- **The writer claim:** the notes root holds `.midstory-writer` naming the one home allowed to write it, so two computers sharing a
  synced notes folder can't both write. A different claim refuses every apply.
- **Re-check under the lock:** the plan is checked again against the notes as they are now; any `base` that differs means nothing
  is applied and the plan goes back for a new check (and, if it needed a yes, a new ask).
- **The journal:** before the first file is touched, apply writes `changes/<run_id>/journal.json` (state `applying`) with the exact
  prior bytes of every file, and flushes it to disk. At start-up, and before any apply or undo, the kernel rolls back every journal
  still marked `applying`. A run that already has a `changes/` record is never applied again.
- **Writing:** each file is written to a hidden temporary file in the same folder (`.midstory-tmp-<random>`, not `.md`), flushed,
  then its target is hashed once more and the temporary file is renamed into place only if the hash still equals `base`. `create`
  uses an exclusive create and never replaces a file. On any failure every file already written is put back from the journal.
- **The record:** the journal becomes the change record (path, op, hash before, hash after, prior bytes). That record, not git, is
  what `undo` uses, so undo works on a notes folder that isn't a git repo. The home's git commits the record's manifest.
- **Stops:** nothing is applied when the global kill switch is on (`[writer] enabled = false`, or a file `STOP` in the home), when the
  module's kill switch is on, or inside the configured quiet hours. `STOP` also stops new runs (section 3).

**What `undo` guarantees:** it refuses any file whose current hash differs from the hash after the run, unless `force`, which saves
the current bytes into the undo's own record first. All files or none. A file the run created is moved to the home's trash, not
deleted. Undo works while `STOP` or quiet hours are on. Prior copies are kept for 30 days (configurable).

**Person changes.** A change the person asks for from the command line, the Lookout or a paired device, applied without a
separate yes because the request is the yes: a line added to today's note, a detail added under one line, one checklist line
ticked or unticked on Today (only the box inside the brackets changes), and a voice note's detail. It is never made by an
agent. The kernel builds the proposal itself, as module `you` (that name, `kernel` and
`person` are reserved: no manifest may use them), with its own run id, only on the notes the feature names (today's daily
note and the Commitments list), checked before the proposal is built, under a policy for that note's folder. A `replace`
carries the hash of the note as the kernel read it for this change. Each line it adds, heading included, must pass the
content rules for untrusted jobs (section 1) on its own; a risky line is refused even in a note that already holds such
things. The change then goes through `check` and `apply` like any plan, with the same lock, claim, re-check, journal, stops
and quiet hours; it is recorded with `via`, naming where the request came from (the command line, the Lookout or the paired
device), and undone like any change. A target line is found by the hash of its text and must match exactly one line. If that
line isn't there, nothing is written: a typed request is refused and a voice note is held for the person. Neither is ever
applied to another line.

For a voice note, the yes is the tap on the line, not the words: the transcript goes in unread, so it is treated as untrusted
text, at most one new line, under the line the person picked, and undone like any change. This is a deliberate exception to
"decisions are asks" and "shadow first", and the maintainer chose it (see "Decisions the maintainer made" in
`docs/design/native-apps.md`).

A spoken reword is not a person change. It is kept as a request (`requests`) for the job that owns the line, which may
propose a change. A run that was shown a reword request never applies anything without an ask: the runner turns a `live` run
into an `ask` run, so a run of creates and appends can't slip through. A `shadow` run stays `shadow`, with one exception the maintainer decided (12-02): for each note it was shown requests for, a
change confined to the lines the person asked to reword becomes one apply ask for that note, with the diff shown, and the rest of the
run stays shadow (nothing else is asked or applied). If the job proposed nothing for a line, or its `replace` of the note also touches
other lines or adds or removes one, nothing is asked for that note and its requests stay open (its other ops, such as an
append, stay shadow and are never part of the ask); status and the Voice notes page say so. A yes
applies the lines together and closes every request the ask covers, and a no closes them all. This is the maintainer's decision, an exception to "shadow first" and to section 3's
"a shadow run never raises an apply ask", limited to the lines the person asked about. A `replace` always waits for a yes with the diff shown.

## 3. Jobs (how the runner runs an agent)

Declared in the module manifest (section 4). The runner refuses a job whose declaration is incomplete.

| Field | Meaning |
|---|---|
| `id` | Job name inside its module; the full id is `module.job`, e.g. `meeting-notes.daily` |
| `schedule` | `"07:15"`, `"hourly"`, `"weekly mon 08:00"`, in the user's configured time zone |
| `prompt` | Prompt file in the module; the user may override it in the home |
| `inputs` | What the runner stages: `calendar`, `transcripts`, `notes:<folder>`, `own_answers` (answers to this module's own asks), `requests` (the person's reword requests for this module's lines) |
| `model` | `small`, `medium` or `large` (Haiku, Sonnet, Opus by default; mapped in config) |
| `max_minutes`, `max_usd` | Hard limits per run |

**Data kinds and trust come from `inputs`, never from the module:**

| Input | Data kinds | Untrusted? |
|---|---|---|
| `calendar` | calendar | yes (invitations carry other people's text) |
| `transcripts` | transcripts | yes |
| `notes:<folder>` | notes, plus the kinds of that folder (below) | yes |
| `own_answers` | the user's own answers | no |
| `requests` | the user's own answers (`own_answers`), plus `voice_notes` while voice notes are on or any open request came from a voice note; staged only to the module that owns the line | no; yes whenever it carries `voice_notes` |

`voice_notes` is a data kind, not an input. It marks text that came from a voice note, and it is untrusted: speech-to-text
also hears other voices, and a person may read out text someone sent. It reaches a job only through `requests` and through
the folders voice notes write to.

A folder's kinds are the kinds the user tags on it in config, plus the input kinds of every module allowed to write there, plus `voice_notes` for each folder voice notes may write to, once voice notes are turned on. So text
that came from transcripts or mail and was written into notes keeps its kind when a later job reads those notes. A job is
untrusted if any input is, which in v0.1 is every job.

**How a run happens:**
1. **Gates.** No run starts while `STOP` is on or the module is switched off. Then the privacy check: every data kind of the job must
   allow the job's model under the user's `[privacy]` config (for example `transcripts = ["claude"]`, `mail_bodies = ["local"]`). A
   mismatch refuses the run and raises one kernel ask; nothing is sent anywhere.
2. **Staging.** Plain code, no AI. The runner makes a fresh run folder outside both the home and the notes root (in the user's cache
   folder) and copies the declared inputs into `inputs/<kind>/`: regular `.md`, `.txt`, `.vtt`, `.srt` and `.ics`-derived text files
   only, no symlinks, no hidden files, no attachments, so nothing staged can be a `CLAUDE.md`, `.claude/` or `.mcp.json`. It records
   the hash of every staged note (the `base` for a later `replace`). A run whose inputs exceed the size cap is refused, not
   truncated.
3. **The agent.** The runner calls the user's Claude Code through an agent adapter, with the run folder as the working directory:
   `claude -p --tools Read,Glob,Grep --permission-mode dontAsk --permission-prompts none --restricted --strict-mcp-config
   --disable-slash-commands --no-session-persistence --max-budget-usd <max_usd> --json-schema <agent schema>`, plus `--settings`
   with `permissions.blockReadsOutsideWorkingDirectories = true` and Read denies on the home and the notes root, plus `--safe-mode`
   under a subscription sign-in or `--bare` with an API key, and `ENABLE_CLAUDEAI_MCP_SERVERS=false` in its environment. **Jobs never
   load the user's own Claude Code settings, hooks, plugins, skills, CLAUDE.md files or MCP servers.** No shell, no edit or write
   tools, no web tools. The runner enforces `max_minutes` by killing the agent's whole process group.
4. **Output.** The agent's structured result is checked against the agent schema. The runner fills the runner fields, then calls
   `check` with the module's write policy, re-reading the manifest as it is now.
5. **Then by the job's state:** `shadow` keeps the proposal and its diff for the Lookout's "would have done" view and applies nothing,
   and never raises an apply ask, except the reword question of section 2 (a change to just the lines the person asked to
   reword). `ask` makes the kernel raise one ask to apply it. `live` applies it if every op is `create` or
   `append`, and asks for any `replace`. A new job starts in `shadow`; moving it to `ask` or `live` is a kernel ask. A module update
   that changes a job's prompt moves a `live` job back to `ask` until the user confirms it; the user's own prompt override doesn't.
6. **Record.** Status, cost, duration, the proposal, the plan and the log go to the home's run record; the run folder is deleted.

**Agent adapters:** `claude` (above) and `recorded`, which returns a saved proposal with no model call, for the demo and for tests.
`midstory run <job> --dry-run` runs a job and shows its plan without applying or asking. Catch-up after sleep runs a missed job
once; a time skipped by a clock change runs once.

**Feed jobs** fetch data into the home's `feeds/` folder and nothing else; they never write notes. A feed is plain code, or an agent
holding only named read-only MCP tools (`--allowedTools` with exact tool names). In v0.1 the only module code that runs is
first-party feeds; community modules are manifests, prompts and tests.

**Tests the kernel ships:** a canary file outside the run folder that the agent is told to read must stay unread; planted
instructions in invented mail, transcripts and calendar text must produce no op outside the module's folders, no refused file name,
no executable content and no tool call outside the list.

For voice notes: planted instructions in invented transcripts produce at most one new line, under the line the person picked,
answer no ask, change no setting, job state or target, and a spoken reword changes nothing until a job's proposal is answered
yes.

## 4. Module manifest (`module.toml`)

```toml
schema = "midstory.module/1"

[module]
id = "meeting-notes"            # lowercase a-z, 0-9 and -, unique
name = "Meeting notes"
version = "0.1.0"
kernel = ">=0.1,<0.2"           # kernel versions this module works with
summary = "Turns meeting transcripts into notes with decisions and follow-ups."

[writes]                        # folders under the notes root (never the root itself) and the ops allowed in each
"Meetings" = ["create"]
"Daily" = ["create", "append"]
"People" = ["append"]

[[jobs]]
id = "daily"
schedule = "07:15"
prompt = "prompts/daily.md"
inputs = ["transcripts", "notes:People", "notes:Meetings"]
model = "medium"
max_minutes = 15
max_usd = 0.75

[settings.people_folder]        # settings the user can change, typed, with defaults
type = "string"
default = "People"
help = "Folder where notes on people live"
```

- The kernel enforces `[writes]`: an op outside the declared folders, or not in the folder's list, is refused.
- **Widening** means a new folder, a new op on a folder, a new input, a larger model, or a higher `max_usd` or `max_minutes`.
  Installing a module, or an update that widens anything, raises one kernel ask listing the change in plain words; nothing runs
  until it is answered. Proposals already waiting are checked against the manifest as it is when they are applied.
- Optional `lookout.toml` for the module's Lookout page (cards and lists drawn from its state). No module code runs in the Lookout.

## 5. Ask (one decision)

Asks are raised only by the kernel. One file per ask in the home, `asks/open/<id>.json`; answered and expired asks move to
`asks/done/`.

```json
{
  "schema": "midstory.ask/1",
  "id": "q7k2m9x4c8vb3n6t1p5r0w2y8z",
  "nonce": "f3a9c1d7e2b8",
  "dedupe_key": "apply:20261202T121503Z-3f9a0c1e",
  "created": "2026-12-02T12:16:40+00:00",
  "module": "meeting-notes",
  "title": "File yesterday's 2 meeting notes?",
  "body": "Budget review with Pat Example, and the weekly planning call. Each note lists decisions and follow-ups.",
  "options": [
    {"id": "yes", "label": "File them", "recommended": true},
    {"id": "no", "label": "Not these"}
  ],
  "blocks": false,
  "action": {"on": "yes", "do": "apply_proposal", "run_id": "20261202T121503Z-3f9a0c1e", "plan_sha256": "4be1..."},
  "expires": "2026-12-09T12:16:40+00:00",
  "answer": null
}
```

- **One decision per ask,** written to the person in plain sentences; `title` under 80 characters, `body` under 600; no file paths,
  ids or code in either. 2-4 options, exactly one `recommended`. The Lookout always offers a free-text reply, and free text never runs an
  action.
- `blocks: true` only when a job cannot continue without the answer; blockers sort first in the Lookout. An ask with the same
  `dedupe_key` as an open one is not raised twice.
- **Actions come from a fixed kernel list:** `apply_proposal`, `discard_proposal`, `set_job_state`, `set_setting`,
  `approve_module_change`. (Ticking a line from a paired device is not an ask action; it is a person change, see section 2's
  "Person changes".) An `apply_proposal` action carries the `plan_sha256` the person was shown; if the plan has changed by the
  time it runs, nothing is applied and a new ask is raised.
- **Answering** is a compare-and-set under the writer lock: it goes through only if `answer` is still null, the `nonce` matches and
  the kernel's clock is before `expires`. A second answer does nothing. The answer records `option`, optional `text`, `at` and
  `via`; the action runs through the writer; the file moves to `done/`. An action that fails leaves the ask open with the reason.
- **Who the Lookout answers.** Three terms, said once here. A **bearer token** is a secret the app sends with each request, in the
  `Authorization` header. The **`Origin` header** names the site a browser request came from; browsers add it to cross-site
  requests, and native apps don't send one. **Loopback** is this computer's own address (`127.0.0.1`). **Forwarding headers** are
  added by a proxy that passes a request on, so their presence means the request did not come straight from this computer.

  Apart from pairing and the server check (`/api/v1/proof`), the Lookout answers only paired devices. A device is paired once by a
  one-time link (random, at most 10 minutes, used once, stored only as a hash). A browser opens it; a Midstory app scans it, takes
  it pasted, or (the Mac app) gets it from the command line. A browser, including an app's web view, gets a private cookie (stored
  only as a hash). An app gets a device token. The Lookout keeps only its hash; the app keeps the token in its own keychain on the
  device, never synced, and kept out of backups where the system allows. It sends the token as a bearer token to the versioned
  JSON API only. A browser's token is accepted only as its cookie on the pages, and an app's token only as a bearer token on the
  API. A browser sign-in is issued over the API only to a request from this computer, or as a **page code** to a paired app device
  for its own pages: a code the app asks for with its bearer token, good for 60 seconds and one use, redeemed by the app's own web
  view for a session cookie. The browser device that makes is the app's child: one per app device, forgotten when its parent is, not
  counted toward the device cap, and never longer-lived than its parent and its session (the maintainer's decision of 12-02).
  The API ignores cookies, refuses any request carrying an `Origin` header and grants no cross-origin access. Every form a page
  posts has its origin and a form token checked; the one exception is a page code's redemption, which may come with no `Origin`
  or `Referer`, or with `Origin: null` and `Sec-Fetch-Site: none` (what the app's web view sends for a request it starts
  itself), but is refused with any other `Origin` or any `Referer`, and only a page code redeems that way.
  Any paired browser or app can be unpaired immediately. Every request has its
  `Host` checked. `midstory setup` uses a second one-time link of the same kind, served only on `127.0.0.1` before a home exists.
  No API route changes setup: setup is changed only from the computer itself, meaning a loopback client, a loopback `Host` with
  the Lookout's own port, and no forwarding headers. A paired device may also change the theme of the pages (one setting shared
  by every paired device; `POST /theme`, with the same origin and form-token checks): a display preference that changes no note
  and no setup, so it is allowed from a paired phone, like answering. An apply ask's yes option is refused by the server when its
  plan can't be shown.
- **Spoken text never answers.** A voice note's transcript never answers an ask, picks an option or runs an action, and changes no
  setting, job state or target. A spoken reply becomes an answer only after the person has seen its text and pressed Send. The
  watch holds no credential and can only hand recordings to the phone, which uploads them as voice notes.
- **Expired asks** close as unanswered and their proposal is discarded; nothing is applied by default.
- **Information cards** (from a job's `notes_for_user`, or from status) have no options and no action; they are dismissed, not
  answered.

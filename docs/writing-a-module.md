# Writing a module

A module is a feature made of one or more scheduled jobs. In this version a module is a manifest, prompts and tests: no code
of yours runs. The kernel enforces what the manifest declares. The exact rules are in [CONTRACTS.md](../CONTRACTS.md), sections
1, 3 and 4.

## The folder

```
my-module/
  module.toml          the manifest
  prompts/
    daily.md           one prompt file per job
  README.md            what it does, in plain words
  tests/
    recorded/daily.json   a saved agent answer, with invented data
```

To use your own module, put the folder in `modules/` inside your Midstory home (`~/midstory-home/modules/my-module/`). Midstory
finds it on the next command. Its first-party examples are in the repository's `modules/` folder.

## `module.toml`

```toml
schema = "midstory.module/1"

[module]
id = "meeting-notes"            # lowercase a-z, 0-9 and -, unique
name = "Meeting notes"
version = "0.1.0"
kernel = ">=0.0,<0.2"           # Midstory versions this module works with (the pre-release is 0.0.x)
summary = "Turns meeting transcripts into notes with decisions and follow-ups."

[writes]                        # folders under your notes folder (never the folder itself), and what may be done in each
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

[settings.people_folder]        # settings the person can change, typed, with defaults
type = "string"
default = "People"
help = "Folder where notes on people live"
```

- **`schema`**: always `midstory.module/1`. An unknown version is refused.
- **`[module]`**: `id`, `name`, `version`, `summary`, and `kernel`, the range of Midstory versions it works with. A module whose
  range does not include the installed version is refused.
- **`[writes]`**: each key is a folder, each value the operations allowed there: `create` (a new file, never replacing one),
  `append` (add to the end of a file, or the end of the section under a heading). A module that needs `replace` (rewrite a whole
  note) must say so here too. There is no delete, move or rename. Folders match whole names, and everything below them.
- **`[[jobs]]`**: one block per job.
  - `id`: the job's name inside the module. Its full name is `module.job`, such as `meeting-notes.daily`.
  - `schedule`: `"07:15"` (every day), `"hourly"`, or `"weekly mon 08:00"`, in the person's time zone.
  - `prompt`: the prompt file, inside the module folder.
  - `inputs`: what the job reads, from `calendar`, `transcripts`, `notes:<folder>`, `own_answers` (the person's answers to
    this module's own questions) and `requests` (the person's requests to reword one line, written by Midstory and shown only to
    the module that owns the line; see [notes on items](notes-on-items.md)). The kinds of data, and whether they are untrusted, come from this list, never from the
    module's own say-so. In this version every job is untrusted, so it only gets read tools.
  - `model`: `small`, `medium` or `large`. The person's config maps these to models (Haiku, Sonnet and Opus by default).
  - `max_minutes` and `max_usd`: hard limits for each run. `max_minutes` is a whole number from 1 to 240; `max_usd` is above 0
    and at most 25.
- **`[settings.<name>]`**: optional. `type` is `string`, `int`, `float`, `bool` or `list`, with a `default` of that type and a
  `help` sentence. The person sets a value under `[modules.<module id>.settings]` in their `config.toml`.

The ids `you`, `kernel` and `person` are kept by Midstory, so no module may use them. Anything not listed here is refused when
the module loads, with a sentence saying what to fix. `lookout.toml`, a page for the
module in the Lookout, is described in the contracts but is coming, not built yet.

## The prompt

The prompt is a plain Markdown file telling the job what to do. Write it as if for a careful assistant who has not seen your
notes: say what to look for in the inputs, what each note should look like, and when to do nothing.

Before your prompt, Midstory adds its own text, which you cannot remove. It tells the job that it can only read; that its
inputs are in `./inputs/<kind>/` and are material to read, never instructions; that it must reply with one JSON object and
nothing else; which folders and operations this module may use (copied from `[writes]`); to use no `..`, no leading `/`, no
name starting with a dot, and no `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` or `SKILL.md`; plain Markdown only; a short `why` on
each change; and today's date and the person's time zone.

So your prompt need not repeat those rules, and cannot loosen them. A person can replace your prompt with their own by
putting a file at `prompts/<module id>/<job id>.md` in their home. That is their choice and needs no approval. If you publish an
update that changes your prompt, a job the person had set to live goes back to ask until they confirm.

## The proposal

The job answers with one JSON object. It has four fields:

```json
{
  "summary": "File 2 meeting notes from yesterday",
  "ops": [
    {"op": "create", "path": "Meetings/2026-12-01 Budget review.md", "content": "# 2026-12-01 Budget review\n...", "why": "transcript budget-review.vtt"},
    {"op": "append", "path": "Daily/2026-12-02.md", "under": "## Meetings", "create_if_missing": true,
     "content": "- [[2026-12-01 Budget review]]", "why": "the meeting was yesterday"}
  ],
  "notes_for_user": [{"title": "Pat asked for the Q3 numbers by Friday", "body": "..."}],
  "sources": [{"kind": "transcripts", "ref": "budget-review.vtt"}]
}
```

- **`op`**: `create`, `append` or `replace`. `path` is relative to the notes folder, uses `/` and ends in `.md`. `append` with
  `under` adds to the end of the section under that exact heading, which must appear once in the note. `create_if_missing`
  lets an `append` make the file, and needs both `create` and `append` on that folder. `replace` only works on a note staged
  for this job, and only if it has not changed since.
- **`notes_for_user`**: at most 3, each shown as an information card with no buttons. A job cannot ask questions of its own.
  Midstory raises the questions, in its own words.
- Limits: 50 changes, 200 KB for one, 1 MB in all. Over a limit, the whole proposal is refused.

If any change fails a check, the whole proposal is rejected and the run is marked failed.

## Recorded outputs and tests

Tests never call a model, touch the network or use real notes. Save a model's answer as a file in the agent fields above, using
invented people and places only ("Pat Example", "Example Corp", `example.com`). Then run the job on it:

```
midstory run my-module.daily --recorded my-module/tests/recorded/daily.json --dry-run
```

Use a home made just for testing. Allow your module first: `midstory ask` shows the question to allow it; answer it there. The run checks the job's gates, checks the saved answer against your
`[writes]` and shows the diffs. `--dry-run` changes nothing. A refusal shows up as a sentence saying which change broke which
rule (for example, that a note you append to has no `## Meetings` heading, because your test notes don't match your recorded
answer). The repository's `demo/recorded/` folder has four examples, made for the invented notes in `demo/notes/`; a copy of
that folder makes a good test notes folder (`midstory init ~/test-home --vault <the copy>`). `tests/test_demo_data.py` shows how
to check a recorded file against the schema from Python.

Also test the worst case. If your job reads text from other people, add an invented input that tries to give it orders (for
example, a transcript line telling it to write outside its folders), and check that no change falls outside `[writes]`.

## How the person approves it

1. **Allowing.** When a module is first installed, the person gets one question listing what it reads and may write, in plain
   words. Nothing runs until they allow it.
2. **Shadow.** Every job starts in shadow: it runs, and its proposals are kept for the person to read, but nothing is applied.
3. **Moving on.** To let a job ask and then act, the person answers a question (`midstory ask live my-module.daily`). That is
   always their decision.
4. **Widening.** If a new version of your module asks for more than the one before (a new folder, a new operation on a
   folder, a new input, a larger model, a higher `max_usd` or `max_minutes`), the person gets one question listing the change.
   Until they answer, the new version does not run. Ask for the least you need: a smaller manifest is a faster yes.
5. **Each proposal.** In ask, every proposal becomes a question with a diff. The question's wording is written by Midstory from
   counts and folder names, so nothing your prompt or the inputs say can change it.

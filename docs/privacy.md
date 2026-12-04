# Privacy: what may leave your computer

Midstory runs on your computer, and has no server of its own. The one thing that leaves it is what a job sends to Claude to
read, through the Claude Code you already use. Your Claude Code sign-in and Anthropic's terms apply to that, as they do for
anything else you do with Claude Code.

## What is sent, and when

- **Only what a job declares.** Each job lists what it reads: the calendar, meeting transcripts, notes in certain folders, your
  own earlier answers. It gets copies of just those, and nothing else.
- **Only kinds you allowed.** Each kind of data (`calendar`, `transcripts`, `notes`, `own_answers`) has a line in `[privacy]` in
  your `config.toml` saying where it may go. Before a job runs, Midstory checks every kind it reads. If one is not allowed, the
  job does not run, nothing is sent, and you get a question.
- **Nothing is sent by default for a kind you did not list.** A kind that is not in `[privacy]` goes nowhere.

The home's `config.toml` that `init` writes allows all four kinds to go to Claude, because the built-in jobs need them. Read the
table `init` printed, or run the command below, and change it if you want less.

## Links you tap

A web link you tap in a note or in a calendar event opens outside Midstory, in your browser (on an iPhone, in Safari or an app that
claims that site). That site sees the visit and the full link. Midstory sends it no address of your Lookout and no referrer.
Calendar events, and notes written from mail, can hold links from other people, so the Lookout shows the site each link
goes to after its words: "Join the call (meet.example.com)".

## Update checks (the Mac app)

From 0.1.5 the Mac app checks Midstory's update feed, a public page hosted by GitHub Pages: when you choose **Check for
Updates…**, and about once a day if you allow it. The request names the app and its version; nothing from your notes or your
home goes with it, and GitHub sees your Mac's internet address, as any web site would. 0.1.4 and earlier have no feed and ask
no web site about new versions. [The apps guide](apps.md)
says what else the app and its iPhone and Watch companions do.

A build that does carry an update feed asks once whether it may check by itself. If you say yes, it fetches a small signed update
feed about once a day, and the site that holds it sees your Mac's address and the app's version. Nothing about your notes or
your setup is sent. You can also check by hand from the app's menu, and an update is installed only when you say so.

## Read the report

In the Lookout and the Mac app, the **Privacy** page (on **More**) shows the same report:

<img src="images/desktop-privacy.png" alt="The Privacy page: a report that lists each job, what it reads, the kinds of data it carries, where each kind may go, and that it is allowed to run with Claude" width="600">

In a terminal:

```
midstory privacy
```

For each job it says what the job reads, what kinds of data that carries, where each kind may go, and whether the job is
`allowed to run with Claude` or `blocked`, with a sentence saying why. Notes carry the kinds of the folder they are in:
text that came from a transcript and was written into your notes still counts as a transcript when a later job reads it.

## Sources

If you set up a source that fetches your meetings (Wispr Flow, through `midstory transcripts wispr setup`), the report ends with a
"Sources" part. It says that the source fetches your meeting transcripts through Claude, where meeting transcripts may go, and
whether that is allowed. The source uses the same `transcripts` line in `[privacy]` as the jobs: there is no separate switch.

With Wispr Flow, Claude reads each transcript twice: once while Midstory fetches it, and once when a job writes notes from it.
If `transcripts` may not go to Claude, nothing is fetched and you get one question. Wispr Flow's own summary is never kept.

## Voice notes

Voice notes are off until you turn them on (`enabled = true` under `[voice]` in `config.toml`, or the switch on the Lookout's
Sources page, under More, from this computer). A recording from a paired phone
is turned into text on this computer, by the same speech-to-text program as your audio files; the recording is never sent to
Claude, and the text never goes to the audio feed's transcripts folder.

The words are still text a model may read later, so they get a data kind of their own, `voice_notes`:

- Turning voice notes on adds that kind to the two folders a voice note can write to (`Commitments` and `Daily`), so a job that
  reads those folders carries it. `voice_notes` is listed nowhere at first, so those jobs are **blocked** until you allow it: add
  `voice_notes = ["claude"]` to `[privacy]`, or answer the question in the Lookout. The report says what this means: the
  Commitments job reads this folder, and voice notes there go to Claude when it runs.
- A spoken request to reword a line is kept for the Commitments job as one of your requests, so the `requests` input carries
  `voice_notes` too, while voice notes are on and for as long as a spoken request is still open (up to 7 days).
- A spoken reply to one of the questions is kept as one of your answers, so while any such reply is still kept (30 days) the `own_answers` input carries `voice_notes` too.
- With voice notes off, no job's kinds change. Turning them off afterwards leaves the tag on the two folders, because the text
  is still in your notes.

Recordings stay on this computer for 7 days after a note is done (a held note keeps its recording until you decide), and the
text of each note for 30 days. Logs record ids, states and sizes, never what was said.
After 30 days Midstory also deletes closed reword requests and each run's log, proposal and plan (a small record of the run stays), and blanks the text of a spoken reply to a question; undo needs none of these.

## Change what is allowed

Open `config.toml` in your home and edit the `[privacy]` lines:

```toml
[privacy]
calendar = ["claude"]
transcripts = []          # meeting transcripts go nowhere, so jobs that read them are blocked
notes = ["claude"]
own_answers = ["claude"]
```

`["claude"]` lets a kind go to Claude. `[]` lets it go nowhere. `["local"]` is for a model running on your own computer; the
setting exists, but Midstory has no local model adapter yet, so a kind allowed only there blocks the jobs that read it
(coming). Run `midstory privacy` after any change to see the result. You can also change these in answer to a question in the
Lookout; those changes are kept in `state/overrides.json` and shown by `doctor`.

## Where secrets live

Secrets are in the `secrets/` folder of your home, as plain files with mode 600, which means only you can read them:

- `secrets/calendar.urls`: your private calendar links;
- `secrets/ntfy.url`: your notification address (optional, below).

Midstory refuses to use a secrets file that other users can read; `midstory doctor` tells you the `chmod 600` to run. Secrets
are never printed, logged or put in an error message, and `secrets/` is kept out of the home's git history. Jobs never read
the home at all.

## The Lookout stays off the internet

The Lookout can approve changes to your notes, so it only listens on this computer or on your own private Tailscale network, and
refuses to start anywhere else. See [the Lookout on your phone](lookout-on-your-phone.md). Do not use `tailscale funnel`.
The command that sets Tailscale up for you refuses while Funnel is on.

Turning on HTTPS for your tailnet (needed for the phone) publishes your computer's `.ts.net` name in public certificate logs;
Tailscale's own documentation says so. Pick a computer name that says nothing private.

## Notifications (optional)

[ntfy](https://ntfy.sh) can nudge your phone when something needs you. It is off until you set it up:

```
midstory notify set
```

It reads the topic address from standard input, and saves it with mode 600. `midstory notify` says whether a topic is saved and
whether pushes are private; `midstory notify remove` forgets the address. You can also save it on the Lookout's Sources page
(under More).

A push is sent only in three cases: a change to your notes was put back, a job cannot go on until you answer, or a job has been
failing for 6 hours or more. What is sent is short text that Midstory itself writes, such as "A job is waiting for your answer".
It never includes your notes, transcripts, calendar text or anything a model wrote. A failing-job push names the job (for example
`meeting-notes.daily`) and says what kind of problem it is.

`private = true` under `[notify]` in `config.toml` makes every push say only "N questions waiting" or "Midstory needs a look",
with no job names and no link to your Lookout (a link would tell the ntfy server your computer's name). `midstory init` writes
that line. Without it, pushes are not private and carry the titles and details above. Either way they pass through the ntfy
server, and anyone who knows your topic address can read your alerts, so choose a long one nobody could guess.

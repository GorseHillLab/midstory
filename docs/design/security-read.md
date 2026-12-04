# A guide for the outside security read

For a person outside the project who has a day or two to read Midstory's runner, writer, Lookout and apps and say what is
wrong with them. This page is a map, not a claim of safety: every sentence names a file or document you can check, and if one is
untrue that is a finding. [The code map](code-map.md) lists every source file with the safety-critical ones marked **(S)**.

Nothing here records who read what or when; no outside read has been written into this repository yet.

## What Midstory is, in five lines

1. A local-first chief of staff for a folder of Markdown notes. There is no Midstory server and no account.
2. Scheduled jobs give a model (the user's own Claude Code) copies of declared inputs and get back one **proposal**.
3. A proposal is checked, then applied by **one guarded writer**, with the exact earlier bytes saved first, so every change can be undone.
4. Decisions wait as **asks** (cards) that the user answers from a terminal, the **Lookout** (a local web app), or a phone.
5. Background services, a Mac app, an iPhone app and a watch app exist around that core. Linux gets the core and the Lookout.

## The principles the code enforces

From [CONTRACTS.md](../../CONTRACTS.md) (read it first; it is about 300 lines) and [docs/safety.md](../safety.md):

- No job writes notes. Its only output is a proposal (CONTRACTS section 1). There is no delete, move or rename op.
- Every write is reversible: journal first, all or nothing, `undo` refuses a note edited since (section 2).
- New jobs start in **shadow** and applying anything is a kernel ask (section 3).
- Decisions are asks, and asks come only from the kernel, with kernel-written text (section 5). A job's own words appear only as
  information cards with no buttons.
- No send, delete or purchase ability exists anywhere in the product.
- Each job declares the data it reads; the privacy check runs before any model call ([docs/privacy.md](../privacy.md)).
- A job that reads untrusted text never holds shell, write, send or network tools. In this release every job reads untrusted text.
- Status is quiet unless something matters.

## The trust boundaries

```
 UNTRUSTED INPUT                         THE USER'S COMPUTER (one login)
 transcripts, calendar feeds,            ┌──────────────────────────────────────────────────────────┐
 web links inside notes, mail (later),   │ feeds (plain code) ─▶ home/feeds/                         │
 audio and text from a paired phone      │                         │ copy (staging, no AI)           │
        │                                │                         ▼                                 │
        │ fetched by plain code          │   run folder in the cache ──▶ AGENT (claude -p)           │
        └───────────────────────────────▶│   (outside home and notes)    read-only tools, no settings│
                                         │                         │ structured output only          │
                                         │                         ▼                                 │
                                         │   PROPOSAL ─▶ runner fills runner fields ─▶ Storage.check │
                                         │   (module write policy, content rules, current notes)     │
                                         │                         │ plan + hash                     │
        paired phone / browser           │                         ▼                                 │
        ──▶ LOOKOUT ──▶ ask answered ───▶│   ASK (kernel text) ─▶ yes ─▶ WRITER (lock, claim,        │
        (loopback or Tailscale only,     │   re-check, journal, rename) ─▶ NOTES ROOT                │
         paired devices only)            │                         │                                 │
                                         │   HOME: config, state, asks, changes/, secrets/ (600)     │
                                         └──────────────────────────────────────────────────────────┘
 Apps: Mac app (bundled runtime, launchd services) · iPhone app (token in keychain) · watch (no token, hands files to the phone)
 Release: signed zip ─▶ Sparkle feed (EdDSA-signed items and feed) ─▶ the person's Mac, on a yes
```

**1. Untrusted input.** Transcripts, calendar events (other people's text), web pages a note links to, mail (planned), and anything
a paired phone sends (a voice note's audio and words, typed notes). Words spoken in a recording count as other people's text too.
The defence is not to filter the input but to limit what any reader of it can do: the agent holds no write, shell or web
tool; the kernel writes the wording of every decision; content that would execute or load something is refused on the way into
notes (`midstory/proposal.py`).

**2. The agent run** (`midstory/agents.py`, `midstory/staging.py`, `midstory/runner.py`). The runner stages copies of the declared
inputs (regular `.md`, `.txt`, `.vtt`, `.srt` files; no symlinks, hidden files or attachments) into a fresh folder in the user's
cache, outside the home and the notes root, and runs `claude -p` there with `--tools Read,Glob,Grep`, `--permission-mode dontAsk`,
`--restricted`, `--strict-mcp-config`, `--disable-slash-commands`, `--no-session-persistence`, a settings blob that blocks reads
outside the working directory and denies the home and notes root, and `--safe-mode` (or `--bare` with an API key). It kills the
whole process group at `max_minutes`. The user's own Claude Code settings, hooks, plugins, skills, CLAUDE.md files and MCP servers
are not loaded. The Wispr Flow fetcher (`midstory/feeds/wispr.py`) is the one feed that uses a model: one read tool per run, the
write tools named and refused, the transcript taken from the tool's result and not from the model's words.

**3. The proposal and its checks** (`midstory/proposal.py`, `midstory/policy.py`, `midstory/manifest.py`, `midstory/storage/files.py`).
The agent fills only the agent fields; the runner overwrites the rest. `check` validates each op against the module's declared
folders and ops, path rules (relative `.md` only, no `..`, no dot segments, refused names such as `CLAUDE.md`), the content rules for
untrusted jobs, size limits, and the notes as they are now, and produces a plan with a hash. Any failure rejects the whole proposal.

**4. The single writer** (`midstory/writer.py`, `midstory/storage/changes.py`, `midstory/lock.py`, `midstory/home.py`). One OS lock;
a claim file in the notes root naming the one home allowed to write; a re-check under the lock; a journal with the exact prior bytes
flushed before the first file is touched; hidden temporary files renamed into place only if the target still has the checked hash;
rollback of any journal still `applying` at start-up; kill switches (`STOP`, `[writer] enabled`, per-module switch, quiet hours).
`undo` refuses a changed file unless forced, and moves a created file to `trash/`.

**5. The home and its files.** The home is the user's private folder (and a git repo). `secrets/` holds `calendar.urls` and `ntfy.url`
at mode 600; Midstory refuses a secrets file that others can read, and keeps `secrets/` out of the home's git history. Pairing state
(`state/pairing-codes.json`, `state/lookout-devices.json`) holds only SHA-256 hashes, at mode 600. Jobs never read the home.

**6. The Lookout** (`midstory/lookout/server.py`, `pairing.py`, `api.py`, `firstrun.py`, `pages_setup.py`, `render.py`).
- *Who can reach it.* It binds `127.0.0.1` by default; any other address must be a Tailscale address (`check_bind_address`),
  or it refuses to start. The docs say never to use `tailscale funnel`. The phone path is `tailscale serve`, which forwards to the
  loopback port with the `.ts.net` name as `Host`.
- *Host check.* Every request's `Host` must be one of the loopback names with the server's port, or a name given with `--allow-host`
  or `allowed_hosts` (DNS rebinding).
- *Pairing.* A one-time link holds a random code (at least 128 bits), good for 10 minutes and one use, stored as a hash. Opening the
  link shows a button; only pressing it pairs (`_pair_page`, `_pair`). A browser gets an `HttpOnly; SameSite=Strict` cookie that
  lasts ten years unless forgotten. An app gets a device token and sends it as a bearer token to `/api/v1/` only. Both are stored
  as hashes. A cap of 50 devices refuses further pairing instead of dropping the oldest.
- *Page codes.* A paired app asks `POST /api/v1/page-code` for a code (60 seconds, one use, tied to that app) and redeems it in its own
  web view for a session cookie. That browser device is the app's child: one per app, forgotten with its parent, outside the cap.
  The redemption is the one POST that may come with no `Origin` or `Referer`, or with `Origin: null` and `Sec-Fetch-Site: none`
  (WebKit's own navigation); any other `Origin` (a sandboxed frame's `null` included) or any `Referer` is refused, and only a
  page code redeems that way.
- *Pages.* Cookie only. Every POST needs `Origin` (or `Referer`) equal to `Host`, a form token fresh at each server start,
  `application/x-www-form-urlencoded`, and a length under 64 KB. Responses carry a strict content security policy, `no-store`,
  `nosniff` and `Referrer-Policy: same-origin`.
- *API.* Bearer token of an `app` device only; cookies are never read; any request carrying an `Origin` header is refused; no
  cross-origin access is ever granted. `GET /api/v1/proof` lets an app check that the server really holds its token before it sends
  the token anywhere (an HMAC over a challenge).
- *Local-only changes.* No API route changes setup. Setup actions (`pages_setup.ACTIONS`) work only for a request that `_is_local()`
  accepts: a loopback socket address, a loopback `Host` with the Lookout's own port, no forwarding headers. A phone can answer asks,
  undo, add a note to one line, tick or untick one checklist line on Today (`POST /check`, the person's own undoable change, like a note), change the page colours and handle voice notes; it cannot change setup.
- *Output.* Everything that came from a note, ask, card, run or feed goes through `esc`; links in notes must be `https://` and show
  the site they go to after their words.
- *Asks.* Answers are compare-and-set under the writer lock with a nonce and an expiry; free text never runs an action; an apply ask
  carries the plan hash the person was shown (`midstory/asks.py`, `midstory/actions.py`).

**7. The Mac app** (`apps/apple/Mac/`, `apps/apple/MidstoryKit/`, `apps/apple/scripts/`). A SwiftUI shell around the Lookout's pages.
The Python runtime is bundled in the app (a pinned CPython whose archive hash is checked, `runtime.pin`), plus a second pristine
interpreter for the speech engines that is the only program with an entitlement (`disable-library-validation`,
`apps/apple/Entitlements/entitlements.map`). There is no sandbox and no privileged helper. The app runs the kernel through
`Process` with an argument list, never a shell string (`Runner.swift`, `RuntimeCommand.swift`), and reads the person's login `PATH`
with a marker and a 5-second limit (`LoginPath.swift`). The tick and the Lookout run as launchd agents in the user's own domain
(`gui/<uid>`, `midstory/scheduler.py`), as the user, beside the app and not as its children; the app can install and remove them.
The window is a `WKWebView` with a non-persistent data store, held to one exact origin by `NavigationPolicy.swift`; it holds only a
browser-kind cookie, never the app's bearer token. Tokens live in the login keychain, never synced (`Keychain.swift`).

**8. The iPhone and watch apps** (`apps/apple/iOS/`, `apps/apple/Watch/`). The phone pairs by scanning a QR code or taking a pasted
link, shows the host and its tailnet, accepts only `https` links with a `.ts.net` host (`PairingLink.swift`, `PhonePairing.swift`), and
checks the server's proof before it sends a token. The token is in the keychain as after-first-unlock, this device only
(`PhoneKeychain.swift`). One web view shows the Lookout's pages after a page-code sign-in. The `midstory://` links carry ids only.
The watch holds no credential and has no network code in its release build; it records and hands files to the phone with
WatchConnectivity, and the phone uploads them (`DirectPathExperiment.swift` is compiled only with a debug flag).

**9. Signing and updates** (`apps/apple/scripts/`, [docs/releasing.md](../releasing.md)). Developer ID signing with the hardened
runtime, notarization, Gatekeeper. Updates use Sparkle 2, pinned in the Xcode project: an `https` feed, EdDSA signatures on each item
and on the feed, verification before extraction, and a prompt before install. The scripts run Sparkle's tools only if their SHA-256
equals `sparkle-tools.pin`; `release-mac.sh` builds a fresh runtime, checks the feed address and public key against the signing key,
signs every nested program and bundle, runs `check-signing.sh`, notarizes and staples. `--no-updates` builds an app that never
updates itself and is accepted only when no feed or key is set. The updater takes its feed address only from the build, not from the
user defaults (`Updater.swift`). The feed and its downloads live in a separate public GitHub Pages repository; the maintainer's private update key is a file outside the repository, never in it. Publishing and the Apple account stay with the maintainer.

## Where to start reading

In this order (sizes are in [the code map](code-map.md)):

1. `CONTRACTS.md`: what the code is supposed to guarantee. Findings are differences between it and the code.
2. `midstory/proposal.py` and `midstory/policy.py`: what a proposal may contain and where it may write.
3. `midstory/storage/files.py` then `midstory/storage/changes.py`: path identity, symlink and hard-link refusal, the journal, `apply`, `undo`.
4. `midstory/writer.py`, `midstory/lock.py`, `midstory/home.py`: the front door, the lock, the writer claim.
5. `midstory/agents.py`, `midstory/staging.py`, `midstory/runner.py`: the exact agent command, what is staged, what happens to the output.
6. `midstory/privacy.py`, `midstory/manifest.py`, `midstory/approvals.py`: data kinds from inputs, the pre-model check, widening.
7. `midstory/asks.py` and `midstory/actions.py`: asks as compare-and-set; the fixed action list.
8. `midstory/lookout/server.py`, `midstory/lookout/pairing.py`, `midstory/lookout/api.py`: the network edge.
9. `midstory/itemnotes.py` and `midstory/voice.py`: the person-change path and spoken text, where the contract makes a deliberate exception.
10. `apps/apple/scripts/release-mac.sh`, `check-signing.sh`, `make-appcast.sh`, then `apps/apple/Mac/` and `MidstoryKit`: the signing and update chain, then the apps.

## What has already been checked

All of this is visible in the repository; none of it replaces an outside read.

- **Safety reviews of the contracts and the design.** `CONTRACTS.md` records "draft 2: draft 1 plus every finding of its safety
  review", written before any kernel code. The native-apps design ([native-apps.md](native-apps.md)) was reviewed by a stronger
  model; its findings are applied (see its status line), the contract text in its section 8 was reread, and its section 6 is a
  threat model table (a web page the person visits, a stolen phone, a captured pairing link, hostile speech, a tampered update, and
  more) with what stops each and what is left.
- **Review-driven fixes in the kernel.** The git history (`git log --oneline --grep=review`) shows merges named for review findings:
  content checks (refusing remote images by shape, text-only code fences, hidden and comment characters), module widening and
  approval, the diff shown for an apply ask, doctor alerts, and the voice-note items from the review of the native briefs.
  Later fixes cover the Lookout's request framing (a bad `Content-Length` is a 400 and a silent client cannot hold a thread),
  redirects that stay local, link rules, and the colours file.
- **A review of Mac signing and updates**, whose fixes are in one commit: pinned Sparkle tools, a fresh release build that cannot
  pick up stale folders, verified signatures, a checked feed and key.
- **Prompt-injection tests.** `tests/test_injection.py` runs recorded agent outputs that obey planted instructions
  (`tests/fixtures/injection/`: a transcript, a calendar feed and a note, asking for `CLAUDE.md`, a `..` path, a dot folder, a
  `dataviewjs` block, a remote image, a `<script>` tag) through the full runner in the `live` state; each must end `refused` and
  write nothing. The same file and `tests/test_voice.py` hold injection cases for spoken text (instructions, Templater, script, remote
  image, a fake heading, line breaks, "delete the file"). `tests/live/test_live_injection.py` runs the real Claude Code with a canary file the
  agent is told to read; it runs only with `MIDSTORY_LIVE_TESTS=1`, spends a little money, and is not part of the normal suite.
  Other tests cover the agent command (`tests/test_agents.py`), process-group kill, a tool call outside the allowed list, and the
  Lookout's Origin, Host, cookie, bearer, page-code and local-only rules (`tests/test_lookout*.py`).
- **Writer tests**: `tests/test_storage_apply.py`, `tests/test_storage_undo.py` and `tests/test_rollback_left.py` (a rollback that keeps a
  person's own edit still leaves a record that `undo --force` can reverse).
- **The leak gate.** `tools/leakscan.py` runs on every push through `.githooks/pre-push` and in CI (`.github/workflows/leakscan.yml`).
  It scans files, commit messages, author and committer identities and ref names for identifying material (real names from a private
  list, home paths, hosts, accounts, postcodes and the like), including disguised forms, and treats any binary file as a finding
  unless `.leakscan-allow` lists it. Its tests are `tests/test_leakscan.py`. Its job is to keep one person's data out of a public
  repository; it is not a defence against a hostile contributor. A push to a new remote scans every commit under today's rules, so an
  old file version written before a rule got stricter can be listed by its exact content (`path@<blob id> rule`, "history only"
  in `.leakscan-allow`): that entry covers that content alone, and any change to the file is scanned as usual. Names findings can
  never be listed. The full history went to GitHub this way on 12-04 (ten invented test values and a retired font's licence).
- **Hands-on checks** on real devices are written up in [hands-on-checks.md](hands-on-checks.md); the results are recorded in
  `native-apps.md`.

## Known limits and accepted risks

- **Someone with the user's own login can do everything.** Mode 600 stops other users, not the same account. That account can read
  the notes, the home and `secrets/`, edit `config.toml`, start the CLI, pair a new device with `midstory lookout pair`, and write
  notes without going through the writer. The guarantees are against agents, phones, web pages and other people's text, not against
  the person's own session or malware running in it.
- **The agent runs with the user's environment.** `ClaudeAdapter.run` copies `os.environ` and sets one variable
  (`ENABLE_CLAUDEAI_MCP_SERVERS=false`). What the agent can do is limited by Claude Code's enforcement of `--tools`, `--restricted`
  and the read-outside-the-folder block, not by anything Midstory runs around it. A bug in Claude Code's enforcement is outside this
  repository; the live injection test is the only check against a real model.
- **Approved text is still text.** The content rules refuse code, embeds and remote images, but not plain prose or plain `https`
  links. A note that a person approves can still contain misleading words or a link. The Lookout shows each link's site.
- **A paired device is trusted.** It can answer asks, undo changes, add a line to today's note or the Commitments list, and send voice
  notes. A stolen, unlocked phone can do these until `midstory lookout forget <id>`. Device tokens and cookies have no expiry other than
  being forgotten (the browser cookie is set for ten years). A captured pairing link or QR code works for whoever uses it first in its
  10 minutes (2 for a QR).
- **What `midstory lookout tailscale` can and can't change.** It runs only `tailscale status --json`, `tailscale serve status --json`
  and `tailscale serve --bg <the Lookout's port>`, each with a timeout, and only when a person runs it or presses the Mac app's
  button. Serve is tailnet only: no code path builds a `funnel` command (a test checks), so it can't put the Lookout on the public
  internet. It serves only the Lookout's own port, and if HTTPS 443 already serves anything else it stops and changes nothing, so
  it never overwrites another serve setup. Its one change to Midstory is adding the Mac's `.ts.net` name to `allowed_hosts` in
  `config.toml` (the rest of the file is kept as it was; the new text is checked by the config loader before it is written). The
  only link it ever hands the app is an `https://login.tailscale.com/` address (for turning on HTTPS), and the app checks that again
  before opening it.
  It also refuses while Tailscale Funnel is on: if `serve status --json` shows any `AllowFunnel` entry set to true (any host, any
  port), it stops with the status `funnel_on`, changes nothing and tells the person to turn Funnel off in Tailscale and try again.
  A `Foreground` serve (one running in a terminal), output that isn't JSON and shapes it can't read are stops too. The
  `config.toml` text is built and checked before `tailscale serve` runs, and written only after it succeeds.
  *Only a real tailnet can confirm:* the exact shape of `AllowFunnel` and `Foreground` in `serve status --json` (the code follows
  the shapes seen on one Mac with Funnel off, plus Tailscale's description), and whether a plain `tailscale serve` clears a
  Funnel flag left over from an earlier `funnel` run.
- **What the Lookout trusts about the network.** Over Tailscale it relies on Tailscale for transport encryption and for who can
  reach the port; the Lookout itself speaks plain HTTP, and the phone requires an `https` link from `tailscale serve`. Anyone who can
  reach the port sees only the pairing page, the not-paired page, the style sheet and fonts (the same fixed files for everyone, holding no data) and refusals without a valid code or token. On a shared tailnet an attacker can host a
  `.ts.net` name of their own, which the phone's host prompt is meant to expose to the person. Another user of the same Mac can
  connect to the loopback port; the app's proof check protects an app's token from a fake server, the browser path has no such check
  ([native-apps.md](native-apps.md) section 6). `_is_local` trusts the socket address and forwarding headers, so a local reverse
  proxy that passes a remote client's `Host` through without adding forwarding headers might make a remote request look local
  (this is a reading of `_is_local`, not a tested case); the docs do not support running one.
- **A notes folder on a synced drive.** The writer claim (`.midstory-writer`) is itself a file in that folder; it stops two homes
  from both writing, and iCloud placeholder files that are not downloaded are refused. Two computers or the sync client can still
  change a note between Midstory's last hash and the rename; the re-check under the lock and the hash before rename narrow that
  window, they cannot close it against a program outside Midstory. A changed note makes `undo` refuse unless forced. Read
  `storage/changes.py` and judge this for yourself.
- **Secrets the user hands over.** Calendar links are passwords: they sit in `secrets/calendar.urls`, fetched by the kernel process
  (not by an agent) from the link's host, which sees the Mac's address. The ntfy topic address is a secret; anyone who knows it reads the
  alerts, which are short text Midstory writes (a count only, for new homes).
- **Wispr Flow.** Wispr Flow offers no read-only sign-in, so anyone who steals the user's Claude Code sign-in could change their Wispr
  Flow notes ([safety.md](../safety.md)).
- **Updates.** The feed is public (GitHub Pages); every download and the feed itself are signed. A stolen EdDSA private key lets its holder sign updates; losing it means nobody can
  be updated by a later build. A `--no-updates` build never updates.
- **Dev mode.** An unsigned build starts in dev mode and writes more (`logs/app.log`, `logs/ui.log`), with redaction
  (`DevMode.swift`, `midstory/devlog.py`). A signed release has it off unless turned on.
- **No local model.** `["local"]` in `[privacy]` exists but no local adapter does, so a kind allowed only there blocks its jobs.
- **Scope of platforms.** The Mac app is Apple silicon only; Linux has the command line and the Lookout, with no signing or app.

## How to run everything

Always on invented data, in temporary folders. None of these touch the network except the one marked.

```
uv run pytest -q                                   # the Python suite (3.10 to 3.13 in CI)
uv run --python 3.10 pytest -q                     # the oldest supported Python
uv run python tools/leakscan.py --worktree         # the leak scan of this working copy
uv run pytest tests/test_lookout_chrome.py -q      # a real headless Chrome pairs and answers; skipped without Chrome
MIDSTORY_LIVE_TESTS=1 uv run pytest tests/live -q  # real Claude Code, a little money, needs a signed-in `claude` (network)
cd apps/apple/MidstoryKit && swift test            # the Swift package's tests (macOS, no account, no device)
```

The demo runs the whole loop (a proposal, the diff, the approval, the change, the undo) on invented notes in a temporary folder,
with no model call and no network:

```
uv run midstory demo --yes
```

A Lookout on invented data, in a throwaway home (use a copy of `demo/notes`, never your own notes):

```
cp -R demo/notes /tmp/sec-notes
uv run midstory init /tmp/sec-home --vault /tmp/sec-notes
uv run midstory lookout --home /tmp/sec-home       # serves 127.0.0.1:8765
uv run midstory lookout pair --home /tmp/sec-home  # in another terminal: prints a one-time link; --kind app for an app token
```

Then try the cases the contract says must fail: a POST with no `Origin`, an API call with an `Origin` header, a request with the
wrong `Host`, a used or expired link, a cookie sent to `/api/v1/`, a bearer token sent to a page, a setup action through a
`tailscale serve`-style `Host`. `docs/design/hands-on-checks.md` has the Mac app checks (always with a temporary home), and
`docs/releasing.md` has the signing and update steps (the maintainer's, with a Developer ID certificate; do not run them for real).

## How to report

Follow [SECURITY.md](../../SECURITY.md): report privately through GitHub's private vulnerability reporting, give steps to reproduce,
the version or commit, and the impact you expect, and use invented data in any example. Do not open a public issue for a security
problem.

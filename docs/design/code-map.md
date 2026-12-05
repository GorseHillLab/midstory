# Code map

Every source file of the first release, in a reading order, with its size in lines (rounded to tens) and one line on what
it does. The docs and project files have their own section near the end. The tests are not listed; see the last section.

**How to read it.** Start with the files marked **(S)**: a mistake in one of them would break a safety rule (a note changed
without approval, a secret read, a stranger let in, an unsigned update accepted). Read the groups in order: the kernel's
vocabulary first, then the proposal and the single writer, then the runner and agents, then the Lookout. The rest can wait.
[The security-read guide](security-read.md) says why each trust boundary matters. `tests/test_code_map.py` checks this page: a
new source file can't be added without a line here.


## Kernel: the rules and the plumbing

Start here. These files hold the vocabulary the rest of the code uses.

- `midstory/__init__.py` (<10 lines): The package and its version (one of the four places `tools/release.py` sets).
- `midstory/__main__.py` (<10 lines): Lets `python -m midstory` run the same command as the `midstory` script.
- `midstory/errors.py` (20 lines): The errors Midstory raises; each message is one plain sentence a person can act on.
- `midstory/ids.py` (40 lines) **(S)**: Run ids (UTC time plus 8 hex) and the 128-bit base32 ids a person or a phone can submit; `is_id` and `is_run_id` guard every route.
- `midstory/names.py` (20 lines) **(S)**: NFC-normalise and case-fold, shared by path matching and write policies.
- `midstory/config.py` (360 lines) **(S)**: Reads `config.toml` in the home: writer switches, quiet hours, `[privacy]`, `[lookout]`, `[voice]`.
- `midstory/home.py` (130 lines) **(S)**: The home's identity (`home.json`) and the writer claim (`.midstory-writer`) that keeps two computers from writing one notes folder.
- `midstory/homegit.py` (90 lines): The home's own git record: commits the change manifests.
- `midstory/lock.py` (70 lines) **(S)**: The one OS file lock (`writer.lock`) that serialises every apply, undo and ask answer.
- `midstory/jobstate.py` (120 lines) **(S)**: Job state (`shadow`, `ask`, `live`) in `state/jobs.json`; a new job starts in shadow.
- `midstory/data.py` (20 lines): Finds the built-in modules and demo data, in the installed package or a source checkout.

## Proposal, policy and the single writer

A job's only output is a proposal; these files check it and apply it.

- `midstory/proposal.py` (470 lines) **(S)**: The proposal schema, its limits, and the content checks (executable parts, remote embeds, refused file names, hidden characters).
- `midstory/policy.py` (70 lines) **(S)**: The write policy built from a manifest's `[writes]`: which folders and ops a module may use.
- `midstory/storage/__init__.py` (140 lines) **(S)**: The storage interface: `read`, `list`, `check`, `apply`, `undo`, `history`; the only way notes are touched.
- `midstory/storage/files.py` (400 lines) **(S)**: The plain-file backend's reads and `check`: path identity, symlink and hard-link refusal, placeholder files, plan hash.
- `midstory/storage/changes.py` (560 lines) **(S)**: `apply`, `undo`, the journal, crash recovery and retention: all-or-nothing writes with the exact prior bytes saved first.
- `midstory/storage/fsio.py` (50 lines) **(S)**: Durable file helpers: fsync a folder, write a file atomically, exclusive create.
- `midstory/writer.py` (60 lines) **(S)**: `Writer`: the kernel's front door to notes; puts the kill switches and quiet hours in front of `apply` and `undo`.
- `midstory/itemnotes.py` (430 lines) **(S)**: Person changes: a line or a detail added to one line of today's note or the Commitments list, built by the kernel as module `you`.
- `midstory/staging.py` (280 lines) **(S)**: Plain-code staging: copies a job's declared inputs into a fresh run folder outside the home and notes root; hashes each note.

## Runner and agents

Where a model is called, and everything around that call.

- `midstory/runner.py` (440 lines) **(S)**: `run_job`: gates, privacy check, staging, the agent, checks, then shadow, ask or live; records the run and deletes the run folder.
- `midstory/agents.py` (250 lines) **(S)**: The `claude` adapter (the locked-down command: read-only tools, no settings or plugins, `--restricted`) and the `recorded` adapter.
- `midstory/privacy.py` (130 lines) **(S)**: The privacy check: every data kind of a job must allow the job's model in `[privacy]`, before any model call.
- `midstory/manifest.py` (590 lines) **(S)**: Loads and checks `module.toml`; derives data kinds from inputs; works out what a change widens.
- `midstory/approvals.py` (210 lines) **(S)**: Manifest snapshots and the kernel ask that must be answered before a module that widens anything runs.
- `midstory/offers.py` (160 lines): The offer to move a job out of shadow.
- `midstory/rewordask.py` (220 lines) **(S)**: The one question a shadow run may raise: a change to just the lines a person asked to reword, one ask per note.
- `midstory/overrides.py` (190 lines) **(S)**: Settings changed by an answer (`set_setting`), kept in `state/overrides.json`; the stricter privacy setting wins.
- `midstory/scheduler.py` (910 lines) **(S)**: Decides which jobs are due; writes and installs the launchd, systemd or cron units for the tick and the Lookout; the version stamp.

## Asks, actions and status

Decisions as files, answered by compare-and-set.

- `midstory/asks.py` (660 lines) **(S)**: Asks: one file per decision, raised only by the kernel, answered under the lock with a nonce and an expiry.
- `midstory/actions.py` (200 lines) **(S)**: The fixed list of actions an answer may run: apply or discard a proposal, set a job state or setting, approve a module change.
- `midstory/tailscale_setup.py` (260 lines): `midstory lookout tailscale`: `tailscale serve` for the Lookout (never funnel) and its `.ts.net` name in `allowed_hosts`.
- `midstory/status.py` (550 lines): The run record and the quiet status view: shows only what needs attention.
- `midstory/notify.py` (200 lines) **(S)**: ntfy alerts: the topic address is a secret (`secrets/ntfy.url`, mode 600); alert text is written by Midstory, never by a model.
- `midstory/retention.py` (150 lines) **(S)**: Deletes what `docs/privacy.md` promises is gone: spoken text after 30 days, old logs and run plans.
- `midstory/voice.py` (930 lines) **(S)**: Voice notes tied to one item: spool, on-computer transcription, held notes, drafts of replies, reword requests; spoken text never chooses anything.
- `midstory/report.py` (500 lines): `midstory report`: a plain-text problem report with notes, accounts and paths removed.
- `midstory/devlog.py` (260 lines): Dev mode (`MIDSTORY_DEV=1`): what a hands-on tester sees, written to `logs/ui.log` for the build to read.

## Sources and feeds

Plain code that copies outside data into the home's `feeds/`. Everything here is untrusted input.

- `midstory/feeds/__init__.py` (<10 lines): Package note: feeds are read-only copies the jobs may stage.
- `midstory/feeds/files.py` (40 lines): Atomic writes inside the home's `feeds/` folder.
- `midstory/feeds/secrets.py` (80 lines) **(S)**: Reads `secrets/calendar.urls`; refuses a file other users can read; never prints a link.
- `midstory/feeds/calendar.py` (160 lines): Fetches the saved calendar links and writes one text file per local day.
- `midstory/feeds/ics.py` (490 lines): A standard-library iCalendar reader: events in a window, repeats expanded.
- `midstory/feeds/transcripts.py` (270 lines): Copies transcripts an app writes into the home's `feeds/transcripts/`.
- `midstory/feeds/lokalbot.py` (230 lines): Reads a LokalBot meeting-note export folder as a transcript source.
- `midstory/feeds/audio.py` (410 lines): The audio-file fallback: recordings dropped in a folder become transcripts on this computer.
- `midstory/feeds/wispr.py` (1220 lines) **(S)**: The Wispr Flow fetcher: one read tool per run, write tools named and refused, transcript taken only from the tool result.

## The Lookout (local web app and JSON API)

Who can reach it, and what they can do. Read `server.py`, `pairing.py`, then `api.py`.

- `midstory/lookout/__init__.py` (<10 lines): Package note.
- `midstory/lookout/server.py` (790 lines) **(S)**: The server: bind check (loopback or Tailscale only), Host check, Origin and form-token checks, cookies, routing, `_is_local`.
- `midstory/lookout/pairing.py` (420 lines) **(S)**: One-time codes, page codes, device tokens and cookies (kept as hashes), the device cap, forgetting a device.
- `midstory/lookout/api.py` (540 lines) **(S)**: The `/api/v1/` routes: bearer tokens only, any `Origin` refused, proof of the server, page codes, answers, notes, voice uploads.
- `midstory/lookout/firstrun.py` (370 lines) **(S)**: The setup-only server for a computer with no home (`midstory setup`), on loopback with its own one-time link.
- `midstory/lookout/pages_setup.py` (600 lines) **(S)**: Setup, Sources, Privacy and Jobs pages and the actions their buttons run; every action is local-only.
- `midstory/lookout/render.py` (620 lines) **(S)**: HTML for the pages, the organizer chrome (title tab, status line, strip of four buttons, More page, pixel owl); everything that came from a note, ask, card, run or feed goes through `esc`; link hosts shown after the words.
- `midstory/lookout/live.py` (60 lines): The live state a paired device's pages show: the status line's items (Timer, Lookout, Claude), the Waiting count, blocking asks, the clock.
- `midstory/lookout/pages_notes.py` (100 lines): The "Add a note" page for one item.
- `midstory/lookout/pages_voice.py` (80 lines): The Voice notes page: draft replies and held notes.
- `midstory/lookout/theme.py` (60 lines): The Lookout's colour theme: one saved name for the whole Lookout (a display preference; tested in `tests/test_lookout_theme.py`; its pages and picker in `tests/test_lookout_theme_pages.py`).
- `midstory/lookout/static/lookout.css` (180 lines): The pages' style sheet: the organizer look, one rule per colour theme, the strip, the theme picker's swatches, the companion window from 900px.
- `midstory/lookout/static/lookout.js` (50 lines): The pages' script (F1 to F4, PageUp and PageDown, a pressed class, saving a theme when one is chosen), served by the Lookout itself (the content security policy allows no other script).
- `midstory/lookout/static/fonts/AtkinsonHyperlegible-Bold.woff2` (binary): Font file (SIL OFL 1.1).
- `midstory/lookout/static/fonts/AtkinsonHyperlegible-Regular.woff2` (binary): Font file (SIL OFL 1.1).
- `midstory/lookout/static/fonts/DotGothic16-Regular.woff2` (binary): Font file (SIL OFL 1.1).
- `midstory/lookout/static/fonts/OFL-AtkinsonHyperlegible.txt` (90 lines): The font's licence, unchanged.
- `midstory/lookout/static/fonts/OFL-DotGothic16.txt` (90 lines): The font's licence, unchanged.
- `midstory/lookout/static/fonts/README.md` (14 lines): Where the fonts came from.

## Command line

`midstory ...`. These files build the writer, the agent and the handlers the same way everywhere.

- `midstory/cli/__init__.py` (110 lines): The `midstory` command and its sub-commands.
- `midstory/cli/common.py` (80 lines) **(S)**: Opens a home and builds the agent, writer and answer handlers, the same way for every command.
- `midstory/cli/setup.py` (560 lines): `init`, `doctor` and `demo`: the first-hour commands.
- `midstory/cli/jobs.py` (130 lines): `run`, `undo`, `status`, `privacy`.
- `midstory/cli/decisions.py` (150 lines): List, answer and dismiss asks; ask to move a job's state.
- `midstory/cli/background.py` (880 lines) **(S)**: `tick`, `schedule`, `calendar`, `transcripts`, `lookout` (serve, pair, devices, forget), `notify`.
- `midstory/cli/session.py` (270 lines): Commands for use inside Claude Code: `today add`, `note`, `plugin session-start`.
- `midstory/cli/wispr.py` (670 lines) **(S)**: `transcripts wispr ...`: setup, login, the tick step, its cards and `doctor` lines.
- `midstory/cli/report.py` (30 lines): `midstory report`.
- `midstory/cli/dev.py` (70 lines): `midstory dev`: read what a hands-on tester sees.
- `midstory/setup_actions.py` (600 lines) **(S)**: What setting Midstory up does, as plain functions shared by the command line and the setup pages.

## Modules

Manifests, prompts and Claude Code plugin files shipped with the first release. No module code runs; a module is data.

- `modules/README.md` (10 lines): What a module is.
- `modules/commitments/module.toml` (30 lines) **(S)**: Manifest: reads notes and requests, writes `Commitments`.
- `modules/commitments/README.md` (40 lines): What the module does.
- `modules/commitments/prompts/daily.md` (90 lines): Daily prompt: keep one list of commitments.
- `modules/commitments/prompts/weekly.md` (40 lines): Weekly prompt: information cards only, no ops.
- `modules/meeting-notes/module.toml` (20 lines) **(S)**: Manifest: reads transcripts and notes, writes `Meetings`, `Daily`, `People`.
- `modules/meeting-notes/README.md` (<10 lines): What the module does.
- `modules/meeting-notes/prompts/daily.md` (90 lines): Daily prompt: transcripts to meeting notes.
- `modules/morning-brief/module.toml` (20 lines) **(S)**: Manifest: reads calendar, notes and answers, writes `Daily`.
- `modules/morning-brief/README.md` (<10 lines): What the module does.
- `modules/morning-brief/prompts/daily.md` (50 lines): Daily prompt: the short brief.
- `midstory/plugin/.claude-plugin/plugin.json` (10 lines): The Claude Code plugin's manifest.
- `midstory/plugin/.claude-plugin/marketplace.json` (10 lines): The plugin's marketplace entry.
- `midstory/plugin/hooks/hooks.json` (10 lines): The plugin's session-start hook (runs `midstory plugin session-start`).
- `midstory/plugin/skills/add-to-today/SKILL.md` (20 lines): Skill: add one line to today's note through `midstory today add` (the guarded writer); never started by the model on its own.
- `midstory/plugin/skills/ask-my-notes/SKILL.md` (20 lines): Skill: answer a question from the notes, after checking `midstory privacy` allows it; its only shell permission is `midstory today where`.
- `midstory/plugin/skills/whats-waiting/SKILL.md` (20 lines): Skill: summarise `midstory ask` and `midstory status`; those are its only shell permissions.
- `midstory/plugin/templates/home-CLAUDE.md` (30 lines): The CLAUDE.md template for a home.

## Mac app (SwiftUI)

A native shell around the Lookout's pages. No sandbox. The services run beside the app, not as its children.

- `apps/apple/Mac/MidstoryApp.swift` (60 lines): App entry and delegate.
- `apps/apple/Mac/AppModel.swift` (770 lines) **(S)**: The app's state: first run, pairing through the bundled command line, installing and removing services, notifications.
- `apps/apple/Mac/Runner.swift` (130 lines) **(S)**: Runs the bundled kernel as an argument list through `Process`, never `sh -c`.
- `apps/apple/Mac/LookoutWebView.swift` (90 lines) **(S)**: The window's web view: non-persistent store, one exact origin, everything else to the default browser.
- `apps/apple/Mac/Keychain.swift` (70 lines) **(S)**: Device tokens in the login keychain, never synced.
- `apps/apple/Mac/Updater.swift` (70 lines) **(S)**: Sparkle: starts only with a checked feed and public key; the feed address comes only from the build.
- `apps/apple/Mac/Views.swift` (230 lines): The app's own screens.
- `apps/apple/Mac/Support.swift` (100 lines): Dialogs and small helpers.
- `apps/apple/Fonts/README.md` (15 lines): The organizer look's fonts as TTF for the apps' own screens, with their licences.
- `apps/apple/Mac/Log.swift` (150 lines): App log and dev-mode log.
- `apps/apple/Mac/OrganizerStyle.swift` (190 lines): The organizer look for native screens: colours, fonts, title tab, cards, buttons.
- `apps/apple/Mac/QRCodeDrawing.swift` (20 lines): Draws the pairing QR code.
- `apps/apple/Mac/Assets.xcassets`: The Mac app icon in every size, drawn by `tools/app_icon.py`.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/RuntimeCommand.swift` (100 lines) **(S)**: One call of the bundled kernel: program, arguments, environment; never a shell string.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/NavigationPolicy.swift` (60 lines) **(S)**: Where the web view may go: the exact origin, else the browser, else nowhere.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/InstallLocation.swift` (50 lines) **(S)**: Where the app may install services from (not a quarantined Downloads copy).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/LoginPath.swift` (100 lines) **(S)**: Reads the person's login `PATH` with a marker and a 5-second limit; keeps only absolute entries.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/CommandLink.swift` (70 lines) **(S)**: "Install the midstory command": a link in `~/.local/bin` to the launcher in the bundle.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/UpdateSettings.swift` (90 lines) **(S)**: Decides whether the updater may start, from the feed address and public key in Info.plist.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/HomeChoice.swift` (80 lines) **(S)**: Which home the app manages; no silent default.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/MoveToApplications.swift` (40 lines): The offer to move to Applications.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/BrowserToken.swift` (70 lines) **(S)**: The window's own browser-kind token, kept apart from the app's bearer token.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/LookoutPort.swift` (30 lines): Reads the Lookout port from `config.toml`.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/MenuModel.swift` (30 lines): The menu bar's first line.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/NotificationPlan.swift` (20 lines): When the app posts a local notification.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/DeviceListing.swift` (60 lines): One row of the Devices window.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/CLIOutput.swift` (110 lines): The shapes the kernel prints for the app (`--json`).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/DevMode.swift` (170 lines): Dev mode: the decision, redaction and rotating log.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/OrganizerPalette.swift` (150 lines): The organizer look's themes, contrast pairs and type rules as plain numbers.

## iPhone and Apple Watch apps

The phone holds the token; the watch holds none. MidstoryKit is shared with the Mac app.

- `apps/apple/MidstoryKit/Package.swift` (10 lines): The Swift package manifest for MidstoryKit (no outside dependencies).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/APIClient.swift` (210 lines) **(S)**: Calls `/api/v1/` with the bearer token; builds the requests.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/HTTPTransport.swift` (70 lines): The request and transport protocol, so tests need no network.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/Models.swift` (380 lines): JSON models for the API routes.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/Protocols.swift` (40 lines): The token-store shape the app targets implement.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PairingLink.swift` (130 lines) **(S)**: Parses a pairing link or QR payload: https only, no user info, no port, `.ts.net` check.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PhonePairing.swift` (130 lines) **(S)**: What the phone shows before pairing (the host and tailnet, the own-Mac warning, the second question for a different tailnet), and the pairing itself, which keeps the token only when every reply came from a Tailscale address.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/TailscaleAddress.swift` (40 lines) **(S)**: Whether an address a connection really used is in Tailscale's ranges; fails closed on anything else.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/Proof.swift` (80 lines) **(S)**: Checks that the server really holds this device's token before the token is sent.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PhoneKeychain.swift` (90 lines) **(S)**: The phone's token store: after first unlock, this device only.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PagesSignIn.swift` (30 lines) **(S)**: Signing in to the pages with a one-time page code, only on the paired Mac.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/ConsoleNavigation.swift` (79 lines) **(S)**: How the phone's web view treats a navigation and a `midstory://` link.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/AppLink.swift` (30 lines): The `midstory://` links; they carry an id, never text.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PhoneUpload.swift` (120 lines) **(S)**: Builds the voice-note upload request.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/PhoneForgetting.swift` (40 lines): The upload time limit, and what forgetting a Mac clears.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/Outbox.swift` (310 lines): The outbox and retry model (pure logic).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/StoredJSON.swift` (60 lines): Reading lists the app keeps on disk, telling missing from unreadable.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/VoiceNote.swift` (210 lines): A note's id, target and metadata.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/NoteOwnership.swift` (20 lines): Which Mac a note belongs to.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/WatchLink.swift` (230 lines): Wire shapes between the watch and the phone.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/WatchInbox.swift` (190 lines): The phone's side of a recording from the watch.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/WatchOutbox.swift` (160 lines): The watch's outbox (pure logic).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/WatchNoteIDs.swift` (20 lines): Which notes came from the watch (ids only).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/WaitUntil.swift` (20 lines): Waiting for something that takes a moment to come up (the Lookout after its service is installed or restarted).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/DemoLookout.swift` (308 lines): A stand-in Lookout inside the app, with invented data, for demos. It answers, undoes (the question comes back), dismisses and ticks, in memory.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/DemoFonts.swift` (25 lines): The bundled font files, carried inline in the demo pages.
- `apps/apple/MidstoryKit/Sources/MidstoryKit/NoteLineLabel.swift` (50 lines): A Markdown line as a person reads it (no marker, box or link brackets).
- `apps/apple/MidstoryKit/Sources/MidstoryKit/DemoPages.swift` (326 lines) **(S)**: The demo's web pages (Waiting, Today, Changes, More, Status) and `DemoAction`, the only `midstory-demo://` links they use.
- `apps/apple/iOS/App/MidstoryPhoneApp.swift` (40 lines): App entry.
- `apps/apple/iOS/App/AppModel.swift` (564 lines) **(S)**: The phone's state: pairing, token, outbox, refresh.
- `apps/apple/iOS/App/PairView.swift` (160 lines) **(S)**: Scan or paste a pairing link; ask before pairing.
- `apps/apple/iOS/App/WebScreens.swift` (322 lines) **(S)**: The one web view of the Lookout and its page sign-in; in the demo it follows only the pages' own demo links.
- `apps/apple/iOS/App/BackgroundUploader.swift` (100 lines) **(S)**: Voice uploads through a background session.
- `apps/apple/iOS/App/WatchBridge.swift` (100 lines): The phone's side of WatchConnectivity.
- `apps/apple/iOS/App/RootView.swift` (70 lines): The app's root screen.
- `apps/apple/iOS/App/NotesViews.swift` (340 lines): Note recording screens.
- `apps/apple/iOS/App/SettingsView.swift` (80 lines): Settings (and, in the demo, Reset the demo).
- `apps/apple/iOS/App/Support.swift` (150 lines): Launch arguments (`--demo`) and small helpers.
- `apps/apple/iOS/App/OrganizerStyle.swift` (256 lines): The organizer look for native screens and the dark strip.
- `apps/apple/iOS/App/Assets.xcassets`: The iPhone app icon (one 1024-pixel image), drawn by `tools/app_icon.py`.
- `apps/apple/Watch/App/MidstoryWatchApp.swift` (10 lines): App entry.
- `apps/apple/Watch/App/WatchModel.swift` (240 lines): What the watch screens show; records and hands to the phone; holds no token.
- `apps/apple/Watch/App/Recorder.swift` (100 lines): One recording, AAC, stops at 2 minutes.
- `apps/apple/Watch/App/WatchViews.swift` (160 lines): The watch screens.
- `apps/apple/Watch/App/WatchSupport.swift` (90 lines): Launch arguments for demos.
- `apps/apple/Watch/App/Assets.xcassets`: The Watch app icon, the same drawing pulled in for the round screen, drawn by `tools/app_icon.py`.
- `apps/apple/Watch/DirectPath/DirectPathExperiment.swift` (110 lines): A debug-only experiment (compiled only with `DIRECT_PATH_EXPERIMENT`); release builds of the watch app keep no network code.

## Mac scripts: build, sign, release

Run by the maintainer, never by an automated helper. The tests run them with stand-ins (`tests/test_apple_scripts.py`, `tests/test_apple_signing.py`, `tests/test_apple_updates.py`, `tests/test_apple_iphone_install.py`).

- `apps/apple/scripts/release-mac.sh` (280 lines) **(S)**: Build, sign, check, notarize, staple and zip the app; optionally add it to the update feed.
- `apps/apple/scripts/check-signing.sh` (100 lines) **(S)**: Read-only proof that every program and bundle is signed by the team, hardened and timestamped, with only the allowed entitlements.
- `apps/apple/scripts/signing-lib.sh` (110 lines) **(S)**: Shared helpers: reads the team file and the keychain's list of identities.
- `apps/apple/scripts/signing-setup.sh` (110 lines): Says what is ready for signing and what is missing.
- `apps/apple/scripts/make-appcast.sh` (180 lines) **(S)**: Signs a zip with Sparkle's `sign_update`, adds it to the feed, and verifies both signatures.
- `apps/apple/scripts/sparkle-lib.sh` (50 lines) **(S)**: Copies a Sparkle tool into a private temporary folder and checks the copy against the pin; the scripts run the copy.
- `apps/apple/scripts/sparkle-keys.sh` (60 lines) **(S)**: Makes, reads or backs up the real update key through the pinned tool (generate, public, export).
- `apps/apple/scripts/make-test-key.sh` (40 lines): Makes a throwaway test key with openssl (no keychain) for the local update test.
- `apps/apple/scripts/appcast.py` (110 lines) **(S)**: Adds one release to an appcast, refusing a build number that is not higher.
- `apps/apple/scripts/sparkle-tools.pin` (10 lines) **(S)**: The SHA-256 the scripts require of Sparkle's tools before they run.
- `apps/apple/scripts/build-runtime.sh` (180 lines) **(S)**: Builds the bundled Python runtime from the pinned archive (hash checked).
- `apps/apple/scripts/runtime.pin` (10 lines) **(S)**: The pinned Python archive: release, file name, SHA-256.
- `apps/apple/scripts/install-package.sh` (200 lines) **(S)**: Puts this tree's package into a runtime folder, or checks that what is there matches.
- `apps/apple/scripts/check-bundle.sh` (230 lines): Checks a built runtime the way the services use it.
- `apps/apple/scripts/build-mac.sh` (100 lines): An unsigned (ad hoc) build for testing.
- `apps/apple/scripts/install-iphone.sh` (200 lines): Builds the iPhone app (with its watch app) for the plugged-in iPhone, installs and launches it with `devicectl`; `--dry-run` changes nothing.
- `apps/apple/scripts/upload-iphone.sh` (90 lines) **(S)**: Archives and exports the iPhone app for App Store Connect; sends it to TestFlight only with `--upload`, and refuses a dirty tree or mismatched versions.
- `apps/apple/scripts/ExportOptions-iphone.plist` (20 lines): The export settings for that script (App Store Connect, automatic signing); names no team, which the script adds in a temporary copy.
- `apps/apple/scripts/adhoc-app.entitlements` (10 lines): The one entitlement the ad hoc test build needs; never for a release.
- `apps/apple/scripts/midstory-launcher.sh` (10 lines): The small launcher the installed `midstory` command links to.
- `apps/apple/scripts/serve-test-feed.sh` (20 lines): Serves an update feed on 127.0.0.1 for the hands-on update test.
- `apps/apple/scripts/serve_feed.py` (70 lines): The server behind it; loopback only.
- `apps/apple/scripts/sizes.sh` (30 lines): Reports the size of a built runtime.

## Tools

For the maintainer and CI.

- `tools/leakscan.py` (1158 lines) **(S)**: The leak scanner: stops anything that identifies a real person, employer, account or machine from entering the repository or its history.
- `tools/release.py` (300 lines): Version bump, changelog section and wheel check; never tags, pushes or publishes.
- `tools/dev-setup.sh` (30 lines): Installs the pre-push hook that runs the leak scanner.
- `tools/test-remote.sh` (90 lines): Runs the tests on another machine over ssh.
- `tools/app_icon.py` (190 lines): Draws the app icon (the pixel grove: a cut through a layered forest, the midstory lit) into the Mac, iPhone and Watch apps' asset catalogs, standard library only; `tests/test_app_icon.py` checks the committed images are exactly what it draws.
- `tools/demo_video.py` (1060 lines): Makes the demo video from invented notes: captioned and silent, or with a voiceover from `--narration DIR` (one clip per scene, trimmed and mixed into the mp4). Phone scenes and Mac scenes (the real Lookout page in a drawn window frame). Runs the leak check on each live page first. `--stills DIR` makes no video and writes the README's and the guides' pictures instead (the `STILLS` list: Lookout pages at phone and desktop size, and the first-run setup page on a second temporary home), with the same check before each one.
- `tools/record_narration.py` (230 lines): A terminal recorder for the voiceover: shows each scene's line from `demo_video.STORYBOARD`, records it with `tools/mic_record.swift` (macOS only), plays it back, and offers keep, redo, skip or quit.
- `tools/mic_record.swift` (30 lines): Records the Mac's sound input to a WAV until told to stop, with macOS's own recorder; `record_narration.py` builds it with `swiftc`. Not ffmpeg, whose Mac capture loses chunks of sound.

## README and guide images

Screenshots of the demo's invented notes, made by `tools/demo_video.py --stills DIR` into a temporary folder and copied in by
hand after a look (except `iphone-demo.png` and `mac-app.png`; see [the demo video and pictures](../demo-video-and-pictures.md)). Binary files,
shown in the README and the guides.

- `docs/images/phone-decision.png`: A decision card waiting for a yes, in the organizer look (phone, 390 wide).
- `docs/images/phone-change.png`: The change shown line by line before you approve (phone).
- `docs/images/phone-undo.png`: The Changes page with an Undo button for each change (phone).
- `docs/images/desktop-lookout.png`: The Lookout's Waiting page as a companion window: four buttons, the waiting list, the decision with its buttons (1280 by 800).
- `docs/images/iphone-demo.png`: The iPhone app's demo (a real capture from the iOS Simulator, status bar set to 9:41), made by hand, not by `--stills`.
- `docs/images/mac-app.png`: The Mac app's window on Waiting, in dark mode (Night colours), on the demo's invented notes with its background services running: a real window capture made by hand, not by `--stills`.
- `docs/images/desktop-setup-start.png`: The first-run page `midstory setup` opens, with Start setting up, on a home not set up yet (1280 by 800).
- `docs/images/desktop-setup.png`: The Setup page scrolled to Install the timers and the Lookout service (1280 by 800).
- `docs/images/desktop-sources.png`: The Sources page: calendar link, transcripts folder, audio recordings (1280 by 800).
- `docs/images/desktop-jobs.png`: The Jobs page: each job's state, next run and buttons (1280 by 800).
- `docs/images/desktop-privacy.png`: The Privacy page's report of what each job reads and where it may go (1280 by 800).
- `docs/images/phone-today.png`: The Today page before any change: calendar and commitments (phone).
- `docs/images/phone-pair.png`: The page a phone opens from a pairing link, with Pair this device (phone).

## Docs and project files

Plain Markdown and settings. Read `CONTRACTS.md` before any code.

- `README.md` (50 lines): What Midstory is and where to start.
- `CONTRACTS.md` (300 lines): The five interfaces the kernel enforces.
- `ROADMAP.md` (50 lines): What is built and what comes next.
- `CHANGELOG.md` (80 lines): What each release contains.
- `CONTRIBUTING.md` (30 lines): How to propose a change.
- `SECURITY.md` (20 lines): How to report a problem.
- `CLAUDE.md` (50 lines): The rules for Claude Code sessions in this repository.
- `.githooks/pre-push` (10 lines) **(S)**: Runs the leak scanner before every push.
- `.github/workflows/test.yml` (20 lines): Runs the tests on Linux and macOS.
- `.github/workflows/leakscan.yml` (10 lines): Runs the leak scanner in CI.
- `.leakscan-allow` (42 lines): Lines the leak scanner is told to let through; each needs a reason. A `path@<blob id>` entry covers one exact old version of a file only (history kept as it was).
- `docs/install.md` (200 lines): Installing Midstory.
- `docs/first-hour.md` (260 lines): Setting up and the first hour.
- `docs/safety.md` (140 lines): What keeps your notes safe.
- `docs/privacy.md` (120 lines): What goes to Claude, and what never does.
- `docs/iphone-app-privacy.md` (60 lines): The privacy policy for the iPhone and Watch apps, to host where the maintainer chooses.
- `docs/app-store.md` (90 lines): Draft texts and privacy answers to paste into App Store Connect for TestFlight.
- `docs/writing-a-module.md` (150 lines): How to write a module.
- `docs/notes-on-items.md` (80 lines): Adding a detail to one line, or asking to reword it.
- `docs/lookout-on-your-desktop.md` (150 lines): Answering asks from a desktop.
- `docs/lookout-on-your-phone.md` (140 lines): Answering asks from a phone.
- `docs/claude-code-plugin.md` (80 lines): The Claude Code plugin.
- `docs/testing-midstory.md` (170 lines): For anyone trying Midstory: what to try and how to send a report.
- `docs/demo-video-and-pictures.md` (80 lines): For contributors: making the demo video, its voiceover and the README pictures.
- `.github/ISSUE_TEMPLATE/tester-report.yml` (60 lines): The issue form for tester reports.
- `docs/releasing.md` (270 lines): For the maintainer: version, changelog, signed Mac releases, updates and the iPhone script.
- `docs/design/security-read.md` (270 lines): A guide for an outside security read.
- `docs/design/code-map.md` (270 lines): This page.
- `docs/design/hands-on-checks.md` (520 lines): Checks that need a person at a real device.
- `docs/design/native-apps.md` (1400 lines): The design of the Mac, iPhone and watch apps.
- `docs/design/look.md` (180 lines): The organizer look's rules (09c): layout, the companion window, themes, the contrast rule, type.
- `docs/design/organizer-mockup.html` (670 lines): The organizer look's reference page (09c); open it in a browser.
- `docs/design/wispr-flow-source.md` (960 lines): The design of the Wispr Flow source.

## Demo data

Invented notes, feeds and recorded model answers, used by `midstory demo` and the demo video. Not source; listed so a reader knows what `demo/` is.

- `demo/README.md` (10 lines): What the demo data is and that all of it is invented.


## Tests, and what is left out

The Python tests are in `tests/`, one file per area, named `test_<area>.py` (for example `tests/test_storage_apply.py`,
`tests/test_injection.py`, `tests/test_lookout_pairing.py`). `tests/fixtures/` holds invented data. `tests/live/` holds the one
test that calls a real model; it is skipped unless `MIDSTORY_LIVE_TESTS=1`. The Swift tests are in
`apps/apple/MidstoryKit/Tests/MidstoryKitTests/`, named `<Thing>Tests.swift`. Left out of this map: tests and fixtures, the rest of
`demo/` (notes, feeds and recorded answers), the Xcode project and property lists, and generated or lock files (`uv.lock`,
`Package.resolved`).

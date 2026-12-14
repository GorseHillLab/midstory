# Changelog

Newest first. `tools/release.py changelog` adds a section for each release; a person edits it before the release is made
(see [releasing](docs/releasing.md)).

## Unreleased

### Added

- **The iPhone app's Settings links to the privacy policy.** **Privacy policy** (also in the demo) opens the project's policy page in the
  phone's browser, not inside the app. This needs a check on a real phone.
- **Updates come from a new address.** Midstory 0.1.5 looks for updates at an address that stopped working when the
  project's repositories moved, so it won't find this version by itself: if you have 0.1.5, install this one by hand once
  (quit, drag it into Applications, **Replace**). From this version on, the app checks an address on the project's own
  domain, which stays put even if the repositories move again.
- **The iPhone app warns when you pair.** A `.ts.net` name does not mean your own tailnet (anyone can publish one), so every pairing
  now says to pair only with a code your own Mac is showing right now, and a code for a different tailnet than the one the phone
  was paired with is asked about a second time, naming both, with Cancel as the safe choice.
- **The iPhone app pairs only with a Mac on a Tailscale network.** After the pairing request the phone reads the address the
  connection really used and keeps the token only for an address in Tailscale's own ranges. A stranger's
  public `.ts.net` name resolves to a public address, so it is refused with one sentence ("The Mac for this code isn't on your
  Tailscale network, so the phone didn't pair…"), nothing is kept and the current pairing is unchanged. The pairing guide says
  Tailscale must be on, on both. This needs a check on a real phone.
- **The iPhone app has a home-screen Settings action.** Press and hold the Midstory icon and choose **Settings**: it opens Settings
  in every state (paired, not paired, the demo), so no page can hide the way to "Forget this Mac". It replaces the always-drawn
  Settings bar, which cost room on every screen; Settings stays a row under **More**. This needs a check on a real phone.
- **"Voice notes are off" has its own answer.** With voice notes off (the default) the Mac now answers a recording with its own
  status and the sentence "Voice notes are off on your Mac…", and the phone shows it and keeps the note, instead of telling you to
  pair again. The Mac also records notes from the watch as `voice-watch`, and answers, notes and ticks made in the phone's page view
  as coming from the phone.
- **The Watch app has a demo.** With no list from the phone, its first screen shows **Try the demo**: invented items, a stand-in
  recording and a pretend phone, so a reviewer without a phone can try it. The reviewer notes say how it starts.
- **More iPhone and Watch fixes from the pre-TestFlight review.** The app's own buttons come back when no page shows, "Pair
  again…" while paired reopens the pages, a reinstalled app clears an old token (only after the first unlock), delivered notes are
  dropped after 7 days (or with their Mac), other QR codes no longer stop the scanner, unused send code is gone, and notification
  sounds can play. Opening Record or Settings from a page needs a tap in WebKit's eyes, but a script's click counts as one, so
  that is not a barrier: what protects you is that those screens only show what you can do anyway, and the always-there Settings
  button. Leaving the demo no longer loses a watch note, the second question also covers a phone paired on an earlier build and
  can't be dropped, a recording refused because voice notes are off is kept and sent again only when you press **Try again
  now**, and the Watch demo can no longer leave a stand-in recording behind. The docs say deleting the app does not unpair the Mac
  side.
- **The iPhone app is ready for TestFlight.** Both apps carry a privacy manifest (no tracking, no data collected, the two
  required-reason API uses declared) and say they use no non-exempt encryption. `apps/apple/scripts/upload-iphone.sh` archives and
  exports the build and, only with `--upload`, sends it to App Store Connect. [Releasing](docs/releasing.md) has the account
  steps, [App Store Connect texts](docs/app-store.md) the drafts to paste, and [the privacy policy](docs/iphone-app-privacy.md) the
  policy for the phone app. Still to do: the account steps and Apple's beta review.
- **The apps have an icon.** A cut through a layered forest in pixel art, on the organizer's screen: tall pines and low shrubs
  in faint, unlit segments, and only the middle layer, the midstory, lit. The Mac, iPhone and Watch apps all carry it (the Mac
  app used to show a blank one). `tools/app_icon.py` draws every size from one pixel map.
- **The README says who Midstory is for and how to get it.** A download line for the Mac app, a short "Who it's for" list (what notes, which computers, Claude Code and your own Claude usage, a phone being optional and needing Tailscale), a list of the words you'll see, and a short "Is it safe for my notes?" block. The iPhone and Watch apps are said plainly not to be available to testers yet, and the install guide says where to find the clone address and how to get `uv`.
- **A tester report form.** Problem reports go to GitHub issues through a **Tester report** form that asks how you run Midstory, what happened and what you expected, takes the `midstory report` text, and makes you confirm you removed anything private.
- **The tester guide is for anyone.** [Testing Midstory](docs/testing-midstory.md) no longer assumes an invitation; its "send a report" step now says to use the form, that issues are public and that security problems go to private reporting.
- **The demo video and pictures notes have their own page.** [The demo video and the pictures](docs/demo-video-and-pictures.md) holds what was in the tester guide, linked from [CONTRIBUTING](CONTRIBUTING.md).
- **First-hour fixes.** It says early that a phone is optional and needs Tailscale, says the Mac app has had a Tailscale button since 0.1.4, and tells you to back up your notes before letting a job file changes on its own.
- **The guides have pictures.** [The first hour](docs/first-hour.md), [the Lookout on your desktop](docs/lookout-on-your-desktop.md), [the Lookout on your phone](docs/lookout-on-your-phone.md), [the apps guide](docs/apps.md) and [privacy](docs/privacy.md) now show the page or button each step names: the first-run setup page, Setup, Sources, Jobs, Privacy, Today, the pairing page, the decision card and Undo. They are renders of the real Lookout pages on the demo's invented notes, made by `tools/demo_video.py --stills` (no screen captures).
- **The demo video can have a voiceover.** `tools/demo_video.py --narration DIR` reads one recording for each scene (from the
  recorder below, or any other, such as phone voice memos), trims the silence and the tap that starts or stops a recording,
  makes each scene as long as its line takes to say and mixes the clips into the video, with none of their tags. The captions stay, so it still
  works with the sound off. Without `--narration` the video is silent, as before.
- **`tools/record_narration.py` records the voiceover.** A terminal tool for the person who reads the script: it shows each
  line and what is on screen, records it, plays it back and lets you keep, redo, skip or quit. Mac only. It records with
  macOS's own recorder (a small Swift program it builds the first time), because ffmpeg's Mac capture lost about one chunk of
  sound in eight, which sounded like pops.
- **The README has the narrated demo video**, three minutes on the demo's invented notes, hosted by GitHub (not stored in
  git).
- **The demo video shows the Mac app.** Two scenes show the Waiting page in a window drawn around the real page. The storyboard
  has new lines to read, and a card on privacy after the title.
- **The demo video's Chrome stays away from the keychain.** It starts with a stand-in keychain, so a run with a temporary home
  folder no longer puts a "Keychain Not Found" dialog on the screen.

### Changed

- **0.1.5 is a full release now, not a pre-release**, so the README's download link opens it directly. Later releases are
  made the same way ([releasing](docs/releasing.md)).

- **The pairing page and the not-paired page have Midstory's look.** They used to be plain black text on white. They now have the organizer's screen, title tab and filled button, with nothing live on them. To draw them, a device that is not paired may now load the style sheet and the fonts (the same fixed files for everyone, holding no data); the script, the manifest and the icons still need pairing.
- **The repository is public, as an early preview.** No announcement yet. The guides no longer say the repository is private
  or that you need an invitation: anyone can download the Mac app from the Releases page. Security problems go through
  GitHub's private vulnerability reporting (see SECURITY.md).
- **The guides recommend LokalBot for meetings and dictation.** The README, install, first-hour, desktop and testing guides
  name [LokalBot](https://lokalbot.com) (free, open source, transcribes on your computer) as the app to use, with its
  **Meeting note export** first in the first hour's transcripts step and any other app's folder after it.
- **Sources lists LokalBot first, as recommended.** The choice of which app wrote your transcripts reads "LokalBot,
  recommended (free, open source and private)", above "Any app (plain files)". What is selected doesn't change: plain files
  until you choose LokalBot.

## 0.1.5 - 2026-12-04 (preview)

A sixth signed, notarized Mac build for invited testers, made from the commit tagged `v0.1.5`, and the first that updates
itself. Like 0.1.4 it is for Apple-silicon Macs on macOS 14 or newer. Install it by hand once: download `Midstory-0.1.5.zip`
from the Releases page of the private Midstory repository on GitHub, quit Midstory, drag the new one into Applications and
choose **Replace**. Later versions arrive through **Check for Updates…**.

### Added

- **The Mac app updates itself.** From 0.1.5, **Check for Updates…** works: the app checks Midstory's update feed (and about
  once a day, if you allow it), shows what is new and installs it when you say yes, checking the maker's signature on the feed and
  the download first. The background services move to the new version by themselves. Install 0.1.5 by hand once (quit Midstory,
  drag it into Applications, **Replace**); later versions arrive through the app.

### Changed

- **Waiting's cards are plainer.** The small empty box and the "!" on every question card (and the box on each line of the list
  beside them) are gone: they looked pressable but did nothing, and a mark on every card singled nothing out.

### Fixed

- **The Mac app no longer says the background services aren't running just after it set them up.** After **Install background
  services**, or when a new copy of the app first opens and restarts the services on its own code, it checked once, a moment
  before the Lookout was listening, and kept saying they weren't running until you pressed **Check again**. It now gives the
  Lookout up to 20 seconds to answer.

## 0.1.4 - 2026-12-04 (preview)

A fifth signed, notarized Mac build for invited testers, made from the commit tagged `v0.1.4`. Like 0.1.3 it is for Apple-silicon
Macs on macOS 14 or newer, and **updates are still off**: download `Midstory-0.1.4.zip` from the Releases page of the private
Midstory repository on GitHub. Testers never got 0.1.2 or 0.1.3, so this build brings everything in them (below) as well as
these changes:

### Added

- **The iPhone app's demo answers its questions.** Before pairing, the demo now works like the paired app on invented notes:
  Waiting shows one question at a time with its buttons (Prev and Next move between them), a yes that changes a note moves to
  Changes and **Undo** there brings the question back, Today has lines you can tick, and the four buttons along the bottom
  (Waiting, Today, Changes, More) move between the pages. Nothing leaves the phone. **Settings, Reset the demo** starts it over.
- **One step to put the Lookout on your tailnet for your phone.** In the Mac app, **Pair a phone…** now has **Set up Tailscale for
  my phone**; the command is `midstory lookout tailscale` (`--dry-run`, `--json`). It runs `tailscale serve` for the Lookout's
  port (never `funnel`), puts your `.ts.net` name first in `allowed_hosts` in `config.toml` (pairing uses the first name, so a
  renamed Mac pairs with its new one), restarts the Lookout service (not the timer, so a running job carries on) and goes on to
  the code. It stops with one plain sentence if Tailscale is missing, signed out, has no `.ts.net` name or needs HTTPS turned on
  (with a button to Tailscale's own page), and it never changes a serve setup that is already there. It refuses while Tailscale
  Funnel is on (that would put the Lookout on the open internet), and stops, changing nothing, on a serve running in a terminal,
  on output it can't read, or when the edit to `config.toml` can't be made. It reads `config.toml` again after `tailscale serve`,
  so an edit made meanwhile is kept. The manual steps stay in the phone guide, which now
  says that turning on HTTPS publishes the computer's `.ts.net` name in public certificate logs.

### Fixed

- **A look over every screen** (the Lookout's pages, the Mac app and the iPhone app, on invented notes) fixed these:
  - Waiting says who a question is from by name ("from Meeting notes", or "from Midstory" for Midstory's own questions).
  - Changes shows each change's time in your time zone (it was UTC), the job's name, and "1 file" or "2 files". With jobs in
    shadow that haven't run yet, it says they show up after their first run.
  - Jobs puts its state buttons in one row, with no button for the state a job is already in, and says schedules in words
    ("Runs Mondays at 8:00. Next: Monday 7 December at 8:00.").
  - Today's Daily note and Commitments cards leave out the note's own title and empty headings, and the clock in the title row
    keeps time on a page left open.
  - Status on a phone shows each job as a block, so job names are no longer split across lines.
  - Setup shows "Install the timers and the Lookout service" once, and "Remove…" only when something is installed; the Claude
    Code line reads "Claude Code 2.1.336 is installed."
  - Sources explains a missing speech model, voice notes and ntfy in plain words, and the first-hour guide has the speech-model
    steps. Privacy's card titles start with a capital letter.
  - The Mac window's warning about the background services says what is wrong in plain words, with no file path (`midstory
    schedule check --plain` gives the same words).
  - Pair a phone shows its title once, and its "do it yourself" line names this home's own Lookout port, not always 8765.
  - In the Mac menus, "Remove background services" is greyed out when nothing is installed, the menu bar's first line says
    "2 waiting" once (not "2 waiting — 2 waiting"), the menu bar item is named "Midstory" for VoiceOver (not "Inbox"), and the
    Devices window opens only from "Devices…".
  - The iPhone app's buttons read "Done" and "Cancel", not all capitals; Record's "What is it about?" list shows each line as
    you read it (no `-`, no `[ ]`, `[[Name]]` as the name); Settings shows "Try again now" only when a note is waiting; and the
    demo's pages use the app's own font, with the four buttons reaching the bottom of the screen.
- When Claude Code signs out (or reaches its usage limit) in the middle of the week, the status now says so once, for all the
  jobs it stopped, with the right step (sign in, or wait for the reset) and that they run again at their next time. It used to
  give one line per job, each ending "Run it again; if it keeps failing, look at its log." The status line under the title
  says "Claude signed out" or "Claude at its limit" then, not "Timer failing".
- `midstory transcripts audio-run` exits 1 when no speech-to-text program can be used, or when the program fails on every file
  (it said why, but exited 0), and the Sources page shows that run as an error. Another run already going is not an error.
- `midstory ask answer ID yes` on a question that files changes now says the change was made and prints the `midstory undo`
  command for it, as the first-hour guide says.
- `midstory doctor --live`, and **Check the Claude sign-in (makes one call)** on Setup, told people who were signed in to sign
  in. Claude Code hands back the answer as a `StructuredOutput` tool call, which the check took for a failure; it now accepts that
  one tool, and any other tool call still fails the check.
- Ticking a line, or adding a detail, in a note that mixes two kinds of line ending is refused with a plain sentence and changes
  nothing; a copy of a list line inside a code block no longer gets a checkbox, nor do two lines that differ only by trailing
  spaces (a tick on either was refused).
- On Today at phone width, a checklist line's **Add a note** link ran off the edge of its card. It now follows the line's words,
  as on a plain line, and a done line's strike-through doesn't cross it.
- Today no longer shows the daily note's front matter (the `---` block with its date and tags) as text, as Commitments already
  didn't.
- The demo video's captions describe the organizer look (the quiet status line, the filled button), not the console's lamps.
- The iPhone app's welcome screen says **Pair with your Mac** and **Try the demo (no Mac needed)**, in the same capitals as
  every other button, not the console look's all-caps.

### Tests

- A layout test opens every Lookout page at 320, 375, 390 and 1280 px in headless Chrome and fails if any text runs off its
  card or the page scrolls sideways (skipped when no Chrome is installed).
- A test runs a home unattended for a simulated week across the clocks going back (ticks every 15 minutes, a night asleep, a day
  shut): no step fails, each daily job runs once per due slot, nothing piles up, the clean-week offer comes once, and the notes
  stay untouched.
- A second simulated week has Claude Code signed out from Tuesday morning to Thursday noon (and, in a short case, at its usage
  limit): the status names the cause once with the right step, nothing is written, no step fails, each job runs once per slot
  after sign-in, and the clean-week offer waits seven clean days and comes once.
- Another simulated run leaves the home alone for 22 days with nobody answering: asks past their expiry close as expired with
  nothing applied, an ignored clean-week offer comes back once a week at most (never two open at once), every job stays in
  shadow, and the files, size and status stay within limits.

## 0.1.3 - 2026-12-03 (preview)

A fourth signed, notarized Mac build for invited testers, made from the commit tagged `v0.1.3`. Like 0.1.1 it is for Apple-silicon
Macs on macOS 14 or newer, and **updates are still off**: download `Midstory-0.1.3.zip` from the Releases page of the private
Midstory repository on GitHub. Testers never got 0.1.2, so this build brings everything in 0.1.2 (below) as well as these
changes:

### Added

- On Today, each checklist line in your Commitments and your daily note is a real checkbox. Tick it and the line is marked done in
  the note (`[x]`); untick it to undo. Done lines stay where they are, ticked and struck through. You can undo a tick from
  Changes, on the Mac window or on a paired phone.

### Fixed

- Updating on a Mac no longer leaves the background services stopped: Midstory waits for the old copy to stop before starting
  the new one, and tries again if the Mac is slow to let go.
- The arrow keys step through the themes in Setup, in the Mac app and in Safari on a Mac. Safari doesn't focus a
  clicked choice, so the keys used to scroll the page instead.

## 0.1.2 - 2026-12-03 (preview)

A third signed, notarized Mac build, made from the commit tagged `v0.1.2`. The maintainer checked it, but it was **not given to
testers**: the check turned up two fixes, so testers get all of it in 0.1.3. This build replaces the console look with the
organizer look. Changes since 0.1.1:

- **The Lookout's pages have the organizer look:** a title tab, one quiet status line that names a problem in words, and four
  buttons (Waiting, Today, Changes, More), along the bottom on a phone and down the left in a wide window, where Waiting also
  lists every waiting question beside the open one. Status, Jobs, Sources, Privacy, Setup and Voice notes moved onto More (with
  Record and Settings in the iPhone app). The `[▒]` colour box and Setup's card colours list are gone.
- **Easier-to-read text.** The pixel font (DotGothic16) is now only on the big question title and the "All clear" headline,
  at sizes where its dots stay sharp. The title tab, clock, headings, buttons and badges use Atkinson Hyperlegible Bold, on
  the Lookout's pages and in the apps' own screens. The README's pictures show the new type.
- **Five colour themes, and "Match the system".** In Setup, under Theme, pick Classic, Backlight, Paper, Night or Amber, or let
  the Lookout follow your device's light and dark mode; choosing one previews it and Save keeps it. One theme is used on every
  page and every device; a paired phone may change it too, though the rest of Setup stays read-only there. The apps follow it.
- **The Mac and iPhone apps' own screens get the organizer look.** Pairing, Settings, the welcome screen and the Mac app's own
  windows now have a title tab, outlined cards and rounded buttons, in the Lookout's colour theme (or your device's light or
  dark mode), with DotGothic16 and Atkinson Hyperlegible built in. The Watch is unchanged.
- **The README's pictures and the demo video's stage show the new look.**
- **The iPhone app's pages open after pairing.** The phone's web view signs in to the Lookout's pages with `Origin: null`,
  which the Lookout refused, so the app said the pages couldn't be opened. It now accepts that only together with
  `Sec-Fetch-Site: none`, which a page from another site can't send. The app's messages say "Lookout", not "console".
- **Roadmap.** Phase 4's organizer look is done: a pocket-organizer redesign of the Lookout's pages and the apps' own screens,
  with five colour themes and the theme picker.

## 0.1.1 - 2026-12-03 (preview)

A second signed, notarized Mac build for invited testers, made from the commit tagged `v0.1.1`. Like 0.1.0 it is for
Apple-silicon Macs on macOS 14 or newer, and **updates are still off**: a new version means downloading the new zip,
`Midstory-0.1.1.zip`, from the Releases page of the private Midstory repository on GitHub. Changes since 0.1.0 (commit 38b8733):

- **Release zips carry no macOS `._` files.** 0.1.0's first zip held them; Finder's unzip left them in the app, broke the seal
  of its updater framework, and macOS refused to open it. The zip was remade the same night, and `release-mac.sh` now makes
  zips without them and refuses one that has any.
- **The Mac app finds Claude Code installed through nvm or another Node manager.** It looked only in the login PATH and three
  usual folders, so it said `claude` was missing on Macs where Terminal finds it. It now also checks nvm's default version,
  Volta, asdf, mise, Bun, `npm -g` and Claude Code's older local folder, and asks an interactive shell as a last resort.
- **The first-run setup page's second box no longer covers the Set up Midstory button.** Boxes now leave room for their
  drop shadow on every page.
- **Docs caught up with the build.** A guide to the Mac, iPhone and Watch apps; a page listing every command, with a test that
  fails when a command is missing from it; the tester, install and first-hour guides cover the signed Mac app; the safety,
  privacy and other guides were checked line by line against the code; the release guide has what the first real release showed.
- **The Lookout no longer waits on a name lookup when it starts.** Python's built-in web server asks the system for the
  full name of 127.0.0.1 as it opens its port, a reverse DNS lookup used only by old CGI scripts. On some Macs that lookup
  does not come back for half a minute or more, so the Lookout and the setup page now skip it.
- **Tests and CI.** Every test now starts without the XDG folder settings, so a test never reads a folder set in the
  environment. One failing job in the test run no longer cancels the others. The bundle check waits up to 30 seconds for the
  Lookout (GitHub's Mac runners are slow) and shows the Lookout's own output when it fails. If the Lookout hangs, that output
  ends with where it is stuck: the Lookout service writes every thread's stack to its log when it gets `SIGUSR1`, and keeps running.
- **Roadmap.** Says where the build stands: v0.1 is built, and phase 4 is under way.
- **Screenshots in the README.** `tools/demo_video.py --stills DIR` takes four screenshots of the demo's invented notes (three
  phone, one desktop), with the same check for paths and names before each one. They are in `docs/images/`.

## 0.1.0 - 2026-12-02 (preview)

The first signed, notarized Mac build, made from commit 38b8733 for invited testers only. It is for Apple-silicon Macs on
macOS 14 or newer. **Updates are off:** there is no update feed or key yet, so **Check for Updates…** is greyed out, and a new
version means downloading a new zip. It goes out as `Midstory-0.1.0.zip` on the Releases page of the Midstory repository on
GitHub, which is private for now. There is no public download and nothing on a package index. What it contains:

- **The kernel.** Configuration, a scheduler, a job runner, and one guarded writer. No job writes notes directly; the writer
  applies only what you approved, records each change before making it, and `midstory undo` puts your notes back. New jobs
  start in shadow, showing what they would have done. See [what keeps your notes safe](docs/safety.md).
- **Asks.** Decisions wait as cards you answer from the terminal or from your phone. Status stays quiet unless it matters.
- **Privacy.** Each job declares the data it reads, and a privacy check runs before any model call. Only what a job declares,
  of kinds you allowed, goes to Claude through your own Claude Code. See [privacy](docs/privacy.md).
- **Commands.** `init`, `doctor`, `demo`, `run`, `undo`, `status`, `privacy`, `ask`, `tick`, `schedule`, `calendar`,
  `transcripts`, `voice`, `notify`, `setup`, `lookout`, `today`, `note`, `plugin` and `report`.
- **Modules.** Three built-in modules: morning brief, meeting notes and commitments. A module is a folder with a manifest and
  prompts; see [writing a module](docs/writing-a-module.md). The built-in prompts were tuned after real runs on the
  invented demo notes, and a job that reads untrusted text holds no shell, write, send or network tools. Each prompt is tied
  to its runs: change it and the shadow week starts again.
- **Notes on items.** `midstory note` adds a detail to one line, or asks to reword it. A detail is added at once; a reword
  waits as a request for the next Commitments run. See [notes on items](docs/notes-on-items.md).
- **Voice notes.** Off until you turn them on. A recording from a paired phone becomes text on your own computer with a local
  speech-to-text program; the audio is never sent to Claude. The text becomes one added line. A reword waits for the next
  Commitments run. Spoken words never decide anything.
- **Sources.** Calendar feeds, transcript folders, Wispr Flow's notetaker, and an audio-file fallback that turns recordings
  into transcripts locally. See [your first hour](docs/first-hour.md).
- **The console look and card colours.** The Lookout's pages, the Mac window and the iPhone app look like an old control
  console: four lamps that stay dark while all is well, page keys along the top (F1 to F9), one work order at a time with Prev and
  Next, and an owl. The `[▒]` box gives a job's cards new colours on every device; holding it, or Setup's list, puts the standard
  colours back. The iPhone app is one console screen with RECORD and SETTINGS at the top.
- **Setup without a terminal.** `midstory setup` opens a setup page in your browser, with a first-run page for a new home and
  pages for sources, privacy and jobs. Changes are made from the same computer only.
- **The Lookout.** A small local web app for answering asks from a desktop or a phone: see
  [on your desktop](docs/lookout-on-your-desktop.md) and [on your phone](docs/lookout-on-your-phone.md).
- **A JSON API for native apps.** `/api/v1/` carries pairing (app and browser kinds, with a proof that the server is your
  Lookout), asks, answers, changes, undo, notes and voice notes. There is a limit on paired devices, a pairing code can be revoked, and a device can be forgotten.
- **Services.** The timers and the Lookout service run isolated (`python -I`) and carry an owner record, so the command line and
  the Mac app never fight over them. `midstory schedule restart` picks up an update.
- **Retention.** Spoken words are removed after 30 days: closed reword requests, run logs, proposals and plans go too, and
  undo does not need them.
- **Tester report.** `midstory report` writes a problem report with names, paths and links scrubbed out, safe to send. See
  [testing Midstory](docs/testing-midstory.md).
- **Apps.** The Mac app is released (see above). An iPhone app and an Apple Watch app are built and tested in the
  simulator, and `apps/apple/scripts/install-iphone.sh` puts them on your own devices. They are not released, and they need
  real devices for the last checks. See [install](docs/install.md).
- **Signed Mac releases, and updates for later.** `apps/apple/scripts/release-mac.sh` builds a fresh runtime and app in a private folder,
  signs every program with a Developer ID certificate, checks the signing, sends the app to Apple to be notarized, staples it
  and zips it. It refuses a checkout with changes or stray files git does not show. Updates come through Sparkle, pinned to one
  release: the feed and every update are signed, the app asks before installing, a release proves its update key matches the
  app's, and `--no-updates` makes a build that never updates (until there is an update key and a download site). After an
  update the background services move to the new code by themselves, and never to an older build. See
  [releasing](docs/releasing.md).
- **Demo.** Invented demo notes, and a `demo` command that runs the whole loop (proposal, diff, approval, change, undo) in a
  temporary folder without touching your notes. `tools/demo_video.py` makes a short captioned video of the same loop from the
  repo, in a headless browser, pressing the same buttons a phone would; see [testing Midstory](docs/testing-midstory.md).
- **A Claude Code plugin.** Skills to see what is waiting, ask questions of your notes, and add a line to today's note, all
  through the guarded writer. See [the plugin](docs/claude-code-plugin.md).
- **Safety tooling.** A leak scanner that runs on every push, and `tools/release.py` for the version, the changelog and a
  check of the built wheel. See [releasing](docs/releasing.md).
- **For security readers.** [A guide for an outside security read](docs/design/security-read.md) (the trust boundaries, where
  to start, what has been checked, the known limits) and [a map of every source file](docs/design/code-map.md), with the files
  where a mistake would break a safety rule marked. A test keeps the map complete.

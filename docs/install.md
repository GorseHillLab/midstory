# Install

## What you need

- A Mac or a Linux computer.
- Python 3.10 or newer. (Not Windows, and not Intel Macs, yet.)
- git. Midstory keeps a history of its changes in your home folder with git. It still works without git, but keeps no history.
- [Claude Code](https://claude.com/claude-code), installed and signed in. Run `claude` once in a terminal to sign in. It needs a Claude plan or account that includes Claude Code,
  and **the jobs use your own Claude usage.**

## Install

Midstory is not published to a package index yet, so install it from a clone of the repository. With
[uv](https://docs.astral.sh/uv/):

You need [uv](https://docs.astral.sh/uv/) first. If `uv` is missing, follow that link, or on a Mac run `brew install uv`.
To clone, open the repository's page on GitHub, press the green **Code** button and copy the address it shows, then use it in
place of the words in angle brackets:

```
git clone <the address from the Code button> midstory
cd midstory
uv tool install .
```

Or with pipx, from the same clone:

```
pipx install .
```

Check it worked:

```
midstory --version
```

If the terminal says `command not found`, the folder uv installs programs into is not on your path yet. Run
`uv tool update-shell`, then close the terminal and open a new one (with pipx, `pipx ensurepath` does the same).

## Make your home

The quickest way is from your browser: run `midstory setup`, pick your notes folder on the page that opens, and carry on in
the Lookout (see [the Lookout on your desktop](lookout-on-your-desktop.md)). From the terminal instead:

Midstory keeps its own files in a **home** folder, apart from your notes. Pick a new folder and say where your notes are:

```
midstory init ~/midstory-home --vault ~/Notes
```

`--vault` takes an existing folder of Markdown notes (an Obsidian vault works, and so does any folder of `.md` files). If you
have no notes folder yet, ask for a new one inside the home:

```
midstory init ~/midstory-home --managed
```

That makes `Daily`, `Meetings` and `People` folders for you. If you give neither, `init` asks you at the terminal. Add
`--zone "Europe/London"` (or your own time zone) if the guess it makes is wrong.

If your home is not `~/midstory-home`, add `--home <that folder>` to each command, or set `MIDSTORY_HOME` to it.

`init` also puts one question in your list for each built-in module, asking whether it may run; `midstory ask` shows them.
Nothing runs until you answer. See [your first hour](first-hour.md).

## The Mac app

There is a Mac app for Apple-silicon Macs (macOS 14 or newer). The newest release, Midstory 0.1.5, is signed with a Developer ID
and notarized by Apple. It is an early preview: [download `Midstory-0.1.5.zip` from the latest release](../../../releases/latest).
Open the zip, drag **Midstory** into **Applications**, and open it from there (see [testing Midstory](testing-midstory.md), and
[the apps](apps.md) for what each screen and menu item does).
The iPhone and Watch apps are not available to testers yet; on a phone, use [the Lookout in the browser](lookout-on-your-phone.md).

**Updates ask first.** On its second launch a signed build asks whether it may check for updates by itself (about once a
day); either way it has **Check for Updates…** in its menu. It looks at the feed its build came with, checks
that the feed and the download carry the maker's signature, and tells you what is new. It installs nothing until you say yes,
and it never installs in the background. A build with no feed leaves the item greyed out, and hovering over it says why. That is the case for anything you build
yourself, and for previews before 0.1.5, which have no feed: to update one of those, download the 0.1.5 zip once and replace the
app; from then on updates come through the app. After an update the app brings the background services onto the new version by itself.

### Build it yourself

If you want your own build instead of the download, you build the app yourself, unsigned. That needs Xcode.

```
apps/apple/scripts/build-runtime.sh     # makes the bundled Python (downloads one pinned archive; add --from FILE to work offline)
apps/apple/scripts/build-mac.sh         # makes apps/apple/build/Midstory.app
```

`build-mac.sh` builds the app, copies the runtime into it, signs it with no identity (Apple silicon needs some signature to run
it) and checks the runtime inside. The app carries its own Python, so it needs no `uv` and no downloads.

- **Put it in Applications first.** The app won't install background services from a temporary place (a disk image, a temporary
  folder, or the read-only copy macOS makes for an app opened straight from Downloads), because the services would point there.
- **Signed or not.** A signed, notarized release opens normally, after the one question macOS asks about an app downloaded
  from the internet. Only an unsigned build you got from someone else needs a right-click, **Open**, then **Open** again, or an
  allowance in System Settings, Privacy & Security. An app you built yourself is not quarantined, so it opens normally.
- **Where it looks for Claude Code.** In your login shell's PATH and the usual places: `~/.local/bin`, Homebrew,
  `/usr/local/bin`, the nvm version you use by default, and the folders Volta, asdf, mise, Bun, `npm -g` and Claude Code's
  older local install use. If it still isn't found, it asks your shell as a last resort. If it still says it didn't find
  `claude`, run `command -v claude` in Terminal: if that prints nothing, install Claude Code and sign in once; if it prints a
  path, quit and reopen Midstory.
- **It manages one home.** On first launch it asks: make a new home in a folder you pick, or choose an existing one. It
  remembers the choice; `--home <folder>` on the command line overrides it for that launch.
- **Leave the command line alone if you like.** The menu item **Install the midstory command** is optional, and refuses to
  replace a `midstory` it didn't make.
- **If you also use the command line,** `midstory schedule install` says when the app owns the timers for a home and refuses
  unless you add `--take-over`; the app asks before it does the same the other way.

## Meetings and dictation: LokalBot (recommended)

Midstory doesn't record meetings. For that, and for dictation, we recommend [LokalBot](https://lokalbot.com): free and open
source, and it transcribes on your computer. Turn on its **Meeting note export** and point Midstory at that folder; the steps
are in [your first hour](first-hour.md#6-choose-where-meeting-transcripts-come-from). On a Mac, LokalBot needs Apple silicon
and macOS 15 or newer.

## Wispr Flow (optional)

If you record meetings with Wispr Flow's notetaker, Midstory can fetch the transcripts for the meeting-notes job. Set it up once:

```
midstory transcripts wispr setup
```

What you need, and what happens:

- **Your Wispr Flow plan must include Notetaker and MCP access.** Without them Wispr Flow refuses and nothing is fetched.
- **Your privacy settings must let meeting transcripts go to Claude.** Claude reads each transcript once while Midstory
  fetches it. If they don't, setup says so, stops, and puts one question in your Lookout.
- **Setup adds Wispr Flow's connection to your Claude Code**, for the Midstory home folder only, then opens your browser so you
  can sign in to Wispr Flow. Over SSH, or on a computer with no screen, it prints a link instead.
- **The sign-in can also change your Wispr Flow notes and folders.** Wispr Flow gives Claude Code one sign-in for reading and
  writing, and Midstory can't make it read-only. Midstory only ever lets its fetcher read: it holds no tool that writes, and it
  never sees or stores the sign-in. Claude Code keeps it.

After that the timer fetches your new meetings about every two hours. Other commands:

```
midstory transcripts wispr sync
midstory transcripts wispr status
midstory transcripts wispr login
midstory transcripts wispr off
```

`sync` fetches now (`--since 2026-11-20` goes back for older meetings, up to 30 days). `status` shows when it last worked.
`login` signs in again if Wispr Flow asks you to; Midstory then raises one card and shows one line on the status page, and
sends no phone alert. `off` stops fetching and keeps what was already fetched. To also sign out and remove the connection from
Claude Code:

```
midstory transcripts wispr off --sign-out
```

`midstory doctor` checks the Wispr Flow set-up once it is on, and `midstory doctor --live` tests the connection. You can tune
the limits in a `[wispr]` table in `config.toml`: `every_minutes` (at least 30), `lookback_days`, `max_meetings_per_sync` and
`max_usd_per_day`.

## What the home holds, and why it is separate

The home holds Midstory's own working files: `config.toml` (your settings), the questions waiting for you and the ones you
answered, the record of every change with the prior copies that `undo` uses, logs, and a `secrets/` folder for private links.
It is a git repository you own. The secrets, prior copies and logs are kept out of git.

It is separate from your notes so that:

- your notes folder holds only your notes. The one exception is a small marker file, `.midstory-writer`, naming which home may
  change that folder, so two computers sharing a synced folder cannot both write;
- Midstory's jobs are never given the home to read. It holds your secrets and your settings;
- you can back up, move or delete the home without touching your notes.

## Removing Midstory

Your notes stay exactly as they are, with every change you approved. Take these steps in this order.

**1. Undo anything you want undone.** The prior copies of your notes live in the home, and they go when the home goes (step 3),
so do this first (see [safety](safety.md)).

**2. Stop the timers and the Lookout service.**

```
midstory schedule uninstall
```

This unloads the one-minute timer and the Lookout background service, deletes their files, and deletes the two small records
Midstory kept about them (`state/service.json` and `state/runtime-version` in the home). If the Mac app installed them and the app
was since moved to the Trash, `midstory doctor` says the services point at something that is gone; run
`midstory schedule uninstall` from any working copy of Midstory (installed with `uv tool install`, below) to clear them.

**3. Remove the home.**

```
rm -r ~/midstory-home
```

Use the folder you made with `midstory init`. It holds your settings, the questions and answers, the history, the logs and the
`secrets/` folder. You can also delete the small `.midstory-writer` marker file from your notes folder.

**4. Remove the Claude Code plugin,** if you added it (see [the plugin](claude-code-plugin.md)):

```
claude plugin uninstall midstory@midstory
claude plugin marketplace remove midstory
```

**5. Remove the program.**

```
uv tool uninstall midstory
```

(or `pipx uninstall midstory`). If you used the Mac app, drag it to the Trash after step 2.

**If you used the Mac app,** do these in this order, because the app's timers keep starting and failing once the app is gone:

1. In the app's menu bar item, choose **Remove background services**. (This runs `schedule uninstall`; it is step 2 above.)
2. Open Keychain Access, search for `midstory.lookout`, and delete the items (the app's own and "…#window"). Or run
   `midstory lookout devices` and `midstory lookout forget <id>` for the "Midstory Mac app" and "Midstory window" devices, so the
   secrets in the keychain stop working.
3. Delete the speech-to-text folder if you made one: `~/Library/Application Support/Midstory/`.
4. If you chose **Install the midstory command**, delete `~/.local/bin/midstory`, but only if it is a link into `Midstory.app`
   (`ls -l ~/.local/bin/midstory`); if `uv` made it, leave it.
5. Quit the app and drag `Midstory.app` to the Trash. Then do steps 3 to 5 above for the home and the Claude Code plugin.

If you already trashed the app, run `midstory schedule uninstall` from a command-line install; `midstory doctor` tells you when
the services point at an app that is gone.

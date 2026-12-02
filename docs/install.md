# Install

## What you need

- A Mac or a Linux computer.
- Python 3.10 or newer.
- git. Midstory keeps a history of its changes in your home folder with git. It still works without git, but keeps no history.
- [Claude Code](https://claude.com/claude-code), installed and signed in. Run `claude` once in a terminal to sign in.

## Install

Midstory is not published to a package index yet, so install it from a clone of the repository. With
[uv](https://docs.astral.sh/uv/):

```
git clone <the repository address> midstory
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

`init` also asks you to allow each built-in module. Nothing runs until you answer. See [your first hour](first-hour.md).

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

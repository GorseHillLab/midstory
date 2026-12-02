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

## What the home holds, and why it is separate

The home holds Midstory's own working files: `config.toml` (your settings), the questions waiting for you and the ones you
answered, the record of every change with the prior copies that `undo` uses, logs, and a `secrets/` folder for private links.
It is a git repository you own. The secrets, prior copies and logs are kept out of git.

It is separate from your notes so that:

- your notes folder holds only your notes. The one exception is a small marker file, `.midstory-writer`, naming which home may
  change that folder, so two computers sharing a synced folder cannot both write;
- Midstory's jobs are never given the home to read. It holds your secrets and your settings;
- you can back up, move or delete the home without touching your notes.

## Uninstall

Stop the timers, then remove the home. Your notes stay as they are, with every change you approved.

```
midstory schedule uninstall
rm -r ~/midstory-home
```

If you want to undo any changes, do that first: the prior copies live in the home (see [safety](safety.md)). You can delete
the `.midstory-writer` marker file from your notes folder too. Then remove the program:

```
uv tool uninstall midstory
```

(or `pipx uninstall midstory`).

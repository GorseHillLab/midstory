# Every command

This page lists every `midstory` command, grouped by what you are trying to do. Each line says what the command does, and
links to the guide that explains it in depth. For the exact flags of any command, add `--help` to it, for example
`midstory lookout pair --help`. `midstory --help` lists the commands.

Every command takes `--home FOLDER`, which names the home folder. Without it, Midstory uses `$MIDSTORY_HOME`, and if that is
not set, `~/midstory-home`. The rest of this page leaves `--home` out.

A command with an "action" is a group: run it with an action (for example `midstory schedule show`). Some groups also do
something on their own, and say so.

## Getting started

Follow [your first hour](first-hour.md) to do these in order. [Install](install.md) comes first.

| Command | What it does |
| --- | --- |
| `midstory init HOME_FOLDER` | Makes a home folder with config, state, asks and logs. `--vault FOLDER` uses an existing folder of Markdown notes. `--managed` makes a new notes folder inside the home. `--zone NAME` sets the time zone (for example `Europe/London`); the default is this computer's. |
| `midstory setup` | Sets Midstory up from your browser: you pick your notes folder, then go on in the Lookout. `--port N` picks the port for the setup page. `--app` is for the Mac app: it opens no browser and prints one line of JSON with the setup link and port. |
| `midstory doctor` | Checks that the home, the notes folder and Claude Code are in place, one line per check. `--live` also makes one tiny real call to prove your Claude sign-in works. |
| `midstory demo` | Runs the demo notes folder through the kernel, so you can see how it works on invented notes. `--yes` applies the changes without asking. `--keep` keeps the demo folder afterwards. |
| `midstory privacy` | Shows what data may leave this computer, and to which models. See [privacy](privacy.md). |

## Daily use

You will mostly answer decisions in the Lookout, but each of these also works from a terminal.

| Command | What it does |
| --- | --- |
| `midstory status` | Shows job state, recent runs and failures. |
| `midstory run JOB` | Runs one job now. `JOB` is `module.job`, for example `meeting-notes.daily`. `--dry-run` shows the changes it would make and changes nothing. `--recorded` uses a recorded answer instead of Claude. See [your first hour](first-hour.md) and [writing a module](writing-a-module.md). |
| `midstory undo [RUN_ID]` | Undoes the changes of one run. With no id, it undoes the newest run that is not undone yet. `--force` undoes it even if your notes changed since. See [safety](safety.md). |
| `midstory ask` | Lists open asks, the decisions waiting for you. With an action, it works on one. See [safety](safety.md). |
| `midstory ask show ID` | Shows one ask in full, with the changes it would make. |
| `midstory ask answer ID OPTION` | Answers an ask. `--text TEXT` adds your own words. When a yes files changes, it prints the `midstory undo` command for them. |
| `midstory ask dismiss ID` | Dismisses an information card. |
| `midstory ask live JOB` | Asks to let a job file its changes without asking you. It raises a question; nothing changes until you answer it. |
| `midstory ask confirm JOB` | Asks to have a job ask you before each change. |
| `midstory ask shadow JOB` | Asks to move a job back to shadow, where it proposes and changes nothing. |
| `midstory today` | Prints help for the `today` actions. |
| `midstory today add TEXT` | Adds one line to today's daily note, through the guarded writer, so it can be undone. Put `--` before text that starts with a dash. |
| `midstory today where` | Prints the notes folder and today's note path. |
| `midstory note` | Prints help for the `note` actions. See [notes on items](notes-on-items.md). |
| `midstory note items` | Lists today's lines and their ids. |
| `midstory note detail ITEM TEXT` | Adds `TEXT` as a sub-line under the line now. It can be undone. |
| `midstory note reword ITEM TEXT` | Asks for the line to be reworded. You approve the change first. |
| `midstory plugin` | Prints help for the `plugin` actions. See [the Claude Code plugin](claude-code-plugin.md). |
| `midstory plugin path` | Prints the plugin folder and the commands that add it to Claude Code. |
| `midstory plugin session-start` | Tells Claude Code what it should know when a session opens. Quiet unless it matters. The plugin calls it; you rarely do. |

## Timers

The timers run Midstory for you, once a minute, so nothing needs to stay open. See step 7 of
[your first hour](first-hour.md).

| Command | What it does |
| --- | --- |
| `midstory schedule install` | Installs the one-minute timer and the Lookout background service. `--no-lookout` installs only the timer. `--take-over` replaces timers that the Mac app (or another install) set up for this home. `--dry-run` prints the files and commands it would use and changes nothing. |
| `midstory schedule uninstall` | Removes the timer and the Lookout service (on cron, only the timer). |
| `midstory schedule restart` | Restarts the timer and the Lookout service. Use it after an update. |
| `midstory schedule check` | Checks that the timer is installed and current. `--plain` says what is wrong in plain words, with no file paths (the Mac app's warning line uses it). |
| `midstory schedule show` | Lists each job, its schedule and its next time. |
| `midstory tick` | Runs what is due now: syncs your sources and runs the jobs that are due. The timer calls it every minute; you can run it by hand. |

## Sources

Sources bring your calendar and your meetings in. See steps 5 and 6 of [your first hour](first-hour.md), and
[privacy](privacy.md) for what each one sends where.

| Command | What it does |
| --- | --- |
| `midstory calendar` | Prints help for the `calendar` actions. |
| `midstory calendar add` | Adds a private calendar link. It reads the link from standard input. |
| `midstory calendar refresh` | Fetches the calendar now. The timers do it every half hour. |
| `midstory calendar remove` | Forgets every saved calendar link. |
| `midstory transcripts` | Prints help for the `transcripts` actions. |
| `midstory transcripts folder PATH` | Sets the folder your transcription app saves transcripts in. `--app NAME` says which app wrote the files (the default is `generic`; `lokalbot` for LokalBot's meeting notes, the app we recommend). |
| `midstory transcripts sync` | Copies new transcripts in now. Your original files are only read. |
| `midstory transcripts audio PATH` | Sets a folder where you drop audio recordings, to be transcribed on this computer. |
| `midstory transcripts audio-run` | Transcribes the recordings in the audio folder now. If no speech-to-text program can be used, or the program fails on every file, it says why and exits 1. If another run is already going, it does nothing and exits 0. |
| `midstory transcripts wispr` | Prints help for the Wispr Flow actions below. How it works is in [the Wispr Flow design note](design/wispr-flow-source.md). |
| `midstory transcripts wispr setup` | Adds Wispr Flow's connection to Claude Code for this home and signs you in. |
| `midstory transcripts wispr login` | Signs in to Wispr Flow again, when the sign-in has expired. |
| `midstory transcripts wispr sync` | Fetches your Wispr Flow meetings now. `--since DATE` also fetches older ones, back to that date (at most 30 days). |
| `midstory transcripts wispr status` | Says what was fetched, and what the sign-in looks like. |
| `midstory transcripts wispr off` | Stops fetching from Wispr Flow and keeps what was fetched. `--sign-out` also signs out and removes the connection from Claude Code. |

## Phone and Lookout

The Lookout is the page where your decisions wait. See [the Lookout on your desktop](lookout-on-your-desktop.md) and
[the Lookout on your phone](lookout-on-your-phone.md).

| Command | What it does |
| --- | --- |
| `midstory lookout` | Starts the Lookout in this terminal and prints its address. Only paired devices can use it. `--host ADDRESS` and `--port N` choose where it listens (the defaults come from `[lookout]` in `config.toml`, else `127.0.0.1` and `8765`). `--allow-host NAME` adds a host name it may answer to; you can repeat it. Normally the background service from `schedule install` does this for you. |
| `midstory lookout tailscale` | New in 0.1.4. Puts the Lookout on your Tailscale network for your phone: runs `tailscale serve` for the Lookout's port (never `funnel`), adds your `.ts.net` name to `allowed_hosts` in `config.toml` and restarts the Lookout service if there is one. It stops with a plain sentence at the first thing that isn't right, and changes no other serve setup. `--dry-run` shows what it would do and changes nothing; `--json` prints `{"status", "message", "host", "base", "link"}` for apps. |
| `midstory lookout pair` | Prints a fresh one-time link to pair another device. `--allow-host NAME` is your Tailscale host name. For apps: `--json` prints the link and code as JSON, `--kind browser\|app` says what the code pairs, `--ttl SECONDS` sets how long it lives (at most 600), and `--revoke CODE` makes an unused code stop working. |
| `midstory lookout open` | Opens a fresh pairing link in your browser, so you can use the Lookout as a desktop app. |
| `midstory lookout devices` | Lists paired devices. `--json` prints the records as JSON; it never shows a token. |
| `midstory lookout forget ID` | Unpairs a device. The id is the one `midstory lookout devices` shows. |
| `midstory notify` | Shows whether private notifications are on, and whether a ntfy topic is saved. |
| `midstory notify set` | Saves the ntfy topic address. It reads it from standard input. |
| `midstory notify remove` | Forgets the saved ntfy topic address. |
| `midstory voice` | Prints help for the voice note actions. Voice notes come from a paired app and are turned on in `config.toml`; see [privacy](privacy.md). |
| `midstory voice process` | Transcribes and applies the waiting voice notes now. |
| `midstory voice list` | Lists the voice notes and their states. |
| `midstory voice show ID` | Shows one voice note's state and transcript. |
| `midstory voice retry ID` | Tries a failed voice note again. |
| `midstory voice to-today ID` | Adds a held voice note to today's daily note instead. |
| `midstory voice discard ID` | Drops a held voice note. |

## Troubleshooting

| Command | What it does |
| --- | --- |
| `midstory doctor` | The first thing to run when something is wrong. See "Getting started" above. |
| `midstory status` | Shows job state, recent runs and failures. |
| `midstory undo` | Undoes the newest run you do not want. See "Daily use" above. |
| `midstory report` | Writes one plain-text problem report with no notes, names, links, addresses or paths in it, safe to send. `--out FILE` says where to write it; the default is the home's logs folder. See [testing Midstory](testing-midstory.md). |
| `midstory dev` | Prints help for the dev mode actions. Dev mode lets the build read what a hands-on tester's screens show. It is on with `MIDSTORY_DEV=1`, for an unsigned Mac app build, or with `defaults write org.midstory.Midstory devMode -bool YES`. |
| `midstory dev log` | Prints `app.log`, `ui.log`, `lookout.log` and `tick.log` together, in time order. `--follow` (or `-f`) keeps running and prints new lines. `--since TIME` shows only the last `TIME` (`90s`, `10m`, `2h`, `1d`). |
| `midstory dev status` | Says whether dev mode is on, and why. |
| `midstory --version` | Prints the version. |

# The Lookout on your desktop

The Lookout can run as an app on your computer: it is always running in the background, and your browser gives it its own
window and a Dock or launcher icon. Nothing extra is installed. It is the same Lookout your phone uses, so the same
[rules about who can open it](lookout-on-your-phone.md) apply: only paired devices see anything, and it listens on this
computer only (`127.0.0.1`) unless you change that.

## The no-terminal path

After you install Midstory, the terminal is needed once more, for one command. Everything else is done in the Lookout.

```
midstory setup
```

Your browser opens a setup page on this computer (`127.0.0.1`, a port picked for you). Press **Start setting up**: the link
works once and for 10 minutes, and only on this computer.

<img src="images/desktop-setup-start.png" alt="The first-run setup page on a computer with no Midstory home yet: a title tab reading Set up Midstory, a sentence saying Midstory will make its own folder, and a Start setting up button" width="600">

Then choose your notes folder (Midstory lists the Obsidian
folders and `~/Notes` and `~/Documents/Notes` it finds, you can type a path, or have it make a new notes folder), check the time zone, and press
**Set up Midstory**. Midstory makes its home exactly as `midstory init` does, pairs this browser, and carries on as the
Lookout on the **Setup** page. Scroll down it to **Install the timers and the Lookout service**:

<img src="images/desktop-setup.png" alt="The Setup page scrolled down: the Timers and the Lookout service card with the Install the timers and the Lookout service button, then Connect your data and Try it, with the four buttons down the left" width="600">

On **Today**, a checklist line (`- [ ] ...`) in your Commitments or your daily note is a checkbox: tick it to mark the line done in
the note, tick it again to mark it not done. A done line stays where it is, ticked and struck through; it is never moved or hidden.
Every tick is your own change and shows in **Changes** with an Undo button.

This is the Lookout's Waiting page in a wide window:

<img src="images/desktop-lookout.png" alt="The Lookout's Waiting page in a wide window: four buttons down the left, the list of waiting decisions, a card asking whether to file seven changes with File them and Not these buttons, and the small owl" width="600">

From then on, use the four buttons: **Waiting**, **Today**, **Changes** and **More** (F1 to F4 on a keyboard). The pages
that did not fit on a button are listed on **More** (a **Voice notes** page joins them while voice notes are on):

- **Setup** shows what `midstory doctor` shows, with a button where one helps: install the timers and the Lookout service, try the
  demo (invented notes in a temporary folder, no model call), or check your Claude sign-in (the button **Check the Claude sign-in
  (makes one call)**: one tiny real call, only when you press it). **Theme** is at the top.
- **Sources** is where you add a private calendar link (you paste it once and it is never shown again; the page says only
  "2 calendar links saved, last refreshed 06:10" and has **Remove all**), choose the transcripts folder and the app that wrote
  it (LokalBot is listed first, marked as recommended, then any app; see
  [the first hour](first-hour.md#6-choose-where-meeting-transcripts-come-from)), choose the audio drop folder, turn voice notes
  on or off, and save your ntfy topic (also never shown again). Audio recordings need a speech-to-text program, and
  `whisper-cli` also needs a speech model file: the steps are in [the first hour](first-hour.md) (under "No transcription app?").
  ntfy is a free app that shows Midstory's alerts on your phone; the steps are in [the phone guide](lookout-on-your-phone.md)
  (step 5). Voice notes add what you say to your Commitments note and today's daily note; jobs that read those notes wait until
  you allow voice notes on the Privacy page, and turning voice notes off later does not undo that, because what you said stays
  in your notes.
- **Privacy** shows what each job reads and lets you choose, for each kind of data, where it may go. If you later edit
  `config.toml` for that kind, the file wins, and the page says so.
- **Jobs** shows each job's state, schedule, next run and last result. **Ask before each change**, **Let it file changes**
  and **Back to shadow** do not change a job: each raises a question on the **Waiting** page, and the job moves only when you
  answer yes there. Each job shows only the buttons for the states it is not in, in one row, and says its schedule the way a
  person would ("Runs Mondays at 8:00. Next: Monday 7 December at 8:00."). This is the same question `midstory ask confirm`, `live` and `shadow` raise.

**Changes are made from this computer only.** The Setup, Sources, Privacy and Jobs pages change things only for a request
that comes from this computer, through `127.0.0.1` or `localhost`. Open the same pages from your phone, or through Tailscale,
and they are read-only and say "Change this on your computer". You can still answer questions from your phone.

**The look.** The Lookout looks like a pocket organizer: a small screen with a title tab (the page's name, and the time),
then four round buttons. On a phone they run along the bottom; in a window wider than about 900 pixels they run down the left
and **Waiting** shows two panes, the list of waiting questions beside the open one. One thin line under the title tab reads
"Timer · Lookout · Claude" while all is well. When something needs a look, that part turns into a dark block that says what is
wrong ("Timer failing", "Claude not found", "Claude signed out", "Claude at its limit"); a state Midstory can't tell cheaply
shows as "--". While a question blocks a job, a block says "A job is waiting on you". Questions that wait are counted on the
**Waiting** button and its tab. **Waiting**
shows one question at a time: use **Prev** and **Next**, or PageUp and PageDown, and the suggested answer is the filled button.
The owl sleeps when nothing waits. A change shows as a bold **+** for what is added and a **−** with the text struck through for
what is removed.

**Themes.** Open **Setup** (from More), find **Theme** near the top, choose one and press Save. There are five colour themes
(Classic, Backlight, Paper, Night and Amber), and **Match the system**, which follows your computer's light and dark mode: pale
Classic by day, dark Night after dark. The page changes the moment you choose, but only Save keeps it; after choosing one, the
arrow keys step through the rest. One theme is used on every page and every device. A phone that is paired can change the theme
too, even though the rest of Setup is read-only there.

The window you are looking at right after `midstory setup` runs inside that terminal, on a port picked for it. Press **Install the
timers and the Lookout service** on the Setup page and the Lookout then keeps running without the terminal, on its usual port
(8765 unless you set another). Run `midstory lookout open` once to open it there, then you can close the terminal.

If `midstory lookout open` finds no home, it starts `midstory setup` for you. If you already have a home, `midstory setup`
opens the Lookout instead.

## The terminal path

1. **Keep the Lookout running.** Run this once:

   ```
   midstory schedule install
   ```

   It installs the one-minute timer and a Lookout service. On a Mac the service starts when you log in and starts again if it
   stops; on Linux it is a systemd user service that restarts if it fails. Its log is `logs/lookout.log` in your Midstory home.
   If your computer uses cron instead of launchd or systemd, there is no background service: `schedule install` says so, and
   you start the Lookout yourself with `midstory lookout`. To install only the timer, add `--no-lookout`.

2. **Open it and pair this browser.**

   ```
   midstory lookout open
   ```

   Your default browser opens a pairing page. Press **Pair this device**. The link works once and for 10 minutes; run the
   command again for a new one. If the Lookout isn't running, the command tells you how to start it.

3. **Install it as an app.** Do this in the browser you just paired.
   - **Safari on a Mac** (macOS 14 or newer): File, then **Add to Dock**.
   - **Chrome or Edge**: click the install icon at the right end of the address bar, or open the menu and choose
     **Cast, save and share**, then **Install page as app** (in Edge: Apps, then **Install this site as an app**).
   - **Linux**: Chrome or Chromium, the same way as Chrome above.

   The app opens in its own window with the four buttons (Waiting, Today, Changes and More) down the left. If it shows "This device isn't paired",
   pair again with `midstory lookout open`: the app uses the same browser's pairing.

## The Mac app

On a Mac with Apple silicon (macOS 14 or newer) there is also a real app, `Midstory.app`. Midstory 0.1.5 is signed with a
Developer ID and notarized by Apple. It is an early preview, `Midstory-0.1.5.zip` on the Releases page of the Midstory
repository on GitHub (see [the Mac app in the install guide](install.md#the-mac-app)). From 0.1.5 the app updates itself
(**Check for Updates…**); 0.1.4 and earlier need the 0.1.5 zip installed by hand once. [The apps guide](apps.md) covers its
window and menus. The app shows the same Lookout pages in its own window, and adds the parts a web page can't:

- **It offers to move itself to Applications.** If the app runs from anywhere else (Downloads, a disk image), it asks whether
  to copy itself to `/Applications` (or `~/Applications` if you can't write there), and opens the copy. It never moves
  without your yes. From a disk image or a temporary folder it can't set up the background services, so it keeps asking
  until it is in Applications.
- **You choose the home.** The first time it opens, the app asks you to **Make a new home…** (a folder panel that suggests
  the name `midstory-home`) or **Choose an existing home…** (a folder that has a `config.toml`). It remembers the choice and
  never picks a folder for you. `--home <folder>` on the command line wins and is not remembered.
- **First run without a terminal.** If there is no Midstory home yet, the window shows the setup page. When you finish, press
  **Install the timers and the Lookout service** on the Setup page, or **Install background services** in the window if the
  home already exists.
- **A Devices window** (**Devices…** in the app's menu). It lists every paired device with its kind, platform and when it was
  last seen, and a **Forget** button that first asks, naming the device. The app's own two devices (its own login and its
  window's login) are marked and can't be forgotten from here.
- **A menu bar item** with the number of questions waiting and a one-line status. It checks about once a minute and when the Mac
  wakes.
- **Notifications on the Mac** for a new question that blocks a job, or a status alert. They say only how many are waiting,
  never a title or a note's text, and clicking one opens the app. Nothing is answered from a notification.
- **A QR code for your phone** (**Pair a phone…** in the window). It lives two minutes, works once, and is cancelled the moment
  you close it. It needs a Tailscale name in the Lookout's allowed hosts; without one, the app says so instead of showing a code
  and offers **Set up Tailscale for my phone** there (see [apps](apps.md#pairing-the-iphone-with-your-mac)).
  When a phone pairs while the code is showing, the view says "A device just paired: <its name>" and closes.
- **The `midstory` command.** The menu item **Install the midstory command** links `~/.local/bin/midstory` to the one inside the
  app. It will not replace a `midstory` it didn't make (for example the one `uv tool install` made); it tells you what is there.
- **Remove background services.** The menu item runs `midstory schedule uninstall`. Do this before you put the app in the Trash.

How it keeps your secrets apart: the app pairs itself twice. One device (an `app` device) is for the app's own calls to the
Lookout, and its secret never goes near a web page. A second device, named "Midstory window", is the window's own browser
login, and only that one is put in the window, as the usual `HttpOnly` cookie, in a data store that forgets everything when the
app closes. Before the app gives the window its cookie, it makes the Lookout prove it knows the app's secret. The window may load
only the Lookout's exact address (`http://127.0.0.1:<port>`); any other address, even another port on this Mac, opens in your
default browser instead.

The app keeps its secrets in the system keychain (the login keychain, never synced). Which devices are paired is the same list
as for browsers: `midstory lookout devices`, and `midstory lookout forget <id>` unpairs one at once.

## Removing it

- Remove the app the way you remove any app from that browser: in Safari, right-click its Dock icon and choose
  **Remove from Dock**; in Chrome or Edge, open the app, then use the menu in its window and choose **Uninstall**.
- Stop the background service with `midstory schedule uninstall` (this removes the timer too), or press **Remove the timers and the Lookout service** on the Setup page. If you do that from the app, the app stops answering; start it again with `midstory lookout open`.
- Forget a paired browser with `midstory lookout devices`, then `midstory lookout forget <id>`.

## A limit of 127.0.0.1

Browsers share cookies between ports on the same host name, so on `http://127.0.0.1` the Lookout's cookie is also sent to any other
local web service you open there, and a page on another local port could overwrite it (you would pair again). Through Tailscale over
https the cookie is marked `Secure`; on plain `127.0.0.1` it can't be.

The same goes for the setup cookie. On a computer you share with other people, a program another user runs on a different local port
could receive your device cookie if your browser visits it, so don't open other people's local pages in the browser you paired,
and on a shared computer pair only after you've checked that no one else is logged in. The one-time setup and pairing links are
never put on a command line, so other users can't read them from the process list.

## If something does not work

Every command named here is also on [the commands page](commands.md).

- `midstory doctor` says whether the service is installed and running; `midstory schedule check` does the same.
- A different port: the service uses `[lookout]` `host` and `port` in `config.toml`. After changing them, run
  `midstory schedule install` again so the service restarts with them.
- No install option in the browser: you must be paired first, because the app's description and icons are only sent to
  paired browsers. Pair, then reload the page.

# The Mac, iPhone and Watch apps

Midstory has three native apps. None of them replaces the program on your Mac: they are a friendlier way to reach it.

- **The Mac app** runs Midstory for you and shows [the Lookout](lookout-on-your-desktop.md) in its own window, with a count of
  waiting questions in the menu bar.
- **The iPhone app** is the other way into the Lookout from your phone, next to the Lookout in the phone's browser (see
  [the Lookout on your phone](lookout-on-your-phone.md)). You answer questions, add notes and record voice notes.
- **The Watch app** records a short voice note about one thing, and hands it to the iPhone app.

All three talk to Midstory on your own Mac. Midstory has no server of its own.

## What isn't available yet

- **No App Store.** There is no listing for any of the apps.
- **The Mac app is an early preview.** The newest release is Midstory 0.1.5, signed with a Developer ID and notarized by Apple,
  for Apple-silicon Macs on macOS 14 or newer. It is `Midstory-0.1.5.zip` on the Releases page of the Midstory repository on
  GitHub. Nothing is on a package index.
- **The iPhone and Watch apps are not available to testers yet.** Only the maintainer can install them today: the iPhone app is
  not a release, but built for a particular phone. The Watch app is inside it. On a phone, testers use the Lookout in the
  phone's browser.
- **Updates come through the app from 0.1.5.** **Check for Updates…** offers each new version and installs it when you say
  yes; the background services move to the new version by themselves. 0.1.4 and earlier have no feed: install 0.1.5 by hand
  once (quit, drag it into Applications, **Replace**). The first time a version that updates opens, it says nothing about
  updates; the second time, it asks "Check for updates automatically?". **Check Automatically** looks about once a day.
  **0.1.5 can't find later versions:** the address it checks stopped working when the project's repositories moved. If you
  have 0.1.5, install the next version by hand once, the same way; from then on it updates itself again.
- **The iPhone and Watch apps do not update themselves.**

## The Mac app

### What you need

A Mac with Apple silicon, macOS 14 or newer, and [Claude Code](https://claude.com/claude-code) installed and signed in (the jobs
run through it). If the app can't find the `claude` command it says so in a banner, and you can carry on with setup.

### First launch

1. **Open it from the zip.** Unzip `Midstory-0.1.5.zip` and open Midstory.
2. **It offers to move itself to Applications.** If the app is somewhere else, it asks: **Move to Applications**, **Not now** or
   **Don't ask again**. Nothing moves unless you say yes. Moving copies the app, puts the old copy in the Trash and opens the new
   one. If the app is running from a temporary place (for example straight out of a download, before you moved it), it can't set
   up its background services from there; **Not now** then leaves it blocked with the message "Move Midstory to Applications".
3. **It asks where Midstory's home goes.** The home is a folder for Midstory's settings, records and undo history. It is not your
   notes folder. Choose **Make a new home…** or **Choose an existing home…** (a folder that already has `config.toml` in it). The
   folder panel suggests `~/midstory-home`, and the app remembers your choice. If the folder is gone the next time, it asks again.
4. **It asks to show notifications.** macOS asks whether Midstory may send you alerts and sounds. Say no and the menu bar count
   still works.
5. **Setup.** With a new home, the window shows the setup page (the same one `midstory setup` opens): pick your notes folder and
   carry on. With a home that already exists, the window opens the Lookout.
6. **Install the background services.** They keep the timer and the Lookout running when the window is closed. If they aren't
   running, the window says so and offers **Install background services** (and **Check again**). It is the same step as the
   Setup tab's button. If the command line already owns this home's services, the app asks before it takes them over. Just after
   an install (or when a new copy of the app first opens) the Lookout takes a few seconds to start; the window waits for it.

### The window

The window is the Lookout, the same pages you see in a browser (see [the Lookout on your desktop](lookout-on-your-desktop.md)).
If the background services need a fix, a banner says so with an **Open Setup** button. The toolbar has one button, **Pair a phone…**, which works once the Lookout is showing.

<img src="images/mac-app.png" alt="The Midstory Mac app's window in its dark colours: the Waiting page with two waiting questions, a card asking whether to file seven changes from meeting notes with File them and Not these buttons, and Pair a phone at the top right" width="600">

The window can show these notices instead of the Lookout: "Starting…", the home question above, "Move Midstory to Applications",
"Midstory can't start", or the services question.

### The menus

The same four items are in the app's menu (the one under "Midstory" in the top bar) and in the menu bar item:

- **Check for Updates…** Looks for a new version (see above). Greyed out only in a build with no update feed (0.1.4 and earlier, or one you built yourself); hover over it to see why.
- **Devices…** Opens the Devices window: every paired device with its kind, platform and when it was last seen, a **Refresh**
  button, and **Forget** for each. Forgetting asks first and names the device. The app's own two logins are marked "This app's
  own" and can't be forgotten here.
- **Install the midstory command.** Links `~/.local/bin/midstory` to the program inside the app, so a new Terminal window
  runs `midstory`. It won't replace a `midstory` it didn't make, and tells you what is there instead.
- **Remove background services.** Asks first, then stops the one-minute timer and the Lookout service and removes their files. Your
  notes and your home stay.

The **menu bar item** is a tray icon, with the number of waiting questions beside it when there are any. Its menu has:

- A status line. With questions waiting it reads "3 waiting — " and then the status, and choosing it opens the window on the
  Waiting page. With none it is plain text ("All well", "Needs a look", "Can't reach the Lookout", and so on).
- Any note about the background services.
- **Open Midstory**.
- The four items above.
- **Quit Midstory** (Command-Q).

The count is checked about once a minute and when the Mac wakes. A notification appears when the number of questions that hold a
job up goes up, or when the status first says something needs a look. It says only how many are waiting ("2 questions are waiting
for you.") or "Midstory needs a look. Open the app." Clicking it opens the window. Nothing is answered from a notification.

## Pairing the iPhone with your Mac

The iPhone reaches your Mac over Tailscale, so before pairing:

- Tailscale is on the Mac and on the iPhone, signed in to the same account.
- `tailscale serve --bg 8765` (the Lookout's port) is running on the Mac, and its `.ts.net` name is in the Lookout's allowed
  hosts. Since 0.1.4 one step does both: **Set up Tailscale for my phone** in **Pair a phone…** (or
  `midstory lookout tailscale`). Step 3 of [the Lookout on your phone](lookout-on-your-phone.md) shows the steps by hand.

Then:

1. On the Mac, choose **Pair a phone…** in the window's toolbar. It shows a QR code. If the Lookout has no Tailscale name yet, it
   says "Your phone can't reach this Mac yet, so there is no code to show" and offers **Set up Tailscale for my phone**: press
   it and, when it is done, the code appears. If it stops, it says why in one sentence (for HTTPS not yet turned on for your
   tailnet, **Open Tailscale's page** takes you to Tailscale's own page).
2. On the iPhone, open Midstory and tap **Pair with your Mac**, then **Scan the QR code**. (If there is no camera, or camera access
   is off, paste the link instead: run `midstory lookout pair` on the Mac and send yourself the link.)
3. The phone shows the Mac's host name and its tailnet, and says to pair only with a code your own Mac is showing right now. It
   accepts only `.ts.net` names, but anyone can publish one on the internet, so that is not proof the Mac is yours: do not pair
   with a code or link someone else sent you. If the code is for a different tailnet than the one this phone was paired with
   (the part of the name before `.ts.net`), the phone asks a second time, naming both, and **Cancel** is the safe choice. It also
   checks that the server can prove it is your Lookout before it keeps anything.
4. The Mac says "A device just paired" with the phone's name, cancels the code and closes the view.

The code works once and runs out after 2 minutes ("That code ran out." then **Make a new one**). Closing the view cancels it too.
Pairing gives the phone its own token, kept in the iPhone's keychain on that phone only. Forget a phone on the Mac in the
**Devices…** window, or with `midstory lookout forget ID`.

You can also tap **Try the demo (no Mac needed)** on the first screen. It runs every screen on invented data and uses no
keychain, camera, microphone or network. It works like the paired app: Waiting shows one question at a time with its buttons
(Prev and Next move between them), a yes that changes a note moves to Changes and **Undo** there brings the question back, as in
the paired app (other answers are just recorded), Today has lines you can tick, and the four buttons along the bottom (Waiting, Today, Changes, More) move between the pages. Nothing leaves the
phone, and nothing is kept: **Settings, Reset the demo** (or a fresh launch) starts it over.

## The iPhone app

The Lookout's own screen, with no native tab bar. Its four buttons (Waiting, Today, Changes and More) are along the bottom, and
**Record** and **Settings** are the first two rows on **More**. It shows the same pages as the Lookout in the phone's browser; the app signs in to them
by itself each time it starts, so there is nothing to paste or press.

<img src="images/iphone-demo.png" alt="The Midstory iPhone app in its demo: a question about moving the Example Corp notes, with Do it and Not now buttons, Prev and Next, and the four buttons along the bottom" width="240">

(The iPhone app is not available to testers yet; this picture shows what it looks like.)

The app's own screens (pairing, Settings, the recorder's sheet and the welcome screen) and the Mac app's own windows use the
organizer look: a title tab, outlined cards, rounded buttons, in DotGothic16 and Atkinson Hyperlegible. The apps follow the
Lookout's theme: pick one in Setup, under Theme (see [the Lookout on your phone](lookout-on-your-phone.md)), and the apps pick it
up the next time they refresh. With "Match the system" they follow your device's light or dark mode. The Watch keeps the watch's
standard look.

### Answer decisions

On **Waiting**, use Prev and Next to find a question, then tap an option. A question that applies a change shows the difference
first, and "Do it" is off if the change can't be shown. A spoken reply to a question becomes a draft under it: nothing is answered
until you read it and press Send. Changes you approved can be undone from **Changes**.

### Add a note

**Record** (the first row on **More**) opens "Record a note". Under **What is it about?** pick one line (from your Commitments or
today's daily note) or one question. A note is always tied to the thing you picked; what you say never chooses anything.

- **Add a detail** puts one line under the line you picked, at once. You can undo it under Changes.
- **Reword it** (only for lines in your Commitments note) is kept as a request for the next Commitments run, which proposes the
  new line for you to approve.
- **Type it** and press **Send**, for a line. Typed notes go straight to your Mac.
- **Record a note** is for a voice note, up to 2 minutes. (See [safety](safety.md) for how a voice note is handled.)

**Voice notes are off by default.** Until you turn them on in your Midstory settings (`enabled = true` under `[voice]` in
`config.toml`, or the switch on the Setup page), your Mac answers a recording with "Voice notes are off on your Mac…" (its own
answer, not a pairing error). The phone shows that sentence and keeps the note. It does not send it again by itself (each try
would upload the whole recording), so once you have turned voice notes on, press **Try again now**.
Turning them on also adds a data kind to two folders; see [privacy](privacy.md).

A recording waits in the phone's outbox and uploads in the background, even when the app is closed. If your Mac is asleep or
Tailscale is off, it says "Waiting for your Mac (is Tailscale on? is your Mac awake?)" and tries again. Nothing is thrown away:
after 50 waiting notes it only warns you. **Try again now** in the outbox, or in
Settings, tries at once. A recording made before you paired with a different Mac is held, not sent, until you choose **Send to
this Mac** or **Delete**.

Under **Recent notes** each note says where it stands: "Your Mac is writing it down…", "Added. You can undo it under Changes.",
"Kept for the next Commitments run.", or "A draft reply is waiting on the question." A note that was **held** (the line changed
or was ticked since you tapped it) is never lost: choose **Add to today** or **Discard**.

### Settings

**Settings** is the second row on **More**. Whatever the pages show, press and hold the Midstory icon on the home screen and choose
**Settings**: it opens the same screen, so you can always reach **Forget this Mac on this phone**. Settings shows which Mac the phone is paired with, the notes waiting to go, **Pair again…** and
**Forget this Mac on this phone**. It also says how the badge works: the app checks in when iOS lets it, and posts a notice for a
new question that holds up a job. For prompt pushes use ntfy, as described in [the phone guide](lookout-on-your-phone.md). Under the buttons,
**Privacy policy** opens the project's [policy](iphone-app-privacy.md) in the phone's browser (it is there in the demo too).

## The Watch app

The Watch app records a voice note and nothing else. It does not answer questions, and it holds no token and no password.

1. Open Midstory on the watch. The list comes from your iPhone (at most 20 items: waiting questions first, then cards, then
   lines). If it is empty it says "Open Midstory on your iPhone to get your list." and shows **Try the demo**: a list of invented
   items, a recording that is a stand-in (no microphone) and a pretend phone that answers on a timer. Nothing is saved or sent.
   **Leave the demo** at the bottom of the list goes back.
2. Tap an item. Choose **Add detail**, or **Reword** (only on lines that can be reworded).
3. Tap **Record**. A countdown runs down from 2 minutes. Tap **Stop and keep** when you are done. A recording under half a second
   is dropped ("That was too short to keep.").
4. "Saved. It goes to your iPhone." The watch hands the recording to the iPhone app, and the iPhone sends it to your Mac, as
   above. The first time, allow the microphone in the Watch app on your iPhone.

Choose **Notes** at the bottom of the list to see each recording and how it is going: "Waiting on your watch", "Sent to your
phone", "On your phone, waiting for your Mac", "On your Mac", "Added on your Mac", "Kept for the next Commitments run", "A draft is
waiting on your phone", "Held: see your phone", "Failed: see your phone". Swipe a note to delete it. The Watch app never sends
anything to your Mac itself: the iPhone does that, so the iPhone has to be paired.

A reply you record about a question is only a draft; you read it and press Send on the iPhone.

## What stays on your devices, and what goes where

- **On your Mac:** your notes, Midstory's home, its history and undo, the Mac app's secrets (in the login keychain, never
  synced), and the transcripts of your voice notes. The Mac app's own window talks only to the Lookout on this Mac.
- **Between your iPhone and your Mac:** over your private Tailscale network, to the Lookout, which refuses to listen anywhere
  else. The phone keeps its token in its keychain, readable after the first unlock and never synced to other devices. The
  pages' sign-in works only while the app runs.
- **Voice notes:** the recording goes from the watch to the iPhone and from the iPhone to your Mac. It is turned into text **on
  your Mac**. The recording is never sent to Claude. The words are text a model may read later, so they have a data kind of their
  own; see [privacy](privacy.md). Recordings stay on the Mac for 7 days after a note is done, and the text for 30 days.
- **On the watch:** up to 20 short labels, and a recording until the iPhone has it. Not a token.
- **Notifications on the Mac** are local, made by the app, and carry only a count. Nothing goes through Apple's push service.
- **Links:** a web link in a note opens in Safari or your browser, not in the app. That site sees the visit.
- What leaves your Mac is what the jobs send to Claude, as [privacy](privacy.md) describes.

## Removing the apps

**The Mac app.**

1. Open the Mac app and choose **Remove background services** from its menu. Do this before you put the app in the Trash.
2. If you used **Install the midstory command**, delete the link it made: `rm ~/.local/bin/midstory`.
3. Quit Midstory and move it to the Trash.

Your notes stay as they are. The home folder stays too, with its history and undo copies; to remove it as well, follow "Removing
Midstory" in [install](install.md). If the app was already in the Trash, `midstory schedule uninstall` run from any copy of
Midstory clears the services.

**The iPhone and Watch apps.**

1. In the iPhone app, open **Settings** (on **More**) and choose **Forget this Mac on this phone**. This deletes the phone's
   token. Then, on the Mac, open **Devices…** and forget the phone there, or run `midstory lookout forget ID`.
2. Delete the app from the iPhone like any other. The Watch app is inside it.

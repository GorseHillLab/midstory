# Hands-on checks for the native apps

These checks need a person at a real device. The simulator and the tests can't do them. Part 1 (the Mac app) needs no Apple
account. Parts 2 and 3 need the Apple developer account, a real iPhone and a real Apple Watch.

How to use this guide:
- Do the checks in order within a part. Fill in each **Write down** line as you go.
- Afterwards copy the results into `docs/design/native-apps.md`: section 3 for the phone and the watch, section 1 for the Mac.
  That file is public: leave out step 11's values (the remembered home path), and replace every device, phone and host name with an
  invented one first.
- **[SAFETY]** marks a check about something that must never go wrong (a leaked token, a lost note, a change to the wrong
  home). If one fails, stop and report it before going on.
- Anything you share uses invented data only: "Pat Example", `<your-mac>.<your-tailnet>.ts.net`. Don't paste real host names, tokens
  or pairing links into a report.

---

## Part 1: the Mac app (can be done now, no developer account)

### Safety rules for the whole part

- **Always use a temporary home.** The app's old default home was `~/midstory-home`, which may be your real one. Never
  double-click the app while testing, and never open it with no `--home` until step 11.
- `--home <folder>` applies to that launch only; the app doesn't remember it.
- Steps 11 to 13 test the first-launch questions and change the app's remembered choice. Step 14 puts it back.
- Build in the main checkout, because its `apps/apple/build/runtime` already exists.
- Clean up at the end (step 15). The keychain items and the background services are outside the temporary folder.

### Dev mode: the build reads what you see

A build from this checkout is unsigned (ad hoc), so the Mac app starts in **dev mode** (also on with `MIDSTORY_DEV=1`, or
`defaults write org.midstory.Midstory devMode -bool YES`; a signed release build has it off unless turned on). In dev mode:
- the app writes every alert, sheet and confirmation (its title, text and the button you chose), every banner or problem bar
  the window shows, the menu bar's count and which items are enabled, each notification it posts and whether macOS allowed
  it, the move-to-Applications decision, keychain results (success or the OSStatus code) and the steps of installing and
  removing the services to `<home>/logs/app.log` (and, always, to the system log under the subsystem
  `org.midstory.Midstory`);
- the pages write each problem banner and each action with its result to `<home>/logs/ui.log`;
- the services the app installs carry `MIDSTORY_DEV=1`, so they log the same way.

**So you need not write down prompts and banners: the build reads `midstory dev log`**, which prints `app.log`, `ui.log`,
`lookout.log` and `tick.log` together in time order, each line marked with its source (`--since 10m` for the last ten
minutes, `--follow` to watch). `midstory dev status` says whether dev mode is on and why. Keep the **Write down** lines only for
what a log can't know: did a click open the window, did a prompt look right, how a screen looked, how long you waited.
Nothing secret is in these logs: tokens, pairing links and codes, keychain secrets, and note, transcript and spoken text
are never written. Tell the build when you start a step ("step 5 now") so it can find the lines.

### Setup

```
cd <the main checkout>
TMP="$(mktemp -d)"
echo "$TMP"
```

Keep this terminal open: every step uses `$TMP`. If you open a new one, set `TMP` again to the same folder.

`mktemp -d` gives a folder under `/var/folders/...`, and macOS reaches `/tmp` and `/var` through a symlink. That is fine now:
the app and the services compare the real path, so a home reached through a symlink no longer causes a false "unit file is
different" banner (this showed up in the 12-02 check).

Opened with `--home`, the app never offers to move itself to Applications, and never moves a copy that sits in a `build` or
`DerivedData` folder. The move question belongs to step 11 only.

The maintainer's view after the first check: the window needs a design pass (layout, wording, the first-run look). That is
separate work, so note what looks wrong, but don't count it as a failed check.

### 1. Build

The runtime (the bundled Python) is built already. Build it again only when `apps/apple/scripts/runtime.pin` has a new pin
(a new Python), or when `apps/apple/build/runtime` is gone. It downloads one pinned archive; add `--from FILE` to work offline,
and delete the old `apps/apple/build/runtime` folder first (the script wants an empty or missing folder). The Midstory code in
it does not matter: every app build replaces it (below).

```
apps/apple/scripts/build-runtime.sh
apps/apple/scripts/build-mac.sh
```

`build-mac.sh` builds the app, copies the runtime in, **builds this checkout's own `midstory` wheel (`uv build --wheel`) and
installs it into the app's copy of the runtime** (only the `midstory` package and its dist-info are replaced; `apps/apple/build/runtime`
itself is never touched), signs the app ad hoc and checks the runtime inside. It writes the commit (with `-dirty` if anything is
uncommitted) and a hash of the installed package to `Contents/Resources/midstory-build.json`, and it fails if the installed
package does not match this tree. So the app you test always runs the Python of the commit you built from, however old the shared
runtime is. (In 12-02's check an app ran Python five hours older than main.)

Should happen: both finish with no error, the build prints "The installed package matches this tree (<commit>)", and
`apps/apple/build/Midstory.app` exists.
Write down: any warning ___

### 2. A command that uses the app's own runtime

```
MS="$PWD/apps/apple/build/Midstory.app/Contents/Resources/midstory"
"$MS" --version
```

Should happen: it prints a version.
Write down: the version ___

### 3. First launch, with a temporary home

```
open -n apps/apple/build/Midstory.app --args --home "$TMP/home"
```

Open the app by this path: LaunchServices may also know a stale copy elsewhere.

Should happen: the window shows the Midstory setup page. Pick a new notes folder inside `$TMP` and finish setup.
Write down: each macOS prompt that appeared (which, and when) ___ (dev mode: the build reads the app's own alerts from the log; write down only macOS's own prompts)

### 4. A busy port

If something already uses port 8765 (the Lookout's default), edit `$TMP/home/config.toml` before the next step and add:

```
[lookout]
port = 8791
```

Write down: was 8765 free? ___

### 5. Install the services, and the keychain [SAFETY]

On the Setup tab press **Install the timers and the Lookout service**.

Should happen, within a few seconds: the window switches to the Lookout and the menu bar icon appears. A keychain prompt
appears: answer **Allow**. This check also answers which keychain works for the token on an unsigned build.
Write down: each macOS prompt that appeared, in its own words ___; did the keychain prompt come once, or again on a later launch? ___ (dev mode: the keychain result and the app's own alerts are in `midstory dev log`)

Then:

```
"$MS" lookout devices --home "$TMP/home"
```

and in Keychain Access search `midstory.lookout`.
Should happen: two keychain items (the app's, and the one ending `#window`); `devices` lists "Midstory Mac app" and "Midstory
window"; no token appears in the output.
Write down: which keychain holds them (login or another) ___

### 5a. A new version over the previous one (before every release)

With the previous release installed and its services running for a test home, quit it, put the new build in its place (drag it
into Applications and choose **Replace**) and open it.

Should happen: the window goes straight to the Lookout with no "background services aren't running" line and no keychain
prompt; within about 20 seconds at most it shows Waiting. `launchctl print gui/$(id -u)/midstory.lookout.<hash>` (or the
plists in `~/Library/LaunchAgents`) name the new copy's runtime, and the timer still ticks.
Write down: anything you had to press to get there ___

### 6. The menu bar count and a banner

Make a question wait in the new home:

```
"$MS" ask live meeting-notes.daily --home "$TMP/home"
```

Should happen: within a minute the menu bar number rises and a banner appears: "N questions are waiting for you." Clicking
the banner opens the window.
Write down: the click opened the window (yes/no) ___ (dev mode: the build reads the count, the banner and whether macOS allowed it from `midstory dev log`)

### 7. Pair a phone with no Tailscale name

Open **Pair a phone…** from the menu.
Should happen: it explains Tailscale, shows **Set up Tailscale for my phone** (don't press it here; check 8a does) and shows no code. Close it, then run `"$MS" lookout devices --home "$TMP/home"`: still
only the app's two rows (no stray pairing).
Write down: ___

### 8. Devices and pairing [SAFETY]

Open **Devices…** from the menu.
Should happen: the app's own two rows have no Forget button.

If this Mac has a Tailscale name set up (see `docs/lookout-on-your-phone.md`), also:
1. Open **Pair a phone…**. While the QR view is open, pair a phone. The view shows "A device just paired: <name>" and closes
   by itself.
2. Press **Forget** on that device's row. The confirmation names the device.
3. Run `"$MS" lookout devices --home "$TMP/home"`: it is gone.

Write down: ___ (or "no Tailscale name, skipped")

### 8a. Set up Tailscale for my phone [SAFETY]

Needs Tailscale installed and signed in on this Mac, and nothing else already served on its HTTPS port (check with
`tailscale serve status`). This changes the Mac's Tailscale serve setup and the temporary home's `config.toml`; undo it at the end
with `tailscale serve reset` only if nothing else of yours was served.
1. Open **Pair a phone…**. It shows **Set up Tailscale for my phone** and, below it, a short "Or do it yourself" line.
2. Press the button. It shows "Setting up Tailscale…", then the QR code.
3. Run `tailscale serve status`: HTTPS 443 proxies to `http://127.0.0.1:8765` and nothing is public (no "Funnel on").
4. Open `"$TMP/home/config.toml"`: your `.ts.net` name is in `allowed_hosts` under `[lookout]`, and the other lines are as they were.
5. Close the view and open it again, press the button again if shown: nothing is added twice.
6. Optional: turn Tailscale off in its menu, open **Pair a phone…** and press the button: it says Tailscale isn't running or isn't
   signed in, and shows a **Try again** button. If HTTPS isn't turned on for your tailnet, it says so and **Open Tailscale's page**
   opens a `login.tailscale.com` page.
Should happen: as above; every stop is one plain sentence and nothing is changed when it stops.
Write down: ___ (or "no Tailscale on this Mac, skipped")

### 9. Install the midstory command

Choose **Install the midstory command**. Then in a new Terminal:

```
midstory --help
```

Should happen: the help prints. If a `midstory` already exists that the app didn't make (for example one `uv` made), the app
refuses and names it. That is a pass too.
Write down: which of the two happened ___

### 10. Remove background services

Choose **Remove background services** and confirm.

```
launchctl list | grep midstory
```

Should happen: nothing is listed for this home (labels look like `midstory.tick.<8 characters>` and
`midstory.lookout.<8 characters>`). Another home's jobs, if you have one, may still show; they must still be there.
Write down: ___

### 11. Not in Applications: the move offer, and a first launch with no home

First note what the app remembers now, so you can put it back (these are about your own machine; don't copy them into the
repo):

```
defaults read org.midstory.Midstory homePath
defaults read org.midstory.Midstory moveDeclined
```

Write down: the two values, or "does not exist" ___

Then clear them and open a copy from Downloads, with no `--home`. An error from `defaults delete` for a key that isn't
there is fine.

```
defaults delete org.midstory.Midstory homePath
defaults delete org.midstory.Midstory moveDeclined
cp -R apps/apple/build/Midstory.app ~/Downloads/Midstory.app
open -n ~/Downloads/Midstory.app
```

Should happen: "Move Midstory to your Applications folder?" appears.
1. Choose **Not now**. The app goes on without moving. Quit it and open it again: the question comes back.
2. Choose **Move to Applications**. The copy in Applications opens and the one in Downloads goes to the Trash.

**[SAFETY]** This replaces a copy already in Applications. If you have a real Midstory there, copy it somewhere safe first.
Write down: both buttons behaved as described (yes/no) ___; was an existing copy replaced? ___

### 12. The home questions

With no remembered home, the window should ask where to keep the home.
1. Choose **Make a new home…**, keep the suggested name, and put it inside `$TMP`. The setup page follows. Quit and open it
   again from Applications: it should not ask again.
2. Run `defaults delete org.midstory.Midstory homePath`, open it again, and choose **Choose an existing home…** on a folder
   with no `config.toml` (use `$TMP` itself). It should refuse with a message.

Write down: each of the two as expected (yes/no) ___

### 13. Services for the new home

Install the services (as in step 5) and check them (as in step 10). Their labels should differ from step 5's, because
the home is a different folder.
Write down: ___

### 14. Put back what you changed

If step 11 showed a remembered home before, set it back; if it did not exist, leave it deleted:

```
defaults write org.midstory.Midstory homePath "<the value you wrote down>"
```

### 15. Clean up

1. Remove the background services again (step 10) for each temporary home.
2. In Keychain Access, delete the `midstory.lookout` items made for the temporary homes, and only those.
3. Quit the app. Delete `~/Downloads/Midstory.app` if it is still there, and the temporary folder:
   ```
   rm -r "$TMP"
   ```
4. If you installed the command link, check what it points at, and delete `~/.local/bin/midstory` only if it is a link into
   `Midstory.app`:
   ```
   ls -l ~/.local/bin/midstory
   ```
5. If you moved the app to Applications and don't want it there, drag it to the Trash.

---

## Part 2: the iPhone app (needs the Apple developer account and a real iPhone)

Before you start: the phone has the Tailscale app, signed in to the same tailnet as the Mac. The Mac runs the Mac app (or
`midstory lookout`) on a temporary home as in Part 1, with its `.ts.net` name set up (`docs/lookout-on-your-phone.md`). Install
the iPhone app from Xcode with your team (put the team ID in `apps/apple/Signing.local.xcconfig`, which git ignores; `apps/apple/scripts/signing-setup.sh` writes it).
Write down: the phone model and iOS version ___

### 2.1 Pair by scanning, and by pasting [SAFETY]
1. On the Mac choose **Pair a phone…**. In the phone app choose **Pair with your Mac** and scan the code.
2. Should happen: the phone shows the host name first, before pairing. A code for a host that isn't `.ts.net` is refused.
3. Then pair again by pasting a link (`"$MS" lookout pair --kind app --ttl 120 --home <home>` prints one; forget the first
   pairing before this).

Write down: host shown first (yes/no) ___; scanning worked (yes/no) ___; pasting worked (yes/no) ___

### 2.2 The camera
Should happen: the camera asks for permission and scans in real light (the simulator can't do this).
Write down: the permission wording ___

### 2.3 Answer a question
Make questions wait (`"$MS" ask live meeting-notes.daily --home <home>`). Answer one. Then answer an apply question and look at
its diff.
Should happen: the answer reaches the Mac (`"$MS" ask show <id> --home <home>`). The diff shows for an apply question. If a
change can't be shown, the options that apply it are blocked.
Write down: ___

### 2.4 A voice note, then close the app
Record a note, swipe the app away straight away, and watch the Mac.
Should happen: the note still reaches the Mac (`"$MS" voice list --home <home>`).
Write down: seconds until the Mac had it ___

### 2.5 Tailscale off
Turn Tailscale off on the phone, record a note, then turn Tailscale on.
Should happen: the app says "Waiting for your Mac" (with the hint about Tailscale and a sleeping Mac), and sends the note
later on its own or on the next app open.
Write down: the exact words ___; how it recovered ___

### 2.6 An ntfy push
Set a notification topic (`"$MS" notify`, see `docs/lookout-on-your-phone.md`), make a question wait, and tap the ntfy
notification. Then do it once more in private mode.
Should happen: it opens the app on that question's work order. In private mode the link is `midstory://` with no id, and the app only
opens.
Write down: normal mode (yes/no) ___; private mode (yes/no) ___

### 2.7 The badge and the blocking notice
Should happen: the badge matches the number of questions waiting (it updates in the background, so allow time). A blocking
question left unanswered brings a notice after some hours.
Write down: badge delay ___; when the notice came ___

### 2.8 Today, Changes and Status
Nothing to paste or press. Open the app and press TODAY, CHANGES and STATUS in turn: each shows "Opening the pages from your Mac…" for a moment, then the
page. The app asked the Mac for a one-time page code (60 seconds, once) and its web view redeemed it.
1. Should happen: all three pages show content with no pairing step.
2. Run `"$MS" lookout devices --home <home>`. Should happen: the phone is listed, with one line under it ("signed in …", named
   after the phone) for its pages. Force-quit and reopen the app: still one line under it (the new one replaced the old), and the
   pages show again. (The page cookie is a session cookie: it is gone when the app's process ends, so the app signs in again.)
3. Press the refresh button on a page. Should happen: the page loads again, still one line under the phone.
4. Run `"$MS" lookout forget <the phone's id> --home <home>`. Should happen: the line under it goes too, and the pages stop
   showing content (the app is no longer paired as far as the Mac is concerned).
5. This step tests the web view's own POST of the code (the design's choice): if the pages never open on a real phone while
   `lookout devices` shows no child, the web view dropped the POST and the code was never spent; write that down.
Write down: pages opened with no step (yes/no) ___; one child line (yes/no) ___; child gone with the phone (yes/no) ___; the POST worked (yes/no) ___

### 2.8b The demo answers its questions
No Mac needed. On a fresh install (or after **Leave the demo**), tap **Try the demo (no Mac needed)**.
1. On Waiting, press **Next** to "Add Pat Example's reply to today's note?" and tap the filled **Do it**. Should happen: the next
   question shows, with "Done. Your answer was recorded. You can undo the change on Changes.", and the count on the Waiting
   button drops by one. Tap **Not now** on another question: it is recorded too, with no line on Changes.
2. Press **Changes**. Should happen: "Applied: Add Pat Example's reply to today's note?" is the first line, with **Undo**. Tap
   **Undo**. Should happen: the line says "(undone)" and Waiting has the question back in its place, with its count.
3. Press **Today** and tap a line in the checklist twice. Should happen: it is ticked and struck through, then clear again.
4. Press **More**, then **Record** and **Settings**. Should happen: each opens the app's own screen. In Settings tap **Reset the
   demo**. Should happen: Waiting shows "1 of 4" again and Changes holds only its first two lines.
5. Answer every question. Should happen: the owl sleeps and the page says "All clear. The lookout is napping."
Write down: the applied yes moved to Changes, Not now didn't (yes/no) ___; Undo brought it back (yes/no) ___; the tick stayed struck through (yes/no) ___; reset worked (yes/no) ___

### 2.9 Pairing a second Mac [SAFETY]
1. Leave notes waiting for Mac A (turn its Lookout off first). Pair the phone with Mac B.
2. Should happen: the notes recorded for Mac A are held, and the app offers **Send to this Mac** or **Delete**.
3. Choose **Delete** for one note and **Send to this Mac** for another.

Write down: the wording of the offer ___; nothing reached Mac B before you chose (yes/no) ___

### 2.10 Forget this Mac [SAFETY]
Choose **Forget this Mac** while a note is waiting to upload.
Should happen: the pages' sign-in is cleared (the app has no pages to show until it is paired again), the pending upload is cancelled, and the web
view's website data is gone.
Write down: pages signed out (yes/no) ___; upload cancelled (yes/no) ___

### 2.11 The Mac asleep for more than 15 minutes
Record a note, put the Mac to sleep straight away, and keep it asleep for over 15 minutes. Wake it, then open the phone app.
Should happen: the upload fails back into the outbox and goes on the next app open. The phone deletes the audio only after the
Mac's receipt arrives, and the Mac lists the note once.
Write down: minutes asleep ___; the state shown meanwhile ___; the note arrived once (yes/no) ___

### 2.12 The three device questions from the review [SAFETY]
Use a test pairing and forget it afterwards (`"$MS" lookout forget <id> --home <home>`).

**A. Where does iOS keep a background upload's headers?** (the token is in the `Authorization` header)
1. Make an upload stay pending (Mac off). In Xcode choose Window, Devices and Simulators, select the phone and the app, and
   download the container (the three-dots menu).
2. Search the downloaded container for the first 8 characters of the test pairing's token:
   ```
   grep -r "<those 8 characters>" "<the downloaded .xcappdata folder>"
   ```
3. Should happen: no match. The system's upload daemon keeps its own copy outside the app, which the app's container can't
   show; say so.

Write down: found in the app's container (yes/no, where) ___

**B. Does a backup hold the headers, or the web view's cookie?**
1. Back the phone up to the Mac with **Encrypt local backup** turned on (Finder, the phone, Back Up Now).
2. Open the backup with a backup reader you trust (an encrypted backup can't be searched with `grep`), and search it for the
   token's first 8 characters and for the Lookout's cookie name.
3. Should happen: neither is in it. The keychain items are "this device only", and the web view's store isn't persistent.

Write down: the app's token in the backup (yes/no) ___; the web view's cookie in the backup (yes/no) ___; the reader used ___

**C. Does a redirect carry the token?**
1. Run a throwaway server on the Mac that logs each request's headers and redirects to a second port that logs them too:
   ```
   python3 -I - <<'PY'
   import http.server, threading
   class Log(http.server.BaseHTTPRequestHandler):
       def do_GET(self):
           print("second:", self.path, dict(self.headers), flush=True)
           self.send_response(200); self.end_headers()
       do_PUT = do_GET
   class Redirect(http.server.BaseHTTPRequestHandler):
       def do_GET(self):
           print("first:", self.path, dict(self.headers), flush=True)
           self.send_response(307); self.send_header("Location", "http://127.0.0.1:9002/"); self.end_headers()
       do_PUT = do_GET
   threading.Thread(target=http.server.HTTPServer(("127.0.0.1", 9002), Log).serve_forever, daemon=True).start()
   http.server.HTTPServer(("127.0.0.1", 9001), Redirect).serve_forever()
   PY
   ```
2. Make the phone's request reach port 9001 in place of the Lookout, for example by serving it for a moment on the paired
   name (`tailscale serve`, with the Lookout stopped), and make the phone send a request (answer a question, or upload a note).
   If the app can't be pointed there without a code change, write "not tested" and say what is missing.
3. Should happen: the "second" lines show no `Authorization` header and no token. A redirect must not carry the token.

Write down: the second server saw an Authorization header (yes/no, or "not tested") ___

---

## Part 3: the watch app (needs the account, a real watch and the phone paired)

Before you start: the watch is paired with the iPhone, the iPhone app is paired with the Mac (2.1), and the watch app is
installed. The simulator can't answer these (TN3135).

### 3.1 Record for the full 2 minutes
Should happen: the recording stops by itself at 2 minutes and the note arrives on the Mac.
Write down: stopped by itself (yes/no) ___; arrived (yes/no) ___

### 3.2 Two minutes with the wrist lowered
Record again and lower your wrist for most of the time. Nobody has confirmed whether the watch needs a background audio mode
for this, and the build has none.
Should happen: the recording runs the full 2 minutes, or is cut off. Either way the note shows up and nothing is lost.
Write down: the note's length on the Mac ___; cut off when the screen went dark (yes/no) ___

### 3.3 The phone out of reach [SAFETY]
Take the phone out of range (or turn it off), record a note, then bring the phone back.
Should happen: the note arrives and the watch says "Sent to your phone".
Write down: the words the watch showed while it waited ___; time to arrive ___

### 3.4 The phone app force-quit
Force-quit the iPhone app, then record.
Should happen: the phone wakes and receives the file; the note reaches the Mac.
Write down: arrived (yes/no) ___; time ___

### 3.5 The Mac asleep
Put the Mac to sleep, record, wait, then wake the Mac.
Should happen: the watch shows "On your phone, waiting for your Mac", then "Added on your Mac" after the Mac wakes.
Write down: both shown (yes/no) ___; time to the second one after waking ___

### 3.6 The target changes before delivery [SAFETY]
Record a note tied to an item. Before it is delivered, tick or change that item on the Mac.
Should happen: the note ends up **Held** with its transcript. It is not dropped.
Write down: it was Held (yes/no) ___

### 3.7 The direct-path experiment (decided; needs the developer account and a real watch)
The maintainer decided to run it. It shows whether the watch could reach the Mac on its own, with no phone in between. No other
check depends on it. Release builds of the watch app have no network code; this runs only in a **Debug** build, which adds a
"Direct path (debug)" row at the bottom of the first list (the `DIRECT_PATH_EXPERIMENT` compile condition, set only in the
Debug configuration of the watch target; the code is in `apps/apple/Watch/DirectPath/`).

Build and install it:
1. In Xcode, open `apps/apple/Midstory.xcodeproj`, pick the `MidstoryiOS` scheme, make sure `apps/apple/Signing.local.xcconfig` holds your team (the targets read it; `apps/apple/scripts/signing-setup.sh` writes it),
   and choose **Product > Scheme > Edit Scheme > Run > Build Configuration: Debug**.
2. Run it on the paired iPhone; Xcode installs the watch app with it. (On the command line, a Debug build of `MidstoryiOS` with
   your team does the same. The simulator proves only that it builds, not the network path.)
3. On the Mac, run the Lookout with Tailscale Serve so `https://<name>.<tailnet>.ts.net` answers (the same address the phone pairs with).
4. On the watch, open Midstory, scroll to **Direct path (debug)**, type or paste the Mac's `https://` address (a launch
   argument `-DirectPathHost <address>` fills it in from Xcode), and tap **Try**.

Each try is one `GET /api/v1/hello` with no token. **Reached with status 401 is the success case**: something at that address
answered. Only `https://` and `.ts.net` addresses are accepted. The last ten tries stay in a list, in memory only.

Do three tries, each a few times:
- **Phone near** (phone beside the watch, Tailscale on as usual)
- **Phone away** (phone left in another room or out of Bluetooth range; the watch on Wi-Fi or cellular)
- **Tailscale off on the phone** (phone near, Tailscale switched off on it)

Should happen: it shows whether a direct path could work, and which of the three conditions it needs. If "Not reached" shows
in all three, the watch can't reach a `.ts.net` address on its own and the phone stays the path.
Write down, for each try: reached (yes/no) ___; status ___; seconds ___; the error text if not reached ___

Near: ___; Away: ___; Tailscale off: ___

---

## Organizer look (a real Mac and a real iPhone)

Do these with a temporary home and invented data, after Parts 1 and 2 have paired the Mac window and the phone.

### C.1 The status line
With nothing waiting and the timers installed, open the Mac window and the phone.
Should happen: under the title tab one pale line reads "Timer · Lookout · Claude" and the owl sleeps. Make a question wait
(`"$MS" ask live meeting-notes.daily --home <home>`): the Waiting button and the tab show a count and the owl wakes; the status
line does not change. Then make something wrong (remove the timers, or run with no `claude` command on the path): that item
becomes a dark block that says what is wrong ("Timer failing" or "Claude not found") with a link to Status. A job that failed
because Claude is signed out shows "Claude signed out" there instead of "Timer failing".
Write down: quiet when well (yes/no) ___; count on Waiting (yes/no) ___; the problem named in words (yes/no) ___

### C.2 Page buttons, F-keys, Prev and Next
With two or more questions waiting, press F1 to F4 on the Mac, then press PageDown and PageUp on Waiting.
Should happen: each F-key opens the page whose button is in that place (Waiting, Today, Changes, More); PageDown shows the next
card ("2 of N") and PageUp the one before; Prev and Next do the same. On the phone the four buttons sit at the bottom, none cut
off, with nothing hidden under them. In a Mac window about 900 pixels wide or more the buttons run down the left, and Waiting
shows the list of waiting questions beside the open card.
Write down: F-keys right (yes/no) ___; PageUp and PageDown right (yes/no) ___; nothing cut off or hidden on the phone (yes/no) ___; two panes in the wide window (yes/no) ___

### C.3 More
Open More on the Mac window and on the phone's Safari, then in the iPhone app.
Should happen: More lists Status, Jobs, Sources, Privacy and Setup, and Voice notes when voice notes are on. Only in the iPhone
app, Record and Settings are the first two rows. The More button is lit while any of those pages is open.
Write down: the list right (yes/no) ___; Record and Settings only in the app (yes/no) ___

### C.4 Light and dark mode
Switch macOS and the iPhone between light and dark. Check the Mac window and the phone's Safari.
Should happen: the whole screen follows the mode (Classic's pale green by day, Night's dark green after dark), and all text stays
easy to read.
Write down: Mac window (yes/no) ___; Safari (yes/no) ___

### C.4a The theme
On the Mac window, open More, then Setup, then Theme. Choose each of the six in turn, pressing Save after each. On the Mac,
also click one choice, step through the themes with the arrow keys (the page must not reload or save while you step), then
press Save. Repeat on the phone (Safari and the iPhone app). Then choose "Match the system", press Save, and switch macOS and
the iPhone to dark mode and back.
Should happen: the page changes the moment you choose (a preview), and it stays after Save and a reload; the choice shows on
the other device too (the iPhone app after it refreshes); "Match the system" is pale Classic by day and dark Night after dark; all text stays easy to read.
Write down: Mac (yes/no) ___; Safari (yes/no) ___; iPhone app (yes/no) ___; Match the system in dark mode (yes/no) ___

### C.4b Easy to read
On the Mac window and the phone, look at the Waiting page with a question open, and at Today and Changes.
Should happen: the title tab, the clock, the headings and the buttons are in a plain bold typeface that reads easily at arm's
length; only the big question title is in pixels, and its pixels look crisp, not blurry or uneven.
Write down: tab, buttons and headings easy to read, Mac and phone (yes/no) ___; the big title's pixels crisp (yes/no) ___

### C.5 The iPhone's Record and Settings
In the iPhone app, open More, press Record, then close it, then press Settings.
Should happen: Record opens the native recorder and Settings the native settings, each over the Lookout; the app shows no second
bar under the Lookout's own buttons. In Settings, tap **Privacy policy** (paired, and again in the demo): it opens the policy page in
Safari, not inside the app.
Write down: Record (yes/no) ___; Settings (yes/no) ___; one bar only (yes/no) ___; Privacy policy opens in Safari, paired and in the demo (yes/no) ___

### C.6 Links
Put an `https://example.com` link in a note and a `http://` link or other address in another. Tap each in the iPhone app.
Should happen: the `https://` link opens in Safari; any other link does nothing, and the app stays on the Lookout.
Write down: https opened Safari (yes/no) ___; the other did nothing (yes/no) ___

### C.7 A notification opens its card
Make two questions wait, then tap the ntfy notification for the second.
Should happen: the app opens on the Lookout at that question's card. In private mode it opens the Lookout's first page.
Write down: the right card (yes/no) ___; private mode (yes/no) ___

### C.8 Ticking a line on Today
Put `- [ ] Call Pat Example` in today's daily note (a copy, never your own notes). On the Mac window, open Today and tick the line.
Untick it. Tick it again, open Changes and press Undo on that change. Then do the same from the phone.
Should happen: ticking fills the box and strikes the line through, in the normal ink, and the line stays in place; unticking
empties the box; the note's text changes only inside the brackets; Undo puts the line back as it was. No message appears on a tick.
On the phone, each line's **Add a note** sits after its words, inside the card, and isn't struck through on a done line; the
note's `---` block (date, tags) doesn't show.
Write down: Mac tick and untick (yes/no) ___; line stayed in place, struck through (yes/no) ___; Undo restored it (yes/no) ___; phone (yes/no) ___; Add a note inside the card (yes/no) ___

---

## After the checks

1. Copy each **Write down** line into `docs/design/native-apps.md`, section 3 for the phone and the watch, section 1 for the Mac.
   The design doc is public: leave out step 11's values (the remembered home path), and replace device, phone and host names with
   invented ones first.
2. Report any failed **[SAFETY]** check first.
3. Forget any test pairings and delete the temporary homes.

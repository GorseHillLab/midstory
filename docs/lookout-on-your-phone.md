# The Lookout on your phone

The Lookout is a small web page, served by your computer, where Midstory's questions wait for you. You answer them from your phone:
tap an option, or write a reply. It also shows today's calendar and daily note, a status page, and the last changes, each with an
Undo button. It is called the Lookout after the fire lookout above the trees: your AI is the overstory, Midstory is the
midstory, and your files are the ground.

## Why it never goes on the open internet

The Lookout can approve changes to your notes. Anyone who could reach it could answer for you. So it only listens on two places:

- this computer (`127.0.0.1`), or
- your private Tailscale network (the "tailnet"). On a tailnet you share, such as one at work, the others on it can reach the
  Lookout's address too, but pairing (below) keeps them out.

If you ask it to listen anywhere else, it refuses to start. Every request also has its address and origin checked, and every form
carries a one-time token, so a web page you visit by accident cannot press its buttons.

## Pairing: each phone or browser once

Reaching the Lookout is not enough. A device has to be **paired** first. Until it is, every page and every button answers
"this device isn't paired" and shows nothing.

To pair a device, open a one-time pairing link on it:

- `midstory lookout` prints one when it starts.
- `midstory lookout pair` prints a fresh one while it runs, for a second phone or a new browser.

Opening the link shows one button, **Pair this device**:

<img src="images/phone-pair.png" alt="The page a phone opens from a pairing link, in Midstory's look with a title tab: the question Pair this device with your Lookout, one sentence about what pairing allows, and a Pair this device button" width="240">

Pressing it gives that device a private cookie, so you pair each
phone once and it stays paired. A link works for one press and only for 10 minutes; opening it without pressing uses nothing up,
so a chat app's link preview can't spend it. Treat the link like a password until you have used it: whoever presses the button
first is the one who gets paired.

- `midstory lookout devices` lists paired devices (name, when paired, last seen and a short id). Each is a browser or an app,
  on a Mac, iPhone, Linux or other computer. `--json` prints the same records for other programs (never a cookie or its copy);
  `midstory lookout pair --json` prints the link and when it expires.
- Midstory pairs at most 50 devices. At the limit it tells you to forget one first; it never drops an old device by itself.
- `midstory lookout forget ID` unpairs one at once, for example a lost phone. It works while the Lookout runs.

Midstory keeps only scrambled copies of the link code and the device cookie (in `state/pairing-codes.json` and
`state/lookout-devices.json`, readable only by you), so nobody can pair or impersonate a device by reading those files.

## Steps

1. **Start the Lookout** on your computer. `midstory schedule install` keeps it running in the background (see
   [the Lookout on your desktop](lookout-on-your-desktop.md), which also shows how to open it as an app on the computer); or run
   `midstory lookout` yourself. It listens on `127.0.0.1` port 8765 by default. Open the pairing
   link it prints in a browser on that computer to pair it and see the Lookout.
2. **Install Tailscale** on the computer and on the phone (tailscale.com/download) and sign in to the same account on both.
3. **Put the Lookout on your tailnet, and tell it its name.** Run `tailscale serve --bg 8765`. Tailscale prints an address that
   starts with `https://`, then your computer's name, then your tailnet's name, and ends in `.ts.net`. Then start the Lookout with
   that name in its allowed hosts: the same address without the `https://` part (`--allow-host`, or `allowed_hosts` under
   `[lookout]` in `config.toml`). Without this the Lookout answers "this address is not one the Lookout answers to" and shows
   nothing.

   Turning on HTTPS for your tailnet publishes your computer's `.ts.net` name in public certificate logs (Tailscale's own
   documentation says so), so anyone can look the name up. Pick a computer name that says nothing private.

   **Since 0.1.4 this is one step.** In the Mac app, press **Set up Tailscale for my phone** in
   **Pair a phone…**; or run:

   ```
   midstory lookout tailscale
   ```

   It runs `tailscale serve` for the Lookout's port (only devices on your tailnet can open the address, never the public
   internet), puts your computer's `.ts.net` name first in `allowed_hosts` under `[lookout]` in `config.toml` (pairing uses the
   first name), and restarts the Lookout if it runs as a service (only the Lookout: a job that is running carries on). It stops with one plain sentence at the first thing that isn't right: Tailscale isn't installed, isn't signed in, has
   no `.ts.net` name (turn on MagicDNS), HTTPS isn't turned on for your tailnet yet (it shows Tailscale's own page for that), or
   something else already uses HTTPS port 443 on this computer (Midstory never changes another serve setup). `--dry-run` shows what
   it would do and changes nothing; `--json` is for apps. Nothing here runs unless you ask.
4. **Pair the phone and add it to your home screen.** On the computer run `midstory lookout pair`. It prints the pairing link;
   if you started the Lookout with your tailnet name in its allowed hosts (`--allow-host`, or `allowed_hosts` under `[lookout]`
   in `config.toml`; give the same name to `pair`), it also prints the `https://` form. Open that link on the phone, in Safari (iPhone) or Chrome (Android), then use Share, then
   "Add to Home Screen". (To change the colours, open More, then Setup, then **Theme**: pick one of the five themes or **Match the system**, then press **Save**; Match the system follows your phone's light and dark mode. You can change the theme from the phone even though the rest of Setup is read-only there.) It opens like an app, with four buttons along the bottom: Waiting, Today, Changes and More. **More** lists Status, Jobs, Sources, Privacy and Setup (and Voice notes once you turn voice notes on; see [privacy](privacy.md)). Waiting shows one question at a time, with Prev and Next, and its count is on its button. A thin line under the title reads "Timer · Lookout · Claude" while all is well; when something needs a look it becomes a dark block that says what is wrong. See [the Lookout on your desktop](lookout-on-your-desktop.md) for more on the look and the themes. Jobs, Sources, Privacy and Setup are read-only on your phone ("Change this on your computer"); you can still answer questions and undo changes.
5. **Optional: notifications.** Midstory can nudge you through [ntfy](https://ntfy.sh) when something needs you. Pick a long,
   hard-to-guess topic name, subscribe to it in the ntfy app, then save its address (it must start with `https://`) from
   standard input, so it stays out of your shell history:

   ```
   midstory notify set
   ```

   Paste the address, press Enter, then Ctrl-D. Midstory keeps it in `secrets/ntfy.url` in your Midstory home, readable only by
   you. (You can also save it on the **Sources** page, under **More**, on your computer.) `midstory notify remove` forgets it.
   Treat the address like a password: anyone who knows it can read your notifications.

   A home made by `midstory init` has `[notify] private = true` in `config.toml`. Then a push says only "3 questions waiting" or
   "Midstory needs a look", with no title or details (they would pass through the ntfy server) and no link to the
   Lookout (a link would tell the ntfy server the name of your Tailscale machine), so tapping it only opens the ntfy app: open
   the Lookout yourself. To see titles and details in the push, set `private = false`. A home made before this setting existed
   keeps its old pushes until you add the lines. `midstory notify` shows which mode is on.

## The iPhone app

The iPhone app (Midstory) is the other way in, instead of the Lookout in the phone's browser
(steps 1 to 4 above). **It is not available to testers yet:** for now only its maker can install it, and there is no App Store listing. If you are testing, use the browser steps above. See
[the Mac, iPhone and Watch apps](apps.md) for a guide to it, and to the Watch app that records voice notes for it. It needs Tailscale on the phone and
`tailscale serve` on the Mac, as above. It is the Lookout's own screen, with no native tab bar: the four buttons (Waiting, Today, Changes and More) are along the bottom,
and **Record** and **Settings** are the first two rows on **More**. **Record** opens the recorder (or a typed note about a line or a
question); **Settings** opens the app's settings (you can also press and hold the Midstory icon on the home screen and choose **Settings**, whatever the pages show). On **Today**, tap the box beside a checklist line to mark it done in the note; tap it again to mark it not done. Done lines stay where they are, ticked and struck through, and every tick can be undone from **Changes**. A web link (`https://`) in a note opens in Safari; no other link does anything.

- **Pair it.** On the Mac, open the Mac app's **Pair a phone…** (it shows a QR code that lives 2 minutes), or run
  `midstory lookout pair` and send the link to your phone. In the app tap **Pair with your Mac**, then scan the code or paste the
  link. The phone shows the host name and its tailnet and says to pair only with a code your own Mac is showing right now. It
  accepts only `.ts.net` names, but anyone can publish one on the internet, so a `.ts.net` name does not prove the Mac is yours:
  never pair with a code or link someone else sent. If the code is for a different tailnet than this phone was last paired with,
  it asks a second time, naming both, and Cancel is the safe choice. Before it keeps anything, the phone checks that the server can
  prove it is your Lookout.
- **Pairing needs Tailscale on, on the phone and on the Mac.** The phone keeps a pairing only when the Mac answered from an address
  on a Tailscale network. If it says "The Mac for this code isn't on your Tailscale network, so the phone didn't pair", the code
  came from a Mac that isn't on yours (or Tailscale is off on the phone or the Mac): nothing was kept, and any pairing the phone
  already had is unchanged. Turn Tailscale on, on both, and scan a code from your own Mac. Because that code was already used, make
  a new one first.
- **The pages sign in by themselves.** The Lookout's pages are web pages, and their view is a browser of its own: the
  phone's token never goes into it. Each time the app starts it checks the server, asks the Mac for a short code (it works once,
  for 60 seconds) and the page view uses it. There is nothing to paste or press. The page view's sign-in is a child of the phone:
  `midstory lookout devices` lists it under the phone, and forgetting the phone forgets it. It lasts only as long as the app is
  running.
- **Answer.** On Waiting, use Prev and Next to find a question, then tap its options. An apply question shows its diff first; "Do it" is off if the change can't be shown. A voice reply
  becomes a draft on the question: nothing is answered until you press Send.
- **Notes.** Typed notes go straight to your Mac. A recording (up to 2 minutes; voice notes must be turned on, see [privacy](privacy.md)) waits in the phone's outbox and uploads in the
  background, even when the app is closed. If your Mac is asleep or Tailscale is off, it says "Waiting for your Mac" and tries
  again; nothing is thrown away.
- **Notifications.** For prompt pushes use ntfy (step 5 above). Once an iPhone app is paired, each push opens the app when tapped,
  on that question's card: `midstory://asks/<id>`, or `midstory://` (the first page) in private mode. The link holds no host name
  and no secret. Without a paired iPhone app, no link is sent. The app also updates its badge and posts a notice for a new
  blocking question when iOS gives it time.
- **Try it with no Mac.** **Try the demo (no Mac needed)** on the first screen runs every screen on invented data. It touches no
  keychain, camera, microphone or network.
- **Unpair.** **Forget this Mac on this phone** in the app's **Settings** (under **More**, or press and hold the app icon and choose **Settings**) deletes the token on the phone;
  `midstory lookout forget <id>` ends it on the Mac. **Deleting the app does not unpair the Mac side:** the Mac still lists the
  phone and still honours its token (a reinstalled app clears the old token from the phone's keychain, but the Mac does not
  know). To unpair, run `midstory lookout devices` on the Mac, find the phone, and run `midstory lookout forget <id>`, or forget it
  in the Mac app's **Devices…**. Do this before deleting the app, or afterwards.
- **Voice notes off.** With voice notes off (the default) the Mac answers a recording with "Voice notes are off on your Mac…". The phone
  shows that sentence and keeps the note; it is sent once you turn voice notes on. It is not a sign the phone needs pairing again.
- **Tidying.** A note the Mac has confirmed is dropped from the phone's list after 7 days, and forgetting a Mac drops its
  delivered notes; a note not yet delivered is never dropped.

## For native apps: the JSON API

The Mac and iPhone apps talk to the same server through `/api/v1/` instead of the pages. Every answer is JSON with a `schema`
field, and every error is one plain sentence in `{"error": ...}`.

- **Pairing an app.** `midstory lookout pair --json --kind app --ttl 120` prints a one-use code (at most 600 seconds; the QR
  view uses 120). The app sends it to `POST /api/v1/pair` and gets a token to keep in its own secure storage. A code is
  cancelled with `midstory lookout pair --revoke <code>`. A `browser` token (for the Mac app's web view) is only given to a
  request from this computer, or as a page code (below) to a paired app for its own pages.
- **Tokens.** An app sends `Authorization: Bearer <token>`. Only `app` devices are accepted, and only under `/api/`; a browser's
  cookie opens pages and nothing else. `midstory lookout devices` lists and forgets devices. Device names are letters, digits,
  spaces and `-`, at most 40 characters.
- **Page codes.** `POST /api/v1/page-code` (an app's token only) answers `{"schema": "midstory.api.page-code/1", "code",
  "expires"}`. The code lasts 60 seconds, works once and belongs to the app that asked (a new one replaces its last). The app's
  page view posts it, with no body, to `/pair/<code>` and gets a session cookie for a `browser` device that is the app's child:
  one per app, forgotten with it, not counted toward the 50-device limit. It is the only way a browser sign-in is issued to a
  phone; an ordinary pairing link still needs its button.
- **Routes.** `GET proof` (an HMAC that shows the server holds the paired secret, no token needed), `GET hello`, `GET summary`,
  `GET asks`, `POST asks/<id>/answer` (needs the ask's `nonce`), `POST asks/<id>/dismiss`, `GET changes`,
  `POST changes/<run_id>/undo`, `GET targets` and `POST note` (see [notes on items](notes-on-items.md)), and the
  `voice-notes/` routes (see [safety](safety.md)). Answers and undo go through the same checks as the pages. No route changes setup.
- **What is refused.** Any request with an `Origin` header (403), a `Host` that isn't allowed (421), a body without
  `Content-Length` or chunked (411), over 64 KB (413) or not `application/json` (415). Nothing logs a token.

## If something does not work

- "This address is not one the Lookout answers to": the name in your browser is not in the Lookout's allowed hosts (step 3).
- "This device isn't paired": run `midstory lookout pair` on the computer and open the new link on this device (links work once,
  for 10 minutes). Using the Lookout from the home-screen icon needs the same: pair in the same browser you added it from.
- "That page is out of date": the Lookout was restarted since the page loaded. Reload and try again.
- Do not use `tailscale funnel`; it puts a service on the open internet, which is exactly what the Lookout is built to avoid.

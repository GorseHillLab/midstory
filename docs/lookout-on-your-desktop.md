# The Lookout on your desktop

The Lookout can run as an app on your computer: it is always running in the background, and your browser gives it its own
window and a Dock or launcher icon. Nothing extra is installed. It is the same Lookout your phone uses, so the same
[rules about who can open it](lookout-on-your-phone.md) apply: only paired devices see anything, and it listens on this
computer only (`127.0.0.1`) unless you change that.

## Steps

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

   The app opens in its own window with the tabs Waiting, Today, Status and Changes. If it shows "This device isn't paired",
   pair again with `midstory lookout open`: the app uses the same browser's pairing.

## Removing it

- Remove the app the way you remove any app from that browser: in Safari, right-click its Dock icon and choose
  **Remove from Dock**; in Chrome or Edge, open the app, then use the menu in its window and choose **Uninstall**.
- Stop the background service with `midstory schedule uninstall` (this removes the timer too).
- Forget a paired browser with `midstory lookout devices`, then `midstory lookout forget <id>`.

## If something does not work

- `midstory doctor` says whether the service is installed and running; `midstory schedule check` does the same.
- A different port: the service uses `[lookout]` `host` and `port` in `config.toml`. After changing them, run
  `midstory schedule install` again so the service restarts with them.
- No install option in the browser: you must be paired first, because the app's description and icons are only sent to
  paired browsers. Pair, then reload the page.

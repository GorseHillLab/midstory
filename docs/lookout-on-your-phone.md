# The Lookout on your phone

The Lookout is a small web page, served by your computer, where Midstory's questions wait for you. You answer them from your phone:
tap an option, or write a reply. It also shows today's calendar and daily note, a status page, and the last changes, each with an
Undo button.

## Why it never goes on the open internet

The Lookout can approve changes to your notes. Anyone who could reach it could answer for you. So it only listens on two places:

- this computer (`127.0.0.1`), or
- your own private Tailscale network (the "tailnet"), which only your own devices can join.

If you ask it to listen anywhere else, it refuses to start. Every request also has its address and origin checked, and every form
carries a one-time token, so a web page you visit by accident cannot press its buttons.

## Steps

1. **Start the Lookout** on your computer. It listens on `127.0.0.1` port 8765 by default. Open `http://127.0.0.1:8765` in a browser on
   that computer to see it.
2. **Install Tailscale** on the computer and on the phone (tailscale.com/download) and sign in to the same account on both.
3. **Put the Lookout on your tailnet with HTTPS.** On the computer run:

   ```
   tailscale serve --bg 8765
   ```

   Tailscale prints an address that starts with `https://`, then your computer's name, then your tailnet's name, and ends in
   `.ts.net`. Only your own devices can open it.
4. **Tell the Lookout that name is its own.** Start the Lookout with that name in its allowed hosts: the same address without the
   `https://` part (`<your-computer>.<your-tailnet>` followed by the ending Tailscale printed). Without this the Lookout answers "this address is not one the Lookout
   answers to" and shows nothing.
5. **Add it to your home screen.** On the phone, open the address in Safari (iPhone) or Chrome (Android), then use Share, then
   "Add to Home Screen". It opens like an app, with the tabs Waiting, Today, Status and Changes along the bottom.
6. **Optional: notifications.** Midstory can nudge you through [ntfy](https://ntfy.sh) when something needs you. Pick a long,
   hard-to-guess topic name, subscribe to it in the ntfy app, and save its address (it must start with `https://`) in
   `secrets/ntfy.url` inside your Midstory home. The file must be private: `chmod 600 secrets/ntfy.url`. Treat the address like a
   password: anyone who knows it can read your notifications.

## If something does not work

- "This address is not one the Lookout answers to": the name in your browser is not in the Lookout's allowed hosts (step 4).
- "That page is out of date": the Lookout was restarted since the page loaded. Reload and try again.
- Do not use `tailscale funnel`; it puts a service on the open internet, which is exactly what the Lookout is built to avoid.

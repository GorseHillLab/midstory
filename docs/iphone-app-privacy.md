# Privacy policy: Midstory for iPhone and Apple Watch

Midstory is a free, open-source app (MIT licence). This page says what the iPhone app, and the Apple Watch app inside it, do with
your information. The short version: **everything stays between your phone, your watch and your own computer. Nothing goes to the
developer.**

## What the app is

A companion to the Midstory Mac app. It shows the questions your own computer has for you, sends back your answers, and sends
voice notes you record to that computer. It has no server of its own.

## What the app keeps on your phone

- **A pairing token and your computer's address.** The token is in the iPhone's keychain, readable only on this phone after
  it has been unlocked once, and never in iCloud Keychain or a backup. The address is a small setting in the app's own storage.
- **Voice notes waiting to be sent, and a short list of notes you made.** They are kept in the app's own storage, which is left out of
  backups, until your computer has received them.
- **A badge count and, if you allow notifications, notices** that a question is waiting.
- Nothing about you is kept in any other place. The app has no account, no sign-in and no profile.

The Watch app keeps the voice note you record until it has handed it to your phone.

## What goes to your own computer

- **Your answers and the voice notes you record**, sent to the Midstory on your own computer, over your private Tailscale network.
  A voice note is sent only after you press Record and stop.
- **The pairing code**, when you scan it with the camera. The camera is used only for that.
- The app asks your computer for the pages it shows (the questions, today's calendar, the status page). Those pages come from
  your computer, not from the developer.

## Push notices (ntfy)

The app itself does not use ntfy. If you set up ntfy yourself, as the phone guide describes, your computer sends a short notice to
the ntfy server you chose and the ntfy app shows it; tapping it opens Midstory. What that notice says and which server gets it are
your choices, made on your computer.

## What the app does not do

No analytics. No advertising. No tracking, and no tracking domains. No crash-reporting service. No account. No purchases. No data
sent to the developer or to any other company. The app has no third-party code that collects anything.

When you tap a web link in a note or calendar event, it opens in your browser, and that site sees the visit. The same goes for the
**Privacy policy** link in Settings, which opens this page. These are the only times the app sends you toward anything outside
your own computer.

## The demo

"Try the demo" runs with invented people and notes inside the app. It uses no keychain, talks to no computer, and leaves nothing
behind when you leave it.

## Removing your information

- **In the app:** Settings, **Forget this Mac on this phone** deletes the token and clears the app's web view. Also run
  `midstory lookout forget` on your computer to end the pairing there.
- **Everything:** delete the app from your phone. That removes its storage and its keychain item.
- Voice notes that already reached your computer are your notes there; delete them like any other file.

## Children

The app is not directed at children and collects nothing from anyone.

## Changes and contact

If this policy changes, the new text will be in the project's repository, with the date it changed. Questions: hello@gorsehilllab.com,
or the project's issue page.

The app's Settings screen links to this policy; the link opens in the phone's browser.

Last changed: December 14, 2026.

# App Store Connect texts for the iPhone app

Drafts to paste into App Store Connect when the iPhone app goes on TestFlight (the steps are in
[releasing](releasing.md#the-iphone-app-on-testflight)). Fill the blanks marked **FILL IN** yourself. Edit anything you like:
the facts below match the app's code, so keep them true if you change the wording.

These texts are drafted for TestFlight. The App Store listing uses the same facts (its steps are in
[releasing](releasing.md#submitting-to-the-app-store-after-testflight)), so what is true here is true there too.

## Beta app description

Midstory is a companion to the free, open-source Midstory Mac app, a chief of staff for people who keep their notes in Markdown.
Midstory's scheduled AI jobs propose changes to your notes and ask you questions. This app is where you answer them from your
phone: tap an option or write a reply, see what is waiting, undo a change, and record a voice note that goes to your own Mac.

Your notes stay on your computer. The app talks only to your own Mac, over your private Tailscale network. It has no account, no
ads and no analytics, and nothing goes to the developer.

You can look around without a Mac: on the first screen, tap **Try the demo (no Mac needed)**.

## What to test

- Tap **Try the demo (no Mac needed)** on the first screen. Answer a question, undo a change, and record a voice note. Everything
  in the demo is invented and stays on the phone.
- If you run Midstory on a Mac: pair the phone (**Pair with your Mac**, then scan the code your Mac shows), answer a real
  question, and check the answer reaches your Mac.
- Record a voice note, then turn on Airplane Mode and record another. Turn it off and check both reach your Mac.
- If you have an Apple Watch: record a note on the watch and check it reaches your Mac through the phone. With no phone list yet,
  tap **Try the demo** on the watch's first screen to try it with invented items.
- Open **Settings** and check **Forget this Mac on this phone** removes the pairing.
- Tell us what was confusing, slow or broken. Use TestFlight's **Send Beta Feedback**, or the Tester report form on GitHub.

## Notes for the reviewer

Midstory for iPhone is a companion to the free, open-source Midstory Mac app (MIT licence). In normal use it shows the questions
that app has for the person and sends their answers and voice notes back to the person's own computer. It reaches that computer
over the person's private Tailscale network, which the app does not set up.

**No sign-in is needed, and no Mac is needed to review the app.** On the first screen, tap **Try the demo (no Mac needed)**. The
demo runs the whole app against a small stand-in inside the app, with invented people, notes and questions. It talks to no computer,
uses no keychain and asks for no camera or microphone (its voice recorder makes a small stand-in file). **Settings** has **Reset the demo** and
**Leave the demo**.

**The Watch app has its own demo.** Open Midstory on the watch. Until a paired iPhone has sent a list, the watch's first screen is
empty and shows a **Try the demo** button. It fills the list with invented items; choose one, then **Add detail** and **Record**
(a stand-in recording, no microphone) and open **Notes** to see a pretend phone move it along. Nothing is saved or sent.
**Leave the demo** at the bottom of the list goes back.

Live use needs the person's own computer running Midstory and Tailscale, so it cannot be tried without those. The app asks for
the camera only to scan a pairing code shown on that computer, and for the microphone only when the person taps Record. It asks
for notification permission to show a badge and a notice when a question is waiting. The app contains no account system, no
purchases, no ads and no analytics, and it sends nothing to the developer. The app uses encryption only through the system:
HTTPS, the keychain, and hashing for authentication.

Contact for the reviewer: **FILL IN** (name, phone number and email address of the person App Review can reach).

## Keywords

`notes,markdown,assistant,chief of staff,ai,voice notes,tasks,approvals,private,open source`

App Store Connect allows 100 characters in all, commas included; check the count there and cut from the end if it is over.

## Addresses

- Privacy policy address: **FILL IN** (host [the iPhone app's privacy policy](iphone-app-privacy.md) where you like and put its
  address here).
- Beta app feedback email: **FILL IN**.
- Marketing address (optional): **FILL IN**.

## App Privacy answers

In App Store Connect, App Privacy, answer:

- **Do you or your third-party partners collect data from this app?** No. The app sends data only to the person's own computer
  and to servers they point it at, never to the developer; Apple does not count that as collected.
- **Data types:** none selected. Nothing is collected by the developer: no contact info, no identifiers, no usage data, no
  diagnostics, no location.
- **Tracking:** No. The app does not track people and has no tracking domains. (Its privacy manifest says so.)
- **Voice notes:** not "collected": they are recorded on the phone and sent only to the person's own computer.
- **Third-party SDKs:** none. The app has no analytics, advertising or crash-reporting code.

## Export compliance

- **Does your app use encryption?** It uses only encryption built into Apple's system (HTTPS through URLSession, the keychain)
  and hashing (SHA-256) for authentication, so it is exempt. The build already carries `ITSAppUsesNonExemptEncryption` set to
  false in its Info.plist, so App Store Connect should not ask on each build. If it asks anyway, answer that the app uses
  encryption but only the kinds that are exempt.

## Age rating

No objectionable content, no web browsing of the open internet (the app's web view loads only the person's own paired computer),
no purchases. Answer "None" or "No" to every question.

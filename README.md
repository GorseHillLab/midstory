# Midstory

A local-first chief of staff for a folder of Markdown notes. Scheduled jobs look at your calendar and meeting transcripts and
**propose** changes to your notes. You decide, from your phone or the terminal. One guarded writer applies only what you
approved, and every change can be undone for 30 days (the default).

**[Download the Mac app](../../releases/latest)** (Apple-silicon Macs, macOS 14 or newer), or see [install](docs/install.md) for the
terminal route.

## Who it's for

- You keep notes as a folder of Markdown files. An Obsidian vault works, and so does any folder of `.md` files.
- **The Mac app** needs an Apple-silicon Mac on macOS 14 or newer. **The terminal route** works on a Mac or on Linux, with
  Python 3.10 or newer and git. **Not Windows and not Intel Macs, yet.**
- You have [Claude Code](https://claude.com/claude-code) installed and signed in, on a Claude plan or account that includes it.
  **The jobs use your own Claude usage.**
- A phone is optional. To answer from it you need Tailscale on both the computer and the phone.
- The iPhone and Watch apps are not available to testers yet; on a phone, use the Lookout in the phone's browser.

## Words you'll see

- **Lookout:** Midstory's own web page where you see and answer what is waiting, on a computer or a phone.
- **Job:** one task Midstory does on a schedule, such as turning a meeting transcript into notes.
- **Module:** a feature made of jobs. It lists what it reads and which folders it may change.
- **Shadow:** a job's first state. It runs and keeps what it would have done, but writes nothing.
- **Question (`ask`):** a decision waiting for your yes or no.
- **Home:** the folder where Midstory keeps its own settings and records, apart from your notes.

## What it promises

- **Local.** Midstory runs on your computer. There is no Midstory cloud service and no account.
- **You decide.** New jobs only show what they would have done ("shadow") until you move them on.
- **Reversible.** Each change is recorded before it is made. `midstory undo` puts your notes back, for 30 days by default.
- **You choose what leaves your computer.** Only what each job declares, only to Claude through your own Claude Code, and only
  kinds of data you allowed (`init` allows all four, and you can change that).

It does **not** send mail or messages, delete or move your notes, or buy anything. It has no way to.

**For meetings and dictation, we recommend [LokalBot](https://lokalbot.com).** Midstory doesn't record anything itself.
LokalBot is a free, open-source app that records and transcribes your meetings on your computer, with no bot joining the call,
and types what you say wherever your cursor is. Midstory reads the meeting notes LokalBot saves; the steps are in
[your first hour](docs/first-hour.md#6-choose-where-meeting-transcripts-come-from).

**Status:** early preview, for macOS and Linux, shared while it is built. The Mac app (Midstory 0.1.5, signed and notarized,
for Apple-silicon Macs on macOS 14 or newer) is on this repository's [Releases page](../../releases/latest) and updates itself from there. Nothing is on a
package index; elsewhere, install it from a clone (see [install](docs/install.md)). The built-in jobs have been tuned on invented
notes but not yet tried by testers on real ones, so expect rough edges and try the demo first.

## What it looks like

These are Midstory's demo notes: invented people and a made-up team. Here is a three-minute narrated tour of them. The words are
on screen too, so it works with the sound off:

https://github.com/user-attachments/assets/b4beb4b9-b4ac-4cfe-af08-fb081072b73b


<table>
<tr>
<td width="50%"><img src="docs/images/desktop-lookout.png" alt="The Lookout's Waiting page in a wide window: four buttons down the left, the list of waiting decisions, a card asking whether to file seven changes with File them and Not these buttons, and the small owl" width="100%"></td>
<td width="50%"><img src="docs/images/phone-decision.png" alt="The same card on a phone, with a title tab, File them and Not these buttons above the four-button bar" width="48%"> <img src="docs/images/phone-change.png" alt="The changes shown line by line on a phone before you approve them" width="48%"></td>
</tr>
<tr>
<td>On a desktop, the Lookout shows what is waiting for you.</td>
<td>On a phone, a card waits for your yes, and you see the change first.</td>
</tr>
</table>

<img src="docs/images/phone-undo.png" alt="The Changes page on a phone, with an Undo button on each recent change" width="200">

Changed your mind? Every change has an Undo button.

<img src="docs/images/iphone-demo.png" alt="The Midstory iPhone app in its demo: a question about moving the Example Corp notes, with Do it and Not now buttons, Prev and Next, and the four buttons along the bottom" width="200">

This is the iPhone app. **It is not available to testers yet** (only its maker can install it today); on a phone you use the
Lookout in the browser. The app's demo answers questions on invented notes, with no Mac needed.

<img src="docs/images/mac-app.png" alt="The Midstory Mac app's window in its dark colours: the Waiting page with two waiting questions, a card asking whether to file seven changes from meeting notes with File them and Not these buttons, and Pair a phone at the top right" width="600">

On a Mac, the Midstory app keeps the Lookout in its own window and sets up the background services with one button. In dark mode it uses
the Night colours.

## Is it safe for my notes?

- Jobs read only the folders they declare, and what they read goes to Claude, through your own Claude Code.
- While a job is in shadow, nothing is written. After that, every write waits for your yes until you choose otherwise.
- Each change can be undone for 30 days (the default; `keep_days` sets it).
- Try it on a copy of your vault first.

More in [what keeps your notes safe](docs/safety.md) and [privacy](docs/privacy.md).

## Try it

Run `midstory` commands once it is installed (see [install](docs/install.md)). If you use the Mac app, skip this: the app does
the same steps in its window ([your first hour](docs/first-hour.md)).

```
midstory init ~/midstory-home --vault ~/Notes
midstory doctor
midstory demo
midstory ask
```

1. `init` makes Midstory's own home folder and connects it to your notes. It changes nothing in your notes.
2. `doctor` checks that everything is in place.
3. `demo` runs the whole loop on invented notes in a temporary folder: a proposal, the diff, the approval, the change, the undo.
   Nothing of yours is touched and nothing is sent anywhere.
4. `ask` lists what is waiting for you, starting with the question of whether to allow each built-in module.

## Read next

- [Install](docs/install.md)
- [Your first hour](docs/first-hour.md)
- [Testing Midstory (for anyone trying it)](docs/testing-midstory.md)
- Report a problem: [open the Tester report form](../../issues/new/choose), and read [how to send a report](docs/testing-midstory.md#3-when-something-goes-wrong-send-a-report) first
- [What keeps your notes safe](docs/safety.md)
- [Privacy: what may leave your computer](docs/privacy.md)
- [The Lookout on your desktop](docs/lookout-on-your-desktop.md)
- [The Lookout on your phone](docs/lookout-on-your-phone.md)
- [The Mac, iPhone and Watch apps](docs/apps.md)
- [Every command](docs/commands.md)
- [Add a note to one line](docs/notes-on-items.md)
- [The Claude Code plugin](docs/claude-code-plugin.md)
- [Writing a module](docs/writing-a-module.md)
- [The design](CONTRACTS.md) and [the plan](ROADMAP.md)

**Licence:** MIT. See [LICENSE](LICENSE).

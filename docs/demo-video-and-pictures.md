# The demo video and the pictures

For people working on Midstory. Testers don't need this page (see [testing Midstory](testing-midstory.md)).

## The demo video

The repo can make its own demo video, about three minutes long: the Mac app and a phone, a proposal, the change shown, your yes,
the note updated, then undo. It has captions, and it can carry a voice. From a checkout of the repo:

```
uv run python tools/demo_video.py
```

It needs Chrome (or Chromium) and `ffmpeg` on your computer; give their paths with `--chrome` and `--ffmpeg` if it cannot find
them. Options: `--dark` for the dark look, `--frames-only` to stop after the pictures (no `ffmpeg`), `--out DIR` to write
somewhere else and `--narration DIR` to add a voice (below). Without `--narration` the video is silent.

What it does: it builds the same demo home as `midstory demo` (invented notes, recorded agent answers), starts a Lookout on this
computer only, and drives a headless Chrome through it, so no window opens. The yes and the undo are real button presses in the
page, the same form posts a phone makes. Each phone scene is a phone-sized screenshot beside its caption on a 1920 by 1080
picture. A Mac scene is the real Lookout page at desktop width inside a window that is drawn around it (the three window buttons,
the title "Midstory" and the **Pair a phone…** button), not a picture of the app. `ffmpeg` joins the scenes with short
cross-fades. The scenes and their captions are one list near the top of `tools/demo_video.py`.

### The pictures in the README and the guides

`uv run python tools/demo_video.py --stills DIR` makes no video. It writes the README's and the guides' pictures into `DIR`:
phone and desktop shots of the real Lookout pages on the demo's invented notes, and the first-run setup page on a second
temporary home. It needs Chrome (or Chromium), and runs the same leak check on each page first. To remake them:

1. Write into a temporary folder, never straight into `docs/images`.
2. Open every picture and look at it: invented data only, nothing from your own computer, nothing cut off, and the button the
   guide names in view.
3. Copy into `docs/images` only the pictures you meant to change. Another run makes slightly different bytes for the rest.

### Adding a voice

The captions are also the lines to read, and they stay on screen, so the video still works with the sound off.

1. Record the lines. Pick a folder outside the repo, for example `~/Movies/midstory-narration`:
   ```
   uv run python tools/record_narration.py --out ~/Movies/midstory-narration
   ```
   This works on a Mac only. It records with macOS's own recorder, a small Swift program in `tools/` that is built the first time
   (it needs `swiftc`, from Apple's command line tools: `xcode-select --install`), from the input chosen in System Settings,
   Sound, Input. The first time, macOS asks whether your terminal app (Terminal, or the editor you run it in) may use the
   microphone: say yes, then record that first line again (if you said no, switch that app on in System Settings, Privacy &
   Security, Microphone). For each scene it shows the line and what is on screen. Press Enter, wait for "Recording", read the
   line, press Enter again. It plays the clip back; press Enter to keep it, `r` to record it again, `s` to skip or `q` to quit.
   Scenes that already have a clip are skipped unless you add `--redo`, and `--scene ID` records one line. The clips are
   `<scene id>.wav` files, one for each scene.

   You can also record the lines any other way, for example as Voice Memos on a phone: give each file its scene's id
   (`title.m4a`, `privacy.m4a` and so on; the ids are in the storyboard) and put them in one folder.
2. Make the video with the voice:
   ```
   uv run python tools/demo_video.py --narration ~/Movies/midstory-narration
   ```
   Every scene needs a clip (the title and closing cards too). If one is missing, the tool lists them and stops (exit 2) before it
   renders anything; a file that matches no scene gets a warning, because a renamed scene leaves its clip behind. Clips named
   `<scene id>.wav`, `.m4a`, `.aif`, `.aiff` or `.mp3` all work. Your files are never changed: the tool trims the silence at both
   ends of a copy in the work folder, along with the tap that starts or stops a phone recording. No file's tags reach the video
   (a voice memo's title can be the place where it was recorded).

Each scene lasts as long as its line takes to say, plus a short lead-in after the fade, a short tail and half the pause it has
in the silent video. The clips are mixed into one track and set to a steady volume, and the audio is in the same `midstory-demo.mp4`. The tool prints the
video's length and warns if it is outside 150 to 200 seconds.

The README's video is this tool's narrated output, uploaded to GitHub rather than kept in git (a new render would add megabytes to
the history each time). To replace it, drop the new `midstory-demo.mp4` into the comment box of a new issue on GitHub without
posting it, copy the `user-attachments/assets` address GitHub writes there, and swap it into the README. The leak scanner lets that
one kind of GitHub address through (a random id that names no one) and still refuses every other GitHub address.

It uses only invented data (Pat Example and friends), calls no model and sends nothing anywhere. Before each screenshot it checks
the page for a file path, this computer's names, your user name and a network name, and stops if one is there; pages that show
paths (Setup) are not in the video. The output stays in `build/demo-video/` (the `midstory-demo.mp4` and the frames it was made
from), which git ignores. The tests cover the scenes, the check, the window frame, the clip handling, the `ffmpeg` commands and the
recorder's loop, but never render the whole video or use a microphone.

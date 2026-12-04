# The Lookout's look: a pocket organizer

This is the Lookout's look. Its pages have it, and themes are picked in Setup, under Theme.

## The reference

The reference is [`organizer-mockup.html`](organizer-mockup.html) (the approved "09c Pocket organizer"): open it in a browser from
this folder. The product copies its look, not its inline style and script; the Lookout's own rules still hold (no inline scripts
or styles, nothing from the web). The code will be `midstory/lookout/render.py` (markup), `midstory/lookout/static/lookout.css`,
`lookout.js` and `midstory/lookout/live.py` (what the status line shows).

## The idea

A cheap pocket organizer (a PDA) trying hard to be the dream one: a faint-grid LCD with a title tab, checkbox rows and rounded
outlined buttons, and under it a dark strip of four round-icon page buttons. The owl lookout lives on in LCD pixels.

Top to bottom, on every width:

1. **The title tab** with the clock: the page's name in a dark tab at the left, the time at the right, a rule under both.
2. **The status line:** one quiet line (see Rules).
3. **The page:** one screen of content on the LCD.
4. **The strip:** four buttons fixed to the bottom of the screen: Waiting, Today, Changes, More.

That is the phone layout, and it fills the width. On a computer the same pages become a companion window, with the four buttons
down the left (see "On a computer" below).

**No battery icon.** The mockup draws one beside the clock as decoration. The product leaves it out: the Lookout does not know a
battery level, and the status rules say never guess.

## Rules

- **No sound anywhere,** no glow, no scanlines.
- **The script is optional.** Every page works without it. It does F1 to F4 for the four buttons, PageUp and PageDown between
  waiting cards, a pressed class on buttons while a pointer is down, and a preview of the theme you choose (only Save keeps
  it). After a theme is chosen, the arrow keys step through the themes, wrapping at the ends; the script moves the choice
  itself, because Safari on a Mac doesn't focus a clicked radio button. Saving the theme needs no script. It makes no network calls and keeps
  nothing.
- **Safari 17.0 must run it** (the Mac and iPhone apps show these pages in a web view): colours that follow the system use
  `prefers-color-scheme`, never `light-dark()`. (`color-mix()` is fine.)
- **Before a device is paired there is no live state:** the pair page and the not-paired page get the look with bare chrome, like
  the first-run pages: the screen and the title tab only, with no clock, status line, strip, counts or owl, and the filled button
  on the pair page. An unpaired device may load the style sheet and the three fonts, nothing else: they are the same fixed files
  for everyone and hold no data. The script, the manifest and the icons stay behind pairing.
- **The page buttons are the one thing fixed to an edge:** the bottom on a phone, the left on a computer. On a phone the strip
  pads itself with the bottom safe-area inset (`env(safe-area-inset-bottom)`), and the page leaves room for it, so nothing hides
  under it.
- **The status line is quiet,** as `CONTRACTS.md` asks of status.
  - While all is well it is one pale line: "Timer · Lookout · Claude". No ticks shouting "fine".
  - The item that needs a look becomes a dark ink block with the problem in words ("Timer stopped. Nothing has run since
    06:30.") and a link to Status.
  - A state that is not known cheaply shows as "--" and never guesses.
  - It is worked out once per request from what the Status page already computes, as the console look's lamps were.
- **Asks waiting** show on Waiting's button (as its count) and in the title tab, not as a lamp.
- **A blocking ask** is one a job is stopped on (it lights the ASKS lamp red in the console look). It adds a fourth item to the
  status line, only while one exists: a dark ink block in words, "A job is waiting on you" (or "2 jobs are waiting on you").
  Waiting's cards and list rows carry no decorative box and no "!" (removed 12-04, the maintainer's choice): nothing on a card
  looks pressable unless it is, and a mark on every card singles nothing out.
- **Waiting is one card at a time:**
  - "1 of 2" (`/?n=N`, clamped), the question, its changes, Prev and Next. The next card shows dimmed under the current one.
  - The changes list is open when it is 20 lines or fewer, else collapsed.
  - The suggested option is the filled button.
  - "Or write a reply" is a text line with a Send button.
  - After an answer the page shows the first card still waiting.
  - `/?ask=<id>` opens that card; an id that is not waiting shows the first.
- **A card says who it is from by name:** the module's name as the Jobs page shows it ("from Meeting notes"), "from Midstory" for
  the kernel's own questions, and the id only when no module matches. The desktop list says the same ("Meeting notes · 8:35").
- **Changes in a monochrome LCD:** an addition is a bold "+", a removal is "−" with the text struck through. No red or green.
- **The owl** has three states: awake while anything waits, asleep with "All clear. The lookout is napping." when nothing does,
  and happy on the page shown right after an answer succeeded. It is drawn in square cells of the ink colour and is decorative
  (`aria-hidden`).
- **Nothing runs off a card.** `tests/test_layout.py` opens every page at 320, 375, 390 and 1280 px and fails if text runs past
  its bordered box or the page scrolls sideways.

## The four buttons and More

- **Waiting, Today, Changes, More.** `aria-current="page"` marks the current one. Waiting shows its count while anything waits.
  F1 to F4 press them in that order (with the script). A page that lives under More (Status, Jobs and so on) lights More.
- **More** lists Status, Jobs, Sources, Privacy and Setup, and Voice when the voice notes page is on.
- **In an app's own web view** (the `browser` device that is a page-code child of an app device), More also lists **Record** and
  **Settings** at the top, linking to `/app/record` and `/app/settings`. The app intercepts both and opens its native screens.
  No other browser sees them, and the Lookout answers 404 on those paths.

## Status on a phone

- The Jobs table is for a wide screen. At 600px and narrower each job is a block: its id on its own line, then state, last run and
  failures in a row, so no word is split.

## Checklist lines on Today

- **The cards leave out what they repeat.** The Commitments and Daily note cards drop the note's first `#` heading (the card has its
  own title; a daily note's is the date) and any heading with nothing under it before the next heading of the same or a higher
  level.

- **A real checkbox.** A checklist line in Commitments or the daily note starts with a box that is a button (44 by 44 points to
  tap, no script). Empty when open, filled with a check when done; drawn in CSS in the ink colour (no glyph from the pixel font).
  Its name says what it does: "Tick: <the line>" or "Untick: <the line>". A checklist line with no id shows a read-only box.
- **Done lines stay.** A ticked line stays where it is, struck through in the normal ink (readable, never faded). Nothing moves,
  hides or tidies away. The maintainer's reason: seeing a list of ticked-off items is the reward, and making done items disappear
  is much less rewarding.
- **"Add a note" follows the words.** The small link sits at the end of the line's text, as on a plain list line, never in a
  column of its own (that squeezed it off the card at phone width). A done line's strike-through doesn't cross it.

## On a computer: the companion window

The phone layout stays as it is. A computer gets a **companion window**, like the desktop programs old pocket organizers came
with: the same buttons and screen, using the width. The maintainer chose it on 12-03. A drawing of the whole device on a desk
was considered and turned down; don't add anything like it.

- **The switch is at about 900px** of window width (`@media (min-width:900px)`), in CSS alone, from the same markup. Below it,
  the phone layout runs unchanged, with the strip at the bottom.
- **At 900px and wider,** the four round-icon buttons (Waiting with its count, Today, Changes, More; the current one lit) run
  **down the left** of the window, labels under the icons, and the screen fills the rest with a rounded top-left corner. The
  title tab, the clock (with the day, "Wed 3 Dec · 8:35") and the quiet status line stay across the top of the screen.
- **Waiting has two panes.** Left, about 330px: one row per waiting card (question, source, time; the open one drawn in ink),
  each row a link to that card (`/?n=N`, so it works without the script), then, only when the Lookout has them at hand, an
  "Answered today" list, and the owl. Right: the open card in full, its changes open under the same 20-line rule as the phone,
  "Or write a reply", the option buttons, and Prev and Next. One card is open at a time. With nothing waiting, the sleeping
  owl and "All clear. The lookout is napping." sit centred in the screen.
- **Every other page is one column,** up to about 820px wide, centred in the screen.
- **The window's own title bar is the computer's,** not the page's: the page does not draw one.
- **A job's state buttons sit in one row** that wraps on a narrow screen, and there is no button for the state the job is already
  in (its "State:" line says it); the suggested one stays filled.
- **Times are said as a person says them:** "Runs Mondays at 8:00. Next: Monday 7 December at 8:00." / "Next: tomorrow at 7:45."
  ("today", "tomorrow", else weekday and date). The zone's name appears once, in brackets, only when it differs from the
  computer's. Changes show their time in the home's zone, with the module's name and "1 file" or "2 files".
- **The clock keeps time:** the page script redraws it once a minute in the Lookout's zone (`data-zone`), in the server's format.
  Only a clock that shows the real time carries `data-zone`; the demo's fixed story time (the video, the README pictures) stays
  as served.
- Every theme works in the companion layout with the same colours, so the contrast table has no new pairs.

## Colour and themes

Every colour is a **role variable on the organizer's root element**, so a theme only resets variables and no rule changes:

| Variable | Colours |
|---|---|
| `--ink` | text, borders, filled buttons, the title tab |
| `--ink-2` | quieter text: the status line, secondary text, placeholders |
| `--screen` | the LCD, and the text on anything filled with ink |
| `--strip` | the strip's background |
| `--strip-ink` | the strip's labels and icons |
| `--strip-on` | the current button's label, and the count badge's fill |
| `--grid` | the faint grid lines on the LCD |
| `--tint` | the card fill, laid over `--screen` |

### The themes

Five themes, colours only, plus **"Match the system"**, the default. Layout and fonts never change with a theme.

| Variable | Classic | Backlight | Paper | Night | Amber |
|---|---|---|---|---|---|
| `--ink` | `#22281E` | `#0D2B27` | `#1C1C1A` | `#C9D8BE` | `#FFB238` |
| `--ink-2` | `#3A4434` | `#1D4A43` | `#4A4A44` | `#A9BB9D` | `#D99A32` |
| `--screen` | `#C7CDBE` | `#9EE6D2` | `#F3F0E6` | `#151A14` | `#1A140C` |
| `--strip` | `#2C3128` | `#143530` | `#2A2925` | `#2C3629` | `#33281A` |
| `--strip-ink` | `#C9CFBF` | `#A9D8CB` | `#C9C6BB` | `#A6B69D` | `#C99A52` |
| `--strip-on` | `#E4E9DB` | `#E2F7F0` | `#F3F0E6` | `#DCE8D2` | `#FFD08A` |
| `--grid` | `rgba(34,40,30,0.035)` | `rgba(13,43,39,0.04)` | `rgba(28,28,26,0.03)` | `rgba(201,216,190,0.04)` | `rgba(255,178,56,0.04)` |
| `--tint` | `rgba(255,255,255,0.12)` | `rgba(255,255,255,0.16)` | `rgba(255,255,255,0.5)` | `rgba(255,255,255,0.04)` | `rgba(255,178,56,0.05)` |

- **Match the system** is Classic in light mode and Night in dark mode, through `prefers-color-scheme`. The dark-mode block of
  "Match the system" must equal Night's values, variable for variable (the test checks that too).
- **The theme is one setting for the whole Lookout,** shared by every paired device. Only "Match the system" differs by device,
  because each device follows its own light or dark mode.
- **It is picked in Setup,** as a radio list with a swatch for each. A paired phone may change it, because it only changes how
  things look (`CONTRACTS.md` section 5).
- The per-card colours of the console look are gone: themes replace them.

### The contrast rule

**Every pair below must be 4.5:1 or more in every one of the five themes, and a test keeps it so.** Contrast is the WCAG ratio of
the two colours after any see-through colour is blended over `--screen`, as the mockup's script does: a colour with alpha `a`
over a background `b` is `colour × a + b × (1 − a)`, per channel, before the ratio is taken.

| # | Pair | Text | Background |
|---|---|---|---|
| 1 | Ink on screen (text, borders) | `--ink` | `--screen` |
| 2 | Screen on ink (filled buttons, title tab, problem block) | `--screen` | `--ink` |
| 3 | Quiet ink on screen (secondary text, status line, placeholders) | `--ink-2` | `--screen` |
| 4 | Ink on card | `--ink` | `--tint` over `--screen` |
| 5 | Quiet ink on card | `--ink-2` | `--tint` over `--screen` |
| 6 | The dimmed second card (drawn at 85% opacity, so its text is `--ink` mixed 85% into `--screen`) | `--ink` at alpha 0.85 over `--screen` | `--screen` |
| 7 | Strip labels and icons on the strip | `--strip-ink` | `--strip` |
| 8 | The current button's label on the strip | `--strip-on` | `--strip` |
| 9 | Strip on the count badge | `--strip` | `--strip-on` |

Each theme's lowest figure, from the mockup's table: Classic 6.28, Backlight 6.96, Paper 7.82, Night 5.88, Amber 5.64. (Computed
again from the values above when this page was written; they match.) A new theme or a changed value must keep every pair at 4.5
or more.

## What is retired

These went when the organizer pages landed (the code, and the console look's page, with them):

- the DOS screen and its 16 colours; VT323 and Archivo Narrow;
- the page keys at the top, and the rule that nothing is fixed and nothing is at the bottom;
- the four annunciator lamps;
- the card colours: the `[▒]` box, `/colors`, `/colors.css`, `POST /colors` and `midstory/lookout/colors.py`. An old
  `<home>/state/card-colors.json` is left alone and ignored; it is never deleted.

## The apps

- **The iPhone app** shows these pages in its web view, with Record and Settings at the top of More (above).
- **The Mac app's own windows** get the same palette, fonts and themes.
- **The Watch** keeps the watch's standard look.

## Type

- **DotGothic16** only for large display text: the open question's title and the empty state's headline, at **24px on a phone
  and 32px in a wide window**. Those are sizes where its dots land on whole screen pixels; never between 16 and 24, never smaller.
- **Atkinson Hyperlegible** (400 and 700) for everything else, at 13px or more; body text is 15px. The title tab, the clock,
  headings, dialog titles, buttons, the `!` marks and the count badges are in 700 (about 18px for the tab and headings, 17px for
  buttons, 16px for the clock and the badges).
- **Fallbacks:** the DotGothic16 subset has no check mark and no small pointing triangles; those fall back to Atkinson or the
  computer's own font.

Both are from Google Fonts, under the SIL Open Font License 1.1, and neither names a Reserved Font Name. Each licence file ships
beside its font, unchanged. They are served from a fixed list of names (`render.STATIC`), never a path built from the request.
Nothing loads from the web. The files, and how DotGothic16 was cut down, are in
[`midstory/lookout/static/fonts/README.md`](../../midstory/lookout/static/fonts/README.md).

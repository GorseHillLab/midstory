# The Lookout's look: a pocket organizer

This is the look the Lookout is moving to. Until its pages land (roadmap phase 4) the Lookout still shows the console look, whose
rules are in [`console-look.md`](console-look.md).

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

On a computer the organizer is centred, up to about 760px wide, with the strip under it. On a phone it fills the width.

**No battery icon.** The mockup draws one beside the clock as decoration. The product leaves it out: the Lookout does not know a
battery level, and the status rules say never guess.

## Rules

- **No sound anywhere,** no glow, no scanlines.
- **The script is optional.** Every page works without it. It does F1 to F4 for the four buttons, PageUp and PageDown between
  waiting cards, a pressed class on buttons while a pointer is down, and applying a chosen theme at once. A form saves the theme
  without it. It makes no network calls and keeps nothing.
- **Safari 17.0 must run it** (the Mac and iPhone apps show these pages in a web view): colours that follow the system use
  `prefers-color-scheme`, never `light-dark()`. (`color-mix()` is fine.)
- **Before a device is paired there is no live state:** the pair page and the not-paired page stay plain, with no style sheet.
  The first-run pages get the look with bare chrome: the screen and the title tab only, with no status line, no strip, no counts
  and no owl. The static files are served exactly where `lookout.css` always was, behind the same gates.
- **The strip is the one thing fixed to an edge** (the bottom). It pads itself with the bottom safe-area inset
  (`env(safe-area-inset-bottom)`), and the page leaves room for it, so nothing hides under it.
- **The status line is quiet,** as `CONTRACTS.md` asks of status.
  - While all is well it is one pale line: "Timer · Lookout · Claude". No ticks shouting "fine".
  - The item that needs a look becomes a dark ink block with the problem in words ("Timer stopped. Nothing has run since
    06:30.") and a link to Status.
  - A state that is not known cheaply shows as "--" and never guesses.
  - It is worked out once per request from what the Status page already computes, as the console look's lamps were.
- **Asks waiting** show on Waiting's button (as its count) and in the title tab, not as a lamp.
- **A blocking ask** is one a job is stopped on (it lights the ASKS lamp red in the console look). It adds a fourth item to the
  status line, only while one exists: a dark ink block in words, "A job is waiting on you" (or "2 jobs are waiting on you"). The
  "!" box on each card marks a card that needs an answer, on every card; it is not the blocking signal.
- **Waiting is one card at a time:**
  - "1 of 2" (`/?n=N`, clamped), the question, its changes, Prev and Next. The next card shows dimmed under the current one.
  - The changes list is open when it is 20 lines or fewer, else collapsed.
  - The suggested option is the filled button.
  - "Or write a reply" is a text line with a Send button.
  - After an answer the page shows the first card still waiting.
  - `/?ask=<id>` opens that card; an id that is not waiting shows the first.
- **Changes in a monochrome LCD:** an addition is a bold "+", a removal is "−" with the text struck through. No red or green.
- **The owl** has three states: awake while anything waits, asleep with "All clear. The lookout is napping." when nothing does,
  and happy on the page shown right after an answer succeeded. It is drawn in square cells of the ink colour and is decorative
  (`aria-hidden`).

## The four buttons and More

- **Waiting, Today, Changes, More.** `aria-current="page"` marks the current one. Waiting shows its count while anything waits.
  F1 to F4 press them in that order (with the script). A page that lives under More (Status, Jobs and so on) lights More.
- **More** lists Status, Jobs, Sources, Privacy and Setup, and Voice when the voice notes page is on.
- **In an app's own web view** (the `browser` device that is a page-code child of an app device), More also lists **Record** and
  **Settings** at the top, linking to `/app/record` and `/app/settings`. The app intercepts both and opens its native screens.
  No other browser sees them, and the Lookout answers 404 on those paths.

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

When the organizer pages land, these go (the code and the console look's page, `console-look.md`, with them):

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

- **DotGothic16** only for headings, numbers and buttons, at 16px or more, never smaller.
- **Atkinson Hyperlegible** (400 and 700) for everything else, at 13px or more; body text is 15px.
- **Fallbacks:** the DotGothic16 subset has no check mark and no small pointing triangles; those fall back to Atkinson or the
  computer's own font.

Both are from Google Fonts, under the SIL Open Font License 1.1, and neither names a Reserved Font Name. Each licence file ships
beside its font, unchanged. They are served from a fixed list of names (`render.STATIC`), never a path built from the request.
Nothing loads from the web. The files, and how DotGothic16 was cut down, are in
[`midstory/lookout/static/fonts/README.md`](../../midstory/lookout/static/fonts/README.md).

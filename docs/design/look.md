# The Lookout's look: an 80s control console

The reference is [`console-mockup.html`](console-mockup.html): open it in a browser from this folder. The product copies its
look, not its inline style and script; the Lookout's own rules still hold (no inline scripts or styles, nothing from the web).
The code is `midstory/lookout/render.py` (markup), `midstory/lookout/static/lookout.css`, `lookout.js` and
`midstory/lookout/live.py` (what the lamps show).

## The idea

A console at a desk. Top to bottom, on every width:

1. **The header panel:** a black "MIDSTORY LOOKOUT" plate and four annunciator windows.
2. **PAGE SELECT:** one square, illuminated pushbutton per page, with deep travel (it presses down 7px). 8 keys, or 9 when
   the Voice notes page is on; 8 or 9 across when wide, 4 or 3 across on a phone, so none is cut off.
3. **The monitor:** a bezel holding a DOS text-mode screen with a grey title bar ("MIDSTORY │ PAGE", the date and time), grey
   dialogs with double white frames and hard black shadows, black lists, green buttons that press into their shadow, and the
   owl at the bottom right.

## Rules

- **Nothing is fixed and nothing is at the bottom.** No bar sticks to the screen's edge; the page keys are at the top. The CSS
  never uses `position:fixed`.
- **No sound anywhere,** no glow, no scanlines.
- **Dark-board annunciators.** A real panel is quiet unless something matters, as `CONTRACTS.md` asks of status. The four
  lamps (TIMER, LOOKOUT, CLAUDE, ASKS) stay **unlit** while all is well, with the legend and the state still readable
  ("RUNNING", "ONLINE"). A lamp lights **amber** when something needs a look (ASKS while anything waits) and **red** when
  something is wrong (a blocking ask, a failing timer, no `claude` command). No lamp is ever green. A state that is not known
  cheaply shows unlit with "--": a lamp never guesses. They are worked out once per request from what the Status page already
  computes.
- **The page keys:** the current page's key is lit white; Waiting is lit amber, with its count, while anything waits.
  `aria-current="page"` marks the current one. F1 to F9 follow the keys (with the script).
- **Waiting is one work order at a time:** "Work order N of M" (`/?n=N`, clamped), the question, its changes as a black list
  (open when it is 20 lines or fewer, else collapsed), option buttons (the suggested one white-lettered, every button's first letter
  highlighted), "> Or write a reply_", and teal Prev and Next. After an answer the page shows the first order still waiting.
- **The owl** is the lookout: awake `(O,O)` while anything waits, asleep `(-,-)` with "zZ" and "All clear. The lookout is
  napping." when nothing does, `(^,^)` on the page shown right after an answer succeeded. It blinks with a CSS animation (none
  under `prefers-reduced-motion`). It is decorative (`aria-hidden`) apart from a button that, with the script, says "Hoo."
  for a second.
- **Before a device is paired there is no live state:** the pair page and the not-paired page are standalone and have no
  style sheet. The first-run pages get the look with bare chrome (the plate and the screen: no annunciators, page keys, counts
  or owl). The static files are served exactly where `lookout.css` always was, behind the same gates.
- **The script is optional.** Every page works without it. It does F-keys, PageUp and PageDown between work orders, a pressed
  class on keys and buttons while a pointer is down, and the owl's "Hoo.". It makes no network calls and keeps nothing.
- **Safari 17.0 must run it** (the Mac and iPhone apps show these pages in a web view): panel colours use
  `prefers-color-scheme`, never `light-dark()`.

## Colour

Panel colours (the plates, keys, annunciators and the desk) follow light and dark mode. **The screen keeps its own scheme**,
the DOS blue with grey dialogs and green buttons, in every mode.

Every screen colour is a **role variable on the screen element** (`.crt`), so a new scheme only resets variables and no rule
changes: `--s-*` the screen, `--b-*` the title bar, `--d-*` dialogs, `--l-*` black lists (and the diff colours `--l-del`,
`--l-add`), `--t-*` buttons, `--n-*` the Prev and Next buttons, `--e-*` error boxes, `--in-*` input lines, and `--sh`, `--tsh`
for the shadows. The left of the title bar has an empty `bar-slot`, kept free for the card colours.

## Type

- **VT323** for the screen. It is a VGA text-mode style font; it has no box-drawing, block or arrow characters, so those few
  fall back to the computer's own monospace font (Menlo, "DejaVu Sans Mono", monospace).
- **Archivo Narrow** (variable weight, used at 700) for engraved legends: the plates, keys and annunciators (fallback
  "Arial Narrow", sans-serif).

Both are from Google Fonts, unchanged except for conversion to WOFF2, under the SIL Open Font License 1.1. They are in
`midstory/lookout/static/fonts/`, each with its licence file, which must ship with it. They are served from a fixed list of
names (`render.STATIC`), never a path built from the request. Nothing loads from the web.

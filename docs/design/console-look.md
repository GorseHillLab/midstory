# The Lookout's look: an 80s control console

The console look is what the Lookout shows until the organizer look's pages land (roadmap phase 4); this page is retired then.
The organizer look's rules are in [`look.md`](look.md).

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
  class on keys and buttons while a pointer is down, the owl's "Hoo.", holding the `[▒]` box 0.7 s to reset colours, and putting
  the page's name back in the title bar after a colour change. It makes no network calls and keeps nothing.
- **Safari 17.0 must run it** (the Mac and iPhone apps show these pages in a web view): panel colours use
  `prefers-color-scheme`, never `light-dark()`.

## Colour

Panel colours (the plates, keys, annunciators and the desk) follow light and dark mode. **The screen keeps its own scheme**,
the DOS blue with grey dialogs and green buttons, in every mode.

Every screen colour is a **role variable on the screen element** (`.crt`), so a new scheme only resets variables and no rule
changes: `--s-*` the screen, `--b-*` the title bar, `--d-*` dialogs, `--l-*` black lists (and the diff colours `--l-del`,
`--l-add`), `--t-*` buttons, `--n-*` the Prev and Next buttons, `--e-*` error boxes, `--in-*` input lines, and `--sh`, `--tsh`
for the shadows.

### Card colours

A person can colour the screen. The **`[▒]` box** at the left of the title bar (the `bar-slot`) rolls a new scheme; the title
bar then reads "COLORS 4E" for a moment (the screen's DOS attribute byte: background, then text, in hex; 4E is yellow on red).
Holding the box 0.7 s (with the script) puts the standard colours back. Without the script, Setup lists every coded source and
page with a Reset button each, and a "Reset all".

- **A card's colours follow its source** (the maintainer's choice of 12-02). Colour one card from a job and every later card from
  that job arrives in the same colours, on every device. The key is `from:<module>` on Waiting (the work order's `module`: a job's
  id, `kernel` for the kernel's questions, `midstory` for its own cards, `commitments` for reword cards) and `page:<name>` on
  every other page (`waiting` when nothing waits, `today`, `status`, `changes`, `jobs`, `sources`, `privacy`, `setup`, `voice`;
  a note's page shares Today's). A key must match `^(from:[A-Za-z0-9][A-Za-z0-9_.-]{0,59}|page:[a-z]{1,20})$` and the page name
  must be a real page; anything else is refused and nothing is written.
- **The roll** (`midstory/lookout/colors.py`, ported from the mockup): the 16 CGA colours; screen, title bar, dialog, list,
  button and input backgrounds only from the first 8, as text mode allowed; text at a contrast of 4.5 or more, accents 3 or more,
  frames 2. Every pair is checked by the roll itself. The error box keeps a red background in every scheme (only its text is
  rolled).
- **Where it is stored:** `<home>/state/card-colors.json`, written atomically, at most 200 keys (a new key is refused at the
  cap; a key that has colours can still be rolled or reset). A missing, unreadable, oversized or tampered file (unknown roles,
  values outside 0 to 15, a light background, a bad key) gives standard colours for that key and never an error page.
- **How it reaches the page:** `/colors.css`, behind the same gate as `lookout.css`, with one rule per saved key,
  `.cc-<first 12 hex of sha256(key)>{--s-bg:#…;…}`, every value looked up in the 16-colour table. The raw key never appears in it.
  The screen element carries the class for what it shows, and the layout links the sheet after `lookout.css`. No inline style.
- **Changing it** is `POST /colors` with the page's form token and `key` and `do` (`roll`, `reset`, or `reset-all`), then a
  redirect to a fixed local page. It is a display preference, so a paired phone may do it (`CONTRACTS.md` section 5).

### The app's own keys

For a request from an app's own web view (the `browser` device that is a page-code child of an app device) the header panel shows
two more pushbuttons, RECORD and SETTINGS, linking to `/app/record` and `/app/settings`. The app intercepts both and opens its
native screens (the iPhone app shows this console with no bottom tab bar). No other browser sees them, and the Lookout answers
404 on those paths. `/?ask=<id>` opens that work order on Waiting; an id that is not waiting shows the first.

## Type

- **VT323** for the screen. It is a VGA text-mode style font; it has no box-drawing, block or arrow characters, so those few
  fall back to the computer's own monospace font (Menlo, "DejaVu Sans Mono", monospace).
- **Archivo Narrow** (variable weight, used at 700) for engraved legends: the plates, keys and annunciators (fallback
  "Arial Narrow", sans-serif).

Both are from Google Fonts, unchanged except for conversion to WOFF2, under the SIL Open Font License 1.1. They are in
`midstory/lookout/static/fonts/`, each with its licence file, which must ship with it. They are served from a fixed list of
names (`render.STATIC`), never a path built from the request. Nothing loads from the web.

# Fonts the Lookout ships

All are from the Google Fonts collection and under the SIL Open Font License 1.1; each licence sits beside its font and must
ship with it, unchanged. None of these licences names a Reserved Font Name. Each font is unchanged except for conversion to
WOFF2, apart from DotGothic16, which is cut down to Latin letters and a few symbols to keep it small (from about 2 MB to 17 KB).

| File | Font | Used for | Licence |
|---|---|---|---|
| `VT323-Regular.woff2` | VT323, a VGA text-mode style screen font | the console look's screen: text, dialogs, lists, buttons | `OFL-VT323.txt` |
| `ArchivoNarrow-Variable.woff2` | Archivo Narrow (variable weight) | the console look's engraved legends: plates, page keys, annunciators | `OFL-ArchivoNarrow.txt` |
| `DotGothic16-Regular.woff2` | DotGothic16, a dot-matrix style font (Latin subset) | the organizer look (09c): headings, numbers and buttons, at 16px and up | `OFL-DotGothic16.txt` |
| `AtkinsonHyperlegible-Regular.woff2`, `AtkinsonHyperlegible-Bold.woff2` | Atkinson Hyperlegible, made for easy reading | the organizer look (09c): all other text, at 13px and up | `OFL-AtkinsonHyperlegible.txt` |

The Lookout serves its fonts from `/static/fonts/`; nothing is loaded from the web. VT323 has no box-drawing, block or arrow
characters, so those few fall back to the computer's own monospace font. DotGothic16's subset has no check mark or the small
pointing triangles; those fall back the same way.

The organizer look's fonts are not served yet: the reference mockup (`docs/design/`) loads them from this folder, and the
Lookout starts serving them when its pages move to that look.

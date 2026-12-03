# Fonts the Lookout ships

All are from the Google Fonts collection and under the SIL Open Font License 1.1; each licence sits beside its font and must
ship with it, unchanged. None of these licences names a Reserved Font Name. Each font is unchanged except for conversion to
WOFF2, apart from DotGothic16, which is cut down to Latin letters and a few symbols to keep it small (from about 2 MB to 17 KB).

| File | Font | Used for | Licence |
|---|---|---|---|
| `DotGothic16-Regular.woff2` | DotGothic16, a dot-matrix style font (Latin subset) | the organizer look: headings, numbers and buttons, at 16px and up | `OFL-DotGothic16.txt` |
| `AtkinsonHyperlegible-Regular.woff2`, `AtkinsonHyperlegible-Bold.woff2` | Atkinson Hyperlegible, made for easy reading | the organizer look: all other text, at 13px and up | `OFL-AtkinsonHyperlegible.txt` |

The Lookout serves these three files from `/static/fonts/`, by exact name (`render.STATIC`); nothing is loaded from the web, and
the licence files are not served. DotGothic16's subset has no check mark or small pointing triangles; those fall back to
Atkinson Hyperlegible or the computer's own font. The console look's two fonts (VT323 and Archivo Narrow) are gone with that look.

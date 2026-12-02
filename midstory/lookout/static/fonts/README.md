# Fonts the Lookout ships

Both are from the Google Fonts collection, unchanged except for conversion to WOFF2, and both are under the SIL Open Font
License 1.1; each licence sits beside its font and must ship with it, unchanged.

| File | Font | Used for | Licence |
|---|---|---|---|
| `VT323-Regular.woff2` | VT323, a VGA text-mode style screen font | the screen: text, dialogs, lists, buttons | `OFL-VT323.txt` |
| `ArchivoNarrow-Variable.woff2` | Archivo Narrow (variable weight) | engraved legends: plates, page keys, annunciators | `OFL-ArchivoNarrow.txt` |

The Lookout serves them from `/static/fonts/`; nothing is loaded from the web. VT323 has no box-drawing, block or arrow
characters, so those few fall back to the computer's own monospace font.

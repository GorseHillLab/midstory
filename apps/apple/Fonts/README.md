# Fonts the Apple apps ship

The organizer look's two fonts, as TrueType files for the Mac and iPhone apps' own screens. They are the same fonts the Lookout
serves (`midstory/lookout/static/fonts/`), converted from WOFF2 to TTF and otherwise unchanged; DotGothic16 is the same Latin
subset. Both are under the SIL Open Font License 1.1, with no Reserved Font Name. Each licence sits beside its font and must ship
with it, unchanged, inside the app.

| File | Font | Used for | Licence |
|---|---|---|---|
| `DotGothic16-Regular.ttf` | DotGothic16 (Latin subset) | headings, numbers and buttons, at 16 points and up | `OFL-DotGothic16.txt` |
| `AtkinsonHyperlegible-Regular.ttf`, `AtkinsonHyperlegible-Bold.ttf` | Atkinson Hyperlegible | all other text, at 13 points and up | `OFL-AtkinsonHyperlegible.txt` |

The rules for using them are in `docs/design/look.md`.

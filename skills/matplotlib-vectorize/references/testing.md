# Verify and test

## Verify an edit session
1. Render the document and the output of the plot script on the same full canvas at the same resolution. Do not
   crop to the ink.
   - VectorCraft: `vectorcraft-cli convert figures/<stem>.vectorcraft x.png --ppi 200 --background white`.
   - Inkscape: `inkscape figures/<stem>.svg --export-type=png --export-dpi=200 --export-area-page --export-background=white`.
   - matplotlib: `savefig(dpi=200)` without a tight crop.
2. Compare the ink in the two directions: each inked pixel must be within 2 px of ink in the other image.
3. Expect approximately 0.1 to 0.2 % of the ink to differ because of font rendering.

## Tests without the GUI
`FIGSYNC_NOGUI=1 python plot_x.py --edit` writes the document only. Then simulate the edits, pull and run again:
```bash
# VectorCraft: the options run in sequence, thus put --commands before --export
vectorcraft-cli run --in figures/<stem>.vectorcraft --commands steps.json --export figures/<stem>.vectorcraft
# Inkscape 1.2+: actions on the SVG, then save it over the document
inkscape figures/<stem>.svg --actions="select-by-id:<name>;transform-rotate:20;transform-translate:10,5;select-clear;export-plain-svg;export-filename:out.svg;export-do"
python scripts/figsync.py pull figures/<stem>.figsync.json
python plot_x.py
```
- Object ids are in `figures/<stem>.figsync.json` → `ref[<name>]`: `.id` is the group, `.leaves` are the drawn
  elements. The ids do not change between saves.
- VectorCraft steps: `object.move {ids, dx, dy}`, `object.rotate {ids, angle}` (degrees counter-clockwise),
  `object.scale {ids, sx, sy}` (%), `text.setText {id, text}`, `text.setStyle {ids, size, fill}`,
  `object.setProps {ids, visible}`, `edit.clear {ids}`, `text.create {x, y, text, size, color}`.
  `document.find {name}` matches substrings, thus filter by the exact name.
- Inkscape actions: `transform-translate` (px), `transform-rotate`, `transform-scale` (Inkscape 1.3 ignores factors
  that are not integers), `object-set-property:fill,#rrggbb` (a comma in the value breaks the action),
  `selection-hide`, `selection-unhide`, `delete-selection`. Inkscape has no action that draws a new object: write
  the new `<rect>` or `<text>` into the SVG, then save it with Inkscape.

---
name: matplotlib-vectorize
description: Use when the user wants to edit a matplotlib figure by hand in a vector editor (move, rotate, scale, recolour or retype labels, annotations, legends and panels; draw arrows, notes or shapes) and keep the Python plot script as the single source. figsync writes the figure as an editable document for VectorCraft, Inkscape or a different SVG editor (Illustrator, Affinity, Boxy SVG), with live text and each artist a named object. figsync syncs each save back into <stem>.edits.json, and the plot script applies this file on each run, also after the data changed. Deterministic round trip, no manual code edits. Triggers - "let me move the labels myself", "edit the figure by hand", "drag the annotations", "adjust label positions with the mouse", "fix overlapping labels by hand", "open the plot in a vector editor", "edit matplotlib output in Inkscape or Illustrator and keep the changes", "open the figure in Inkscape", "make the matplotlib figure editable", "sync my SVG edits back into the script", "interactive figure layout for a paper", "pylustrator alternative", "figsync", "matplotlib-vectorize".
---

# matplotlib-vectorize: hand edits in a vector editor, synced back into the plot script

The plot script stays the source. The edit file `<stem>.edits.json` is next to the plot script and keeps the hand
edits. Commit the edit file with the plot script. The plot script applies the edit file on each run, thus the edits
stay correct after the data changes. figsync is deterministic and uses no model. It reads the points of each object
from the saved document and calculates the exact affine transformation of each object.

Code: `scripts/figsync.py`. The docstring gives the details. figsync needs numpy, matplotlib and one vector editor.

## Vector editors

| `editor` | Document | Opens with | Read-back |
|---|---|---|---|
| `vectorcraft` | `figures/<stem>.vectorcraft` | `vectorcraft` | `vectorcraft-cli` (`VECTORCRAFT_CLI` if not on PATH) |
| `inkscape` | `figures/<stem>.svg` | `inkscape` | figsync parses the SVG |
| `svg` | `figures/<stem>.svg` | nothing: the user opens it | figsync parses the SVG |

- figsync uses `attach(..., editor=...)`, else `FIGSYNC_EDITOR`, else VectorCraft if its CLI is found, else Inkscape
  if `inkscape` is on PATH, else `svg`.
- `FIGSYNC_OPEN` sets a different command to open the document.
- For `svg`: tell the user to keep the element ids and to save as SVG to the same file. Inkscape SVG and plain SVG
  both work. We tested Inkscape 1.3. We did not test Illustrator, Affinity Designer and Boxy SVG.

## Set up a plot script
```python
import figsync                              # import figsync BEFORE you make the figure: it records the source line of each artist
...make fig...
figsync.attach(fig, HERE / "my-figure")     # after you make the figure, before you save it; one stem for each figure and each variant
fig.savefig(HERE / "my-figure.pdf")
```
A plain run applies the edit file (approximately 0.03 s) and does nothing more.

## Edit session
1. Run `python plot_x.py --edit`. Use `--edit=<stem name>` when the plot script makes more than one figure.
2. figsync writes the document (approximately 1 s), starts a watcher and opens the document in the vector editor.
   The watcher is a systemd user unit, else a background process. Ask before you close a window that the user has
   open.
3. The user edits the figure and saves (Ctrl+S).
4. figsync writes the edit file and draws the figure again (approximately 1 to 1.5 s from a pickled figure, else
   the plot script runs again). A desktop message and `figures/<stem>.figsync.log` show the result and the warnings.
5. Look at the output and do the checks of the figure.

## What syncs
- Move, rotation and uniform scale of each named object: texts, annotations with their box and leader, patches,
  lines, collections and images. figsync draws the leader of an annotation to its data point again.
- Move of whole panels and legends. Edit rounds compose exactly. The tolerance is 0.01 pt.
- Text content and text colour. Fill, stroke (with opacity) and stroke width.
- Deleted and hidden objects. The user can show a hidden object again (Layers panel, Inkscape Objects panel).
- New objects (text, lines, arrows, shapes, duplicates). figsync keeps them as overlays in figure points.
- Conflict rule: a retyped text or a colour that the user set stays only while the plot script makes the value that
  the user changed. When new data or a style change gives a different value, the plot script wins. figsync then
  removes the edit and shows a warning.

## What does not sync
figsync shows a warning for each of these changes. The document keeps the change, and figsync copies the previous
document to `figures/<stem>.prev.<suffix>`.

- figsync does not rotate or scale legends and whole panels. It applies their move only.
- figsync applies shear, non-uniform scale and mirror as the nearest rotation and uniform scale.
- figsync applies the move only for a path with a changed shape.
- figsync does not sync the move of one unnamed piece (one tick label, one spine), a colour change of part of a
  scatter, or the deletion of part of an object.
- figsync does not sync retyped mathtext or retyped text with path effects. Move, rotation and colour work.
- figsync does not sync new images, gradients and clip masks. New text in a font that matplotlib does not have
  uses the sans-serif font of matplotlib.
- SVG editors only: figsync keeps the end points of arcs in new paths, and does not sync text that flows into a
  frame.

## Names
- Panels: `panel-<letter>` (from the panel letter text), else `ax<i>`.
- Artists: the source line that makes the artist, and a counter (`panel-a.plot_x:3f2a91:2`). figsync hashes the
  code of the line, thus code that the user adds at a different line does not change the names.
- A `gid` that the plot script sets (without a dot) has priority. Set a `gid` on artists that a loop makes when the
  length of the loop can change.
- Each edit keeps the text of its object. When the name changes, the edit follows the text.
- Read each `figsync:` message. "skipped" or "applied by index" tells you that an edit can be on the wrong artist.

## Variants and copies
Use one stem for each variant (`HERE / f"fig-{variant}"`). Stems do not share edits.
`attach(..., copies=[(output, dest)])` copies changed outputs (for example into a slide deck) after each run, also
after each redraw of the watcher.

## Verify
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

Example: `examples/plot_demo.py`.

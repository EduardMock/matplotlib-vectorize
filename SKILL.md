---
name: matplotlib-vectorize
description: Use when the user wants to edit a matplotlib figure by hand in a vector editor (move, rotate, scale, recolour or retype labels, annotations, legends and panels; draw arrows, notes or shapes) and keep the Python plot script as the single source - figsync opens the figure as editable SVG in VectorCraft with live text and every artist a named object, and each save is synced back into <stem>.edits.json, which the script applies on every run, also after the data changed. Deterministic round trip, no manual code edits. Triggers - "let me move the labels myself", "edit the figure by hand", "drag the annotations", "adjust label positions with the mouse", "fix overlapping labels by hand", "open the plot in a vector editor", "edit matplotlib output in Inkscape or Illustrator and keep the changes", "make the matplotlib figure editable", "sync my SVG edits back into the script", "interactive figure layout for a paper", "pylustrator alternative", "figsync", "matplotlib-vectorize".
---

# matplotlib-vectorize: hand edits in VectorCraft, carried back into the plot script

The plot script stays the source. Hand edits live in `<stem>.edits.json` next to it (commit it with the script) and
are applied on every run, so they survive new data: a label moved by hand keeps its offset from its data point.
Everything is deterministic (no model in the loop): VectorCraft reports each object's points, figsync fits the exact
affine per object and stores it.

Code: `scripts/figsync.py` (docstring has the details). Needs numpy, matplotlib and VectorCraft with
`vectorcraft-cli` (set `VECTORCRAFT_CLI` if it is not on PATH; `FIGSYNC_OPEN` for the GUI command).

## Set up a plot script
```python
import figsync                              # import BEFORE building the figure: it records each artist's source line
...build fig...
figsync.attach(fig, HERE / "my-figure")     # after building, before saving; one stem per figure and per variant
fig.savefig(HERE / "my-figure.pdf")
```
A plain run applies the edits (about 0.03 s) and nothing else.

## Edit session
1. `python plot_x.py --edit` (`--edit=<stem name>` when the script builds several figures). It writes
   `figures/<stem>.vectorcraft` (about 1 s), starts a watcher (systemd user unit, else a background process) and
   opens the file in VectorCraft. Opening the GUI replaces nothing, but ask before closing a window the user has open.
2. The user edits and presses Ctrl+S. Each save rewrites `<stem>.edits.json` and redraws the figure (about 1.5 s from a
   pickled build, else the script reruns). Results and warnings appear as a desktop notification and in
   `figures/<stem>.figsync.log`.
3. Afterwards: look at the output and run the figure's checks.

## What syncs
- Move, rotation and uniform scale of every named object (texts, annotations with their box and leader, patches,
  lines, collections, images); the leader of an annotation is redrawn to its data point. Whole panels and legends:
  move only. Rounds compose exactly; tolerance 0.01 pt.
- Text content and colour; fill, stroke (with opacity) and stroke width; deleted and hidden objects (hidden ones can
  be switched on again in the Layers panel).
- Objects drawn new (text, lines, arrows, shapes, duplicates) as overlays in figure points.
- Conflict rule: a retyped text or hand-set colour holds only while the script still gives the value it was made on;
  when new data or a style change alters it, the script wins and the edit is dropped with a warning.

## What does not sync (a warning; the `.vectorcraft` keeps it, the previous one is copied to `.prev.vectorcraft`)
- Turning or scaling legends and whole panels; shear and non-uniform scale (applied as turn + uniform scale);
  reshaped paths (move only).
- Moving unnamed pieces alone (one tick label, a spine); recolouring part of a scatter; deleting part of an object.
- Retyping mathtext or text with path effects (move, turn and recolour work); new images, gradients, clip masks;
  new text in a font matplotlib lacks falls back to its sans-serif.

## Names
Panels `panel-<letter>` (from their panel letter text) else `ax<i>`; inside, each artist after the source line that
made it and a counter (`panel-a.plot_x:3f2a91:2`, the line's code hashed, so code inserted elsewhere renames nothing).
A `gid` set by the script (no dot) wins: give one to artists made in a loop whose length can change. Each edit
stores the text it was made on and follows it if a name changes. Read every `figsync:` message: "skipped" or
"applied by index" means an edit may sit on the wrong artist.

## Variants and copies
One stem per variant (`HERE / f"fig-{variant}"`); stems never share edits. `attach(..., copies=[(output, dest)])`
copies changed outputs (e.g. into a slide deck) after every run, including watcher redraws.

## Verify
Render the VectorCraft document and the script output on the same full canvas at the same resolution
(`vectorcraft-cli convert figures/<stem>.vectorcraft x.png --ppi 200 --background white`; matplotlib
`savefig(dpi=200)` without a tight crop) and compare ink both ways (each inked pixel within 2 px of ink in the
other). Never crop to the ink. Expect about 0.1-0.2 % from font rendering.

## Tests without the GUI
`FIGSYNC_NOGUI=1 python plot_x.py --edit` exports only. Simulate edits with the CLI and "save" by exporting over the
file, then pull and rerun:
```bash
vectorcraft-cli run --in figures/<stem>.vectorcraft --commands steps.json --export figures/<stem>.vectorcraft
python scripts/figsync.py pull figures/<stem>.figsync.json
python plot_x.py
```
Object ids: `figures/<stem>.figsync.json` → `ref[<name>].id` (ids persist across saves). Steps:
`object.move {ids, dx, dy}`, `object.rotate {ids, angle}` (deg counter-clockwise), `object.scale {ids, sx, sy}` (%),
`text.setText {id, text}`, `text.setStyle {ids, size, fill}`, `object.setProps {ids, visible}`, `edit.clear {ids}`,
`text.create {x, y, text, size, color}`. CLI options run in order: `--commands` before `--export`.
`document.find {name}` matches substrings: filter by exact name.

Example: `examples/plot_demo.py`.

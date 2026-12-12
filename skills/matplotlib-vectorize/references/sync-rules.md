# What syncs and what does not sync

## Synced
- Move, rotation and uniform scale of each named object: texts, annotations with their box and leader, patches,
  lines, collections and images. figsync draws the leader of an annotation to its data point again.
- Move of whole panels and legends. Edit rounds compose exactly. The tolerance is 0.01 pt.
- Text content and text colour. Fill, stroke (with opacity) and stroke width.
- Deleted and hidden objects. The user can show a hidden object again (Layers panel, Inkscape Objects panel).
- New objects (text, lines, arrows, shapes, duplicates). figsync keeps them as overlays in figure points.
- Conflict rule: a retyped text or a colour that the user set stays only while the plot script makes the value that
  the user changed. When new data or a style change gives a different value, the plot script wins. figsync then
  removes the edit and shows a warning.

## Not synced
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

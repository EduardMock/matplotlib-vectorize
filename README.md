<p align="center"><img src="docs/logo.svg" width="128" alt="matplotlib-vectorize logo"></p>

# matplotlib-vectorize

Edit a matplotlib figure by hand in a vector editor. The Python plot script stays the source.

Move, rotate, scale, recolour and retype labels, annotations, legends and whole panels with the mouse. Draw arrows
and notes. figsync syncs each change back into the plot script. The round trip between matplotlib and the vector
graphics editor (SVG) is reproducible and deterministic. Use it for publication figures, papers and slides.

`figsync` writes the figure as a document for the vector editor. In this document, text stays live text, and each
matplotlib artist is one named object. You edit the objects and save. figsync then writes the changes to the edit
file `<stem>.edits.json` next to the plot script. The plot script applies the edit file on each run. The figure
updates some seconds after each save. The edits stay correct when the data changes: a label that you moved keeps its
offset from its data point, and figsync draws its leader line to the point again.

![round trip](docs/roundtrip.png)

The conversion is deterministic. figsync reads the points of each object from the saved document and calculates
the exact move, rotation and scale of each object.

## Vector editors

| Editor | Document | How figsync reads the save |
|---|---|---|
| VectorCraft (the vector editor of ArtCraft) | `figures/<stem>.vectorcraft` | through `vectorcraft-cli` |
| Inkscape 1.x | `figures/<stem>.svg` | figsync parses the SVG |
| other SVG editors (Illustrator, Affinity Designer, Boxy SVG and others; not tested) | `figures/<stem>.svg` | figsync parses the SVG |

figsync selects the editor in this sequence:

1. `attach(..., editor="vectorcraft" | "inkscape" | "svg")`.
2. The environment variable `FIGSYNC_EDITOR` with the same values.
3. VectorCraft if `vectorcraft-cli` is found, else Inkscape if `inkscape` is on PATH, else `svg`.

With `svg`, figsync writes the SVG and watches it, but does not open an editor. Open the file in your editor. The
editor must keep the `id` attributes of the elements, and you must save the file as SVG in the same place.
`FIGSYNC_OPEN` sets a different command to open the document.

## Use

```python
import figsync                              # import figsync before you make the figure

fig, ax = plt.subplots()
...
figsync.attach(fig, HERE / "my-figure")     # after you make the figure, before you save it
fig.savefig(HERE / "my-figure.pdf")
```

```bash
python plot_my_figure.py --edit    # opens the vector editor; each save updates my-figure.edits.json and the PDF
python plot_my_figure.py           # applies my-figure.edits.json, for example after the data changed
```

Try it with `examples/plot_demo.py`. The code is `skills/matplotlib-vectorize/scripts/figsync.py`.

## What syncs

| Change in the vector editor | VectorCraft | Inkscape and other SVG editors |
|---|---|---|
| move, rotation and uniform scale of texts, annotations, patches, lines, collections, images | yes | yes |
| move of whole panels and legends | yes | yes |
| text content and text colour | yes | yes (plain text) |
| fill, stroke, stroke width, opacity | yes | yes (colour names, `#rgb`, `rgb()`, opacity on groups) |
| delete, hide and show again | yes | yes |
| new text, lines, arrows and shapes | yes | yes (text, path, rect, circle, ellipse, line, polyline, polygon) |

figsync does not sync these changes. It shows a warning, and the document keeps the change:

- rotation or scale of whole panels and legends (figsync applies the move only);
- shear, non-uniform scale, mirror and changed path shapes;
- the move of a single tick label or spine;
- retyped mathtext;
- new images, gradients and clip masks;
- in SVG editors: arcs of new paths (figsync keeps the end points only) and text that flows into a frame.

A retyped text or a colour that you set by hand stays only while the plot script makes the value that you changed.
When new data or a style change gives a different value, the plot script wins, and figsync shows a warning.

figsync names each artist after the line of the plot script that makes it. Thus, code that you add at a different
line does not change the names. Set a `gid` on artists that a loop makes when the length of the loop can change.

## Requirements

- Python 3.9+, numpy, matplotlib.
- One vector editor:
  - VectorCraft with `vectorcraft-cli` (part of ArtCraft). Set `VECTORCRAFT_CLI` if it is not on PATH.
  - Inkscape 1.x, or a different SVG editor that keeps element ids.
- Optional: a systemd user session (the watcher continues after the shell closes) and `notify-send` for messages.

`FIGSYNC_NOGUI=1` writes the document but does not open the editor or start the watcher. Use it for tests.

## When to use it

- You want to move overlapping labels or annotations with the mouse, not with changes to `xytext` offsets.
- You polish a publication figure in a vector editor, and the changes must stay after the next data update.
- You want to add arrows, notes or highlights by hand, and keep them in the reproducible pipeline.
- You used interactive tools such as Pylustrator or the matplotlib Qt figure options, and you need a full vector
  editor.
- A coding agent (Claude Code, Codex, Cursor and others) makes the figure, and you do the last layout by hand.

Related search terms: matplotlib GUI editor, edit matplotlib figure interactively, drag labels in matplotlib, move
annotations with the mouse, matplotlib to editable SVG, round trip SVG to Python, sync vector edits back to code,
hand-edited figure reproducible, Illustrator or Inkscape edits into the plot script, figure layout tool for papers,
matplotlib Inkscape round trip, edit matplotlib SVG in Inkscape.

## Agent skill

The skill `skills/matplotlib-vectorize/` tells coding agents (Claude Code, Codex, Cursor, OpenCode and others) how to
use figsync. Install it with the [skills](https://skills.sh) command:

```bash
npx skills add EduardMock/matplotlib-vectorize
```

You can also copy `skills/matplotlib-vectorize/` into the skills folder of the agent.

```
skills/matplotlib-vectorize/
├── SKILL.md              start here: setup, edit session, rules
├── references/           editors, sync rules, tests (the agent loads them when necessary)
└── scripts/figsync.py    the code (one file)
```

## License

MIT

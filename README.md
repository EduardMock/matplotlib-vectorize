<p align="center"><img src="docs/logo.svg" width="128" alt="matplotlib-vectorize logo"></p>

# matplotlib-vectorize

Edit a matplotlib figure by hand in a vector editor and keep the Python script as the source.

Move, rotate, scale, recolour and retype labels, annotations, legends and whole panels with the mouse, draw arrows and
notes, and every change is synced back into the plot script: a reproducible, deterministic round trip between
matplotlib and a vector graphics editor (SVG), for publication figures, papers and slides.

`figsync` opens the figure in VectorCraft (the vector editor of ArtCraft) with live text and every artist a
named object. You move, turn, scale, recolour or retype labels and draw notes or arrows, then press Ctrl+S. The
edits are written to `<stem>.edits.json` next to the script, and the script applies them on every run. The figure
updates within seconds of each save, and the edits survive new data: a label moved by hand keeps its offset from its
data point, and its leader line is redrawn to the point.

![round trip](docs/roundtrip.png)

The conversion is deterministic. VectorCraft reports every object's points, and figsync fits the exact move,
rotation and scale per object.

## Use

```python
import figsync                              # before the figure is built

fig, ax = plt.subplots()
...
figsync.attach(fig, HERE / "my-figure")     # after building, before saving
fig.savefig(HERE / "my-figure.pdf")
```

```bash
python plot_my_figure.py --edit    # opens VectorCraft; every Ctrl+S updates my-figure.edits.json and the PDF
python plot_my_figure.py           # applies my-figure.edits.json, e.g. after the data changed
```

Try it with `examples/plot_demo.py`.

## What syncs

| Synced | Not synced (warning, nothing lost) |
|---|---|
| move, rotation, uniform scale of texts, annotations, patches, lines, collections, images | rotating or scaling whole panels and legends (moved only) |
| moving whole panels and legends | shear, non-uniform scale, reshaped paths |
| text content, colour, fill, stroke, stroke width, opacity | moving a single tick label or spine |
| deleting, hiding and showing objects | retyping mathtext |
| new text, lines, arrows and shapes drawn in VectorCraft | new images, gradients, clip masks |

A retyped text or a hand-set colour holds only while the script still produces the value it was made on; when new
data or a style change alters it, the script wins and you get a warning.

Artists are named after the source line that created them, so code inserted elsewhere renames nothing. Set a `gid`
on artists created in loops whose length can change.

## Requirements

- Python 3.9+, numpy, matplotlib
- VectorCraft with `vectorcraft-cli` (part of ArtCraft). Set `VECTORCRAFT_CLI` if it is not on PATH and
  `FIGSYNC_OPEN` to the command that opens a file in the GUI.
- Optional: systemd user session (the watcher survives the shell), `notify-send` for notifications.

`FIGSYNC_NOGUI=1` exports without opening the GUI or the watcher, for tests.

## When to use it

- You want to fix overlapping labels or annotations by dragging them, not by tuning `xytext` offsets.
- You polish a publication figure in a vector editor but need the changes to survive the next data update.
- You want to add arrows, notes or highlights by hand and keep them in the reproducible pipeline.
- You tried interactive tools such as Pylustrator or the matplotlib Qt figure options and need a full vector editor.
- A coding agent (Claude Code, Codex, Cursor and others) builds the figure and you do the final layout by hand.

Related search terms: matplotlib GUI editor, edit matplotlib figure interactively, drag labels in matplotlib, move
annotations with the mouse, matplotlib to editable SVG, round trip SVG to Python, sync vector edits back to code,
hand-edited figure reproducible, Illustrator or Inkscape edits into the plot script, figure layout tool for papers.

## Agent skill

Install the skill for your coding agent (Claude Code, Codex, Cursor, OpenCode and others) with the
[skills](https://skills.sh) command:

```bash
npx skills add EduardMock/matplotlib-vectorize
```


`SKILL.md` is a skill for coding agents (Claude Code and others): put the repository in the agent's skills folder.

## License

MIT

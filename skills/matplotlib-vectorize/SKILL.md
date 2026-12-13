---
name: matplotlib-vectorize
description: Hand-edit matplotlib figures in a vector editor (VectorCraft, Inkscape, any SVG editor) and sync every change back into the Python plot script. Use when the user wants to move, rotate, scale, recolour or retype labels, annotations, legends or panels with the mouse, draw arrows or notes on a plot, or polish a publication figure by hand and keep the edits after the data changes. Triggers include "let me move the labels myself", "manually edit the figure", "edit the plot manually", "manual editing of a matplotlib figure", "edit the figure by hand", "drag the annotations", "fix overlapping labels by hand", "open the plot in Inkscape", "make the matplotlib figure editable", "sync my SVG edits back into the script", "interactive figure layout for a paper", "pylustrator alternative", "figsync".
license: MIT
---

# matplotlib-vectorize

Edit a matplotlib figure by hand in a vector editor. figsync syncs each save back into the plot script.

The plot script stays the source. The edit file `<stem>.edits.json` keeps the hand edits next to the plot script.
The plot script applies the edit file on each run, thus the edits stay correct after the data changes. figsync is
deterministic: it reads the points of each object and calculates the exact move, rotation and scale.

Requirements: Python 3.9+, numpy, matplotlib, and VectorCraft or Inkscape 1.x (or a different SVG editor that keeps
element ids). The code is one file: `scripts/figsync.py`. Copy it next to the plot script, or add `scripts/` to
`sys.path`.

## Start here

1. Add two lines to the plot script:
   ```python
   import figsync                            # BEFORE you make the figure: figsync records the source line of each artist
   ...make fig...
   figsync.attach(fig, HERE / "my-figure")   # AFTER you make the figure, BEFORE you save it
   fig.savefig(HERE / "my-figure.pdf")
   ```
2. Run `python plot_my_figure.py --edit`. figsync writes the document and opens it in the vector editor.
3. Tell the user to edit the figure and save (Ctrl+S).
4. figsync writes the edit file and draws the figure again (1 to 1.5 s). Read the `figsync:` messages in
   `figures/<stem>.figsync.log`.
5. Look at the output. A plain run (`python plot_my_figure.py`) applies the edit file and does nothing more.

## Rules

- Use one stem for each figure and each variant (`HERE / f"fig-{variant}"`).
- Ask before you open the editor when the user can have unsaved work in it.
- Do not change the edit file by hand, except to show a hidden object again.
- Set a `gid` on artists that a loop makes when the length of the loop can change.
- A warning "skipped" or "applied by index" tells you that an edit can be on the wrong artist. Look at the figure.
- To test without the GUI, set `FIGSYNC_NOGUI=1`. Then simulate the edits with the editor CLI (see `references/testing.md`).

## References

| Load this file | When |
|---|---|
| `references/editors.md` | Select the vector editor (`editor=`, `FIGSYNC_EDITOR`, `FIGSYNC_OPEN`), or use a different SVG editor. |
| `references/sync-rules.md` | Find out what syncs, what does not sync, how names work, variants and copies. |
| `references/testing.md` | Verify an edit session, or test with simulated edits (VectorCraft CLI steps, Inkscape actions). |

The docstring of `scripts/figsync.py` gives all options. CLI: `python scripts/figsync.py pull|watch <state.json>`.

## Why matplotlib-vectorize

- Full vector editor: move, rotate, scale, recolour, retype, delete, hide and draw new objects.
- The plot script stays the single source: no exported SVG that goes out of date.
- Labels keep their offset from their data point after the data changes. Leaders go to the data point again.
- Deterministic and fast: export approximately 1 s, sync approximately 0.5 s, no model in the loop.
- Works with any agent (Claude Code, Codex, Cursor, OpenCode) and any editor that keeps SVG ids.

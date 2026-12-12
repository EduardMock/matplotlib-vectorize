"""figsync: open a matplotlib figure in VectorCraft and carry hand edits back into the plot script.

Import figsync before the figure is built (it records which source line made each artist), then, after the figure is
built and before it is saved, one line:

    figsync.attach(fig, HERE / "my-figure")

- plain run: applies <stem>.edits.json (next to the script) if it exists, nothing else.
- run with --edit (--edit=<stem name> when a script builds several figures): also writes figures/<stem>.vectorcraft
  (texts stay live type, every artist a named object, hidden ones as hidden objects), opens it in VectorCraft and
  starts a watcher. Each Ctrl+S in VectorCraft rewrites <stem>.edits.json and redraws the figure, so the PDF/PNG
  follow within seconds; warnings pop up as desktop notifications (or a small window).
  FIGSYNC_NOGUI=1: no watcher, no GUI.

What syncs, per named object (offsets in points, x right, y down; one table PROPS for the paint):
- the exact affine of each object (fitted on its points; text from its matrix), split into move, rotation and
  uniform scale, applied about the object's anchor: texts (rotation about their alignment point, font size),
  annotations (the leader is redrawn to the data point), patches, lines, collections, images; legends and whole
  panels move only (a warning for their rotation or scale);
- text content, colour; fill, stroke (with their opacity) and stroke width of patches, lines, collections, text boxes
  (<name>.bbox) and annotation arrows (<name>.arrow); hidden or deleted objects, and hidden ones shown again;
- objects drawn new in VectorCraft (text, lines, arrows, shapes, duplicates): overlays new<k> in figure points.
A retyped text or a hand-set colour holds only while the script still gives the value it was made on: when the
script's value changes, the script wins and the edit is dropped (with a warning).
Not synced (a warning, nothing lost): moves of unnamed pieces (single tick labels), reshaped paths, shear and
non-uniform scale (applied as rotation + uniform scale), retyped mathtext, recolouring part of a collection, images
and gradients drawn new.

Names: panels after their letter (panel-a) or ax<i>; inside, each artist after the source line that made it and a
counter per line (panel-a.plot_figure:3f2a91:2, the line's code hashed, so lines inserted elsewhere
rename nothing); .title, .xlabel, .ylabel, .legend; fig.* for figure-level artists. A gid the script set (no dot)
wins. Each edit stores the text it was made on; when a text's name changes, the edit follows its text. Index names
of older edits.json (ax0.t3) are migrated on the first run.

CLI: python figsync.py pull <state.json>   (one pull by hand)
     python figsync.py watch <state.json>  (what --edit starts)
"""
from __future__ import annotations

import copy
import hashlib
import json
import linecache
import os
import pathlib
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

# Environment (all optional):
#   VECTORCRAFT_CLI  vectorcraft-cli executable or wrapper (default: vectorcraft-cli on PATH)
#   FIGSYNC_OPEN     command that opens a file in the VectorCraft GUI, the file is appended
#                    (default: vectorcraft on PATH, next to vectorcraft-cli)
#   FIGSYNC_NOTIFY   command that shows a message, called with title and body (default: notify-send, else a Tk window)
#   FIGSYNC_NOGUI=1  export only: no watcher, no GUI (tests)
VC = os.environ.get("VECTORCRAFT_CLI") or shutil.which("vectorcraft-cli") or "vectorcraft-cli"
OPEN = os.environ.get("FIGSYNC_OPEN") or shutil.which("vectorcraft") or str(pathlib.Path(VC).with_name("vectorcraft"))
TOL = 0.01         # pt; VectorCraft coordinates are exact (a no-op save moves nothing by more than 1e-9 pt)
ROT_TOL = 0.01     # deg
SCALE_TOL = 1e-4   # relative
SHEAR_TOL = 1e-3   # relative misfit of a rotation + uniform scale
NPTS, NLEAVES = 16, 6   # points per leaf and leaves per object kept for the fit
SUBPARTS = ("bbox", "arrow")   # parts of a text named on their own: paint only, they move with the text
FONTS = [("DejaVu Sans", "Regular", "Book")]   # SVG style name -> the face's own name (same file, no substitution)


def say(msg):
    print(f"figsync: {msg}", flush=True)


# ---------------------------------------------------------------- creation sites: names that survive code edits
def _install_site_hook():
    """Record on every artist the first line outside matplotlib/numpy/stdlib that created it (about 1 us each)."""
    import matplotlib
    from matplotlib.artist import Artist
    if getattr(Artist.__init__, "_figsync", False):
        return
    skip = tuple(os.path.dirname(m.__file__) for m in (matplotlib, np, os)) + (__file__, "<")
    orig = Artist.__init__

    def init(self, *args, **kwargs):
        orig(self, *args, **kwargs)
        f = sys._getframe(1)
        while f is not None and (f.f_code.co_filename.startswith(skip) or "site-packages" in f.f_code.co_filename):
            f = f.f_back
        if f is not None:
            self._figsync_site = (f.f_code.co_filename, f.f_lineno, f.f_code.co_name)

    init._figsync = True
    Artist.__init__ = init


_install_site_hook()


def _site(a):
    s = getattr(a, "_figsync_site", None)
    if not s:
        return None
    file, line, func = s
    code = linecache.getline(file, line).strip()
    return f"{pathlib.Path(file).stem.replace('.', '_')}:{hashlib.md5(f'{func}:{code}'.encode()).hexdigest()[:6]}"


# ---------------------------------------------------------------- what syncs: one table for the paint
def _hexa(c):
    from matplotlib.colors import to_hex
    try:
        h = to_hex(c, keep_alpha=True)
    except (ValueError, TypeError):
        return None
    return "None" if h.endswith("00") and len(h) == 9 else h.removesuffix("ff") if len(h) == 9 else h


def _one_color(arr):
    arr = np.atleast_2d(arr)
    return _hexa(arr[0]) if len(arr) == 1 else None


def _markers_only(a):
    from matplotlib.lines import Line2D
    return isinstance(a, Line2D) and (a.get_linestyle() in ("None", "none", "", " ") or len(a.get_xdata()) < 2)


def _get_fill(a):
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    if isinstance(a, Line2D):
        return _hexa(a.get_markerfacecolor()) if a.get_marker() not in ("None", "none", "", " ", None) else "None"
    if isinstance(a, Collection):
        return _one_color(a.get_facecolor())
    return _hexa(a.get_facecolor()) if hasattr(a, "get_facecolor") else None


def _get_stroke(a):
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    if _get_lw(a) == 0:
        return "None"
    if isinstance(a, Line2D):
        return _hexa(a.get_markeredgecolor() if _markers_only(a) else a.get_color())
    if isinstance(a, Collection):
        return _one_color(a.get_edgecolor())
    return _hexa(a.get_edgecolor()) if hasattr(a, "get_edgecolor") else None


def _set_fill(a, v):
    from matplotlib.lines import Line2D
    v = "none" if v in (None, "None") else v
    if isinstance(a, Line2D):
        a.set_markerfacecolor(v)
    elif hasattr(a, "set_facecolor"):
        a.set_facecolor(v)


def _set_stroke(a, v):
    v = "none" if v in (None, "None") else v
    if _markers_only(a):
        a.set_markeredgecolor(v)
    elif hasattr(a, "set_edgecolor"):
        a.set_edgecolor(v)
    elif hasattr(a, "set_color"):
        a.set_color(v)


def _set_lw(a, v):
    if _markers_only(a):
        a.set_markeredgewidth(v)
    elif hasattr(a, "set_linewidth"):
        a.set_linewidth(v)


def _get_lw(a):
    if _markers_only(a):
        return round(float(a.get_markeredgewidth()), 3)
    w = np.atleast_1d(a.get_linewidth()) if hasattr(a, "get_linewidth") else []
    return round(float(w[0]), 3) if len(w) == 1 else None


# key in edits.json: (read the script's own value, apply the edit); the VectorCraft side reads the same keys in _paint
PROPS = {
    "text": (lambda a: a.get_text() if hasattr(a, "get_text") else None, lambda a, v: a.set_text(v)),
    "color": (lambda a: _hexa(a.get_color()) if hasattr(a, "get_text") else None, lambda a, v: a.set_color(v)),
    "fill": (_get_fill, _set_fill),
    "stroke": (_get_stroke, _set_stroke),
    "lw": (_get_lw, _set_lw),
}
GEOMETRY = ("dx", "dy", "rot", "scale")


def _values(a):
    out = {}
    for k, (get, _) in PROPS.items():
        try:
            out[k] = get(a)
        except (AttributeError, TypeError, ValueError):
            out[k] = None
    return out


# ---------------------------------------------------------------- names
def _sig(a):
    """What an edit was made on: the text of a text, else <class>."""
    from matplotlib.text import Text
    return a.get_text() if isinstance(a, Text) else f"<{type(a).__name__}>"


def _children(ax):
    return (("t", ax.texts), ("p", ax.patches), ("l", ax.lines), ("c", ax.collections), ("im", ax.images),
            ("a", ax.artists))


def _fig_children(fig):
    return (("t", fig.texts), ("p", fig.patches), ("l", fig.lines), ("im", fig.images), ("leg", fig.legends))


def _legacy_names(fig):
    """The index names of figsync before 2026-12-13 (ax<i>.t<j>), to migrate old edits.json."""
    out = {}

    def own(a):
        g = a.get_gid()
        return g if g and "." not in g else None

    def put_all(prefix, groups):
        for key, seq in groups:
            j = 0
            for a in seq:
                if own(a):
                    out[f"{prefix}.{own(a)}"] = a
                else:
                    out[f"{prefix}.{key}{j}"] = a
                    j += 1

    put_all("fig", _fig_children(fig))
    j = 0
    for ax in fig.axes:
        s = own(ax)
        if not s:
            s, j = f"ax{j}", j + 1
        out[s] = ax
        put_all(s, _children(ax))
        out.update({f"{s}.title": ax.title, f"{s}.xlabel": ax.xaxis.label, f"{s}.ylabel": ax.yaxis.label})
        if ax.get_legend():
            out[f"{s}.legend"] = ax.get_legend()
    return out


def name_artists(fig):
    names = {}

    def put(a, n):
        if a is None:
            return
        a.set_gid(n)
        names[n] = a
        for part in SUBPARTS:                  # text box and annotation arrow: own names, for their paint
            p = a.get_bbox_patch() if part == "bbox" and hasattr(a, "get_bbox_patch") else \
                getattr(a, "arrow_patch", None) if part == "arrow" else None
            if p is not None:
                p.set_gid(f"{n}.{part}")
                names[f"{n}.{part}"] = p

    def put_all(prefix, groups):
        count = {}
        for key, seq in groups:
            for a in seq:
                g = a.get_gid()
                if g and "." not in g:         # a gid the script set: its name
                    put(a, f"{prefix}.{g}")
                    continue
                base = _site(a) or key         # the source line that made it, else the kind
                k = count.get(base, 0)
                count[base] = k + 1
                put(a, f"{prefix}.{base}:{k}" if base != key else f"{prefix}.{key}{k}")

    put_all("fig", _fig_children(fig))
    for i, ax in enumerate(fig.axes):
        g = ax.get_gid()
        letters = [t.get_text().strip().strip("()") for t in ax.texts if re.fullmatch(r"\(?[a-z]\)?", t.get_text().strip())]
        s = g if g and "." not in g else f"panel-{letters[0]}" if len(letters) == 1 else f"ax{i}"
        if s in names:
            s = f"ax{i}"
        put(ax, s)
        put_all(s, _children(ax))
        put(ax.title, f"{s}.title")
        put(ax.xaxis.label, f"{s}.xlabel")
        put(ax.yaxis.label, f"{s}.ylabel")
        put(ax.get_legend(), f"{s}.legend")
    return names


def resolve(edits, names, legacy):
    """Edits keyed by the current names: old index names migrate, an edit whose text moved follows its text."""
    sigs = {n: _sig(a) for n, a in names.items()}
    inv = {id(a): n for n, a in names.items()}
    out, moved, migrated = {}, {}, 0
    for n, e in sorted(edits.items(), key=lambda x: x[0].count(".")):     # texts before their box and arrow
        head, part = (n.rsplit(".", 1) + [""])[:2] if n.count(".") == 2 else (n, "")
        if n not in names and "new" not in e and head in legacy and id(legacy[head]) in inv:
            n2 = inv[id(legacy[head])] + (f".{part}" if part else "")
            migrated += n2 != n
            n, head = n2, inv[id(legacy[head])]
        a, sig, parent = names.get(n), e.get("sig"), n.rsplit(".", 1)[0]
        if head in moved and part:                                          # box or arrow of a text that moved
            out[f"{moved[head]}.{part}"] = e
        elif sig is None or "new" in e or sigs.get(n) == sig:
            out.setdefault(n, e)
        elif not sig.startswith("<"):                                       # a text: look for its text
            hits = [m for m, s in sigs.items() if s == sig and m.rsplit(".", 1)[0] == parent and m.count(".") == 1]
            if len(hits) == 1 and hits[0] != n:
                say(f"{n} is now {hits[0]} ({sig!r}): its edit follows the text")
                out[hits[0]], moved[n] = e, hits[0]
            elif a is not None:
                out.setdefault(n, {**e, "sig": sigs[n]})                    # same object, the script changed its text
            else:
                out.setdefault(n, e)
        elif a is not None:
            say(f"edit for {n} skipped: made on a {sig}, now a {sigs[n]} (kept in edits.json)")
            out.setdefault(n, {**e, "skip": True})
        else:
            out.setdefault(n, e)
    if migrated:
        say(f"{migrated} edits moved to source-line names")
    return out


# ---------------------------------------------------------------- apply edits in matplotlib
def _page(fig):
    """Page points (x right, y down from the top-left corner) to display, at any savefig dpi."""
    from matplotlib.transforms import Affine2D
    return Affine2D().scale(1 / 72, -1 / 72).translate(0, fig.get_size_inches()[1]) + fig.dpi_scale_trans


def _to_page(fig, p):
    return np.array([p[0], fig.bbox.height - p[1]]) * 72 / fig.dpi


def _anchor(fig, a, renderer):
    """The point an object turns and scales about, in page points: a text's alignment point, else its box centre."""
    from matplotlib.text import Annotation, Text
    if isinstance(a, Annotation):
        p = a._get_xy_transform(renderer, a.anncoords).transform(a.xyann)
    elif isinstance(a, Text):
        p = a.get_transform().transform(a.get_unitless_position())
    else:
        bb = a.get_window_extent(renderer)
        with np.errstate(invalid="ignore"):
            p = ((bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2)
    return _to_page(fig, p)


def _move(fig, a, dx, dy, renderer):
    """Move artist a by (dx right, dy down) points on the page."""
    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    from matplotlib.text import Annotation
    px = fig.dpi / 72
    if isinstance(a, Axes):
        W, H = fig.get_size_inches() * 72
        b = a.get_position()
        a.set_position([b.x0 + dx / W, b.y0 - dy / H, b.width, b.height])
    elif isinstance(a, Annotation) or hasattr(a, "xybox"):
        attr, coords = ("xyann", a.anncoords) if isinstance(a, Annotation) else ("xybox", a.boxcoords)
        tr = a._get_xy_transform(renderer, coords)
        p = tr.transform(getattr(a, attr)) + np.array([dx, -dy]) * px
        setattr(a, attr, tuple(tr.inverted().transform(p)))
    elif isinstance(a, Legend):
        bb = a.get_window_extent(renderer)
        a.set_bbox_to_anchor(tuple(fig.transFigure.inverted().transform((bb.x0 + dx * px, bb.y0 - dy * px))),
                             transform=fig.transFigure)
        a._set_loc(3)
        a.borderaxespad = 0
    else:
        _affine(fig, a, (dx, dy), 0.0, 1.0, (0.0, 0.0))


def _affine(fig, a, d, rot, scale, at):
    """Turn (deg, counter-clockwise) and scale a about the page point `at`, then move it by d (points)."""
    from matplotlib.artist import Artist
    from matplotlib.collections import Collection
    from matplotlib.transforms import Affine2D, ScaledTranslation
    x, y = at[0] / 72, fig.get_size_inches()[1] - at[1] / 72                   # inches from the bottom left
    # display -> about `at` -> turn and scale (both commute with the dpi scaling) -> back, moved; follows any savefig dpi
    t = ScaledTranslation(-x, -y, fig.dpi_scale_trans) + Affine2D().rotate_deg(rot).scale(scale) + \
        ScaledTranslation(x + d[0] / 72, y - d[1] / 72, fig.dpi_scale_trans)
    if isinstance(a, Collection) and len(a.get_offsets()):
        a.set_offset_transform(a.get_offset_transform() + t)
        if scale != 1 and hasattr(a, "get_sizes") and len(a.get_sizes()):
            a.set_sizes(np.asarray(a.get_sizes()) * scale ** 2)
    else:                       # the artist's own transform (a patch adds its patch transform on top of it)
        a.set_transform(Artist.get_transform(a) + t)
    a.set_clip_on(False)


def _draw_new(fig, spec, name):
    """One overlay drawn in VectorCraft (text or path, page points) as a figure artist."""
    from matplotlib.patches import FancyArrowPatch, PathPatch
    from matplotlib.path import Path
    page = _page(fig)
    if spec["type"] == "text":
        style = spec.get("style", "")
        return fig.text(spec["x"], spec["y"], spec["text"], transform=page, fontsize=spec["size"],
                        color=spec["color"], family=[spec.get("font") or "sans-serif", "sans-serif"],
                        rotation=spec.get("rotation", 0), weight="bold" if "Bold" in style else "normal",
                        style="italic" if "Italic" in style or "Oblique" in style else "normal",
                        ha="left", va="baseline", rotation_mode="anchor", zorder=100, gid=name)
    path = Path(spec["verts"], spec["codes"])
    kw = dict(transform=page, lw=spec.get("lw", 0), zorder=100, gid=name, capstyle=spec.get("cap", "butt"),
              joinstyle=spec.get("join", "miter"), linestyle=(0, spec["dash"]) if spec.get("dash") else "-")
    if spec.get("arrow"):
        style = {"end": "-|>", "start": "<|-", "both": "<|-|>"}[spec["arrow"]]
        a = FancyArrowPatch(path=path, arrowstyle=style, mutation_scale=4 + 3 * spec.get("lw", 1),
                            color=spec.get("stroke") or "black", **kw)
    else:
        a = PathPatch(path, facecolor=spec.get("fill") or "none", edgecolor=spec.get("stroke") or "none",
                      alpha=spec.get("alpha"), **kw)
    return fig.add_artist(a)


def apply(fig, edits, names):
    """Apply edits (in place: an edit the script has overtaken is dropped); returns every object's anchor afterwards."""
    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    from matplotlib.text import Text
    renderer = fig.canvas.get_renderer()
    for n, e in edits.items():                         # overlays first: then they take edits like any artist
        if "new" in e and n not in names:
            names[n] = _draw_new(fig, e["new"], n)
    geo = {}
    for n, e in edits.items():
        a = names.get(n)
        if a is None:
            say(f"no artist {n} any more (edit kept, not applied)")
            continue
        if e.get("skip"):
            continue
        if e.get("hidden"):
            a.set_visible(False)
        was = e.get("was", {})
        for key, (get, put) in PROPS.items():
            if key not in e:
                continue
            if key in was and get(a) != was[key]:      # the script moved on: it wins
                say(f"{n}: the script now gives {key} {get(a)!r} (the edit was made on {was[key]!r}): edit dropped")
                del e[key], was[key]
                continue
            try:
                put(a, e[key])
            except (AttributeError, TypeError, ValueError) as exc:
                say(f"{n}: {key} not applied ({exc})")
        if any(e.get(k) for k in ("dx", "dy", "rot")) or e.get("scale", 1) != 1 or e.get("size", 1) != 1:
            geo[n] = e
    panels = {n: e for n, e in geo.items() if isinstance(names[n], Axes)}
    texts = {n: a for n, a in names.items() if isinstance(a, Text) and "." in n
             and n.rsplit(".", 1)[1] not in ("title", "xlabel", "ylabel")}   # those follow their axes at draw
    fix = {}
    if panels:
        # In VectorCraft a panel group moves everything drawn in it. A text placed partly in the coordinates of
        # another axes (panel letters) moves differently in matplotlib: measure and set it right.
        before = {n: _anchor(fig, a, renderer) for n, a in texts.items()}
        for n, e in panels.items():
            _move(fig, names[n], e.get("dx", 0.0), e.get("dy", 0.0), renderer)
        for n, a in texts.items():
            p = panels.get(n.split(".")[0], {})
            want = np.array([p.get("dx", 0.0), p.get("dy", 0.0)])
            f = want - (_anchor(fig, a, renderer) - before[n])
            if np.linalg.norm(f) > TOL / 10:
                fix[n] = f
    anchors = {}
    for n, a in names.items():
        if isinstance(a, Axes) or n.rsplit(".", 1)[-1] in SUBPARTS:
            continue
        e = geo.get(n, {})
        d = np.array([e.get("dx", 0.0), e.get("dy", 0.0)]) + fix.get(n, 0)
        rot, scale = e.get("rot", 0.0), e.get("scale", 1.0) * e.get("size", 1.0)
        try:
            at = _anchor(fig, a, renderer)
        except Exception:                               # an artist without extent: never turned
            continue
        if not np.all(np.isfinite(at)):
            continue
        if n in geo or n in fix:
            if isinstance(a, Text):
                _move(fig, a, *d, renderer)
                if rot:
                    a.set_rotation(a.get_rotation() + rot)
                    a.set_rotation_mode("anchor")
                if scale != 1:
                    a.set_fontsize(a.get_fontsize() * scale)
            elif isinstance(a, Legend):
                _move(fig, a, *d, renderer)
            else:
                _affine(fig, a, d, rot, scale, at)
        anchors[n] = at + d if not isinstance(a, Text) else _anchor(fig, a, renderer)
    return anchors


# ---------------------------------------------------------------- VectorCraft side
def _vc(vcin, steps, export=()):
    """vectorcraft-cli run --in <vcin> --commands <steps> [--export ...]; the order matters (--export last)."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(steps, f)
    try:
        r = subprocess.run([VC, "run", "--in", str(vcin), "--commands", f.name, *export], capture_output=True, text=True)
    finally:
        os.unlink(f.name)
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:] or r.stdout[-2000:])
    return [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]


def read(vcin, pre=(), export=()):
    """One CLI round trip: {id: node} with bounds, 'parent', 'shown' and 'geo' (geometry and paint, document.node)."""
    steps = list(pre) + [{"command": "document.inspect", "params": {}}]
    k = len(steps) - 1
    steps.append({"command": "document.node", "params": {"id": f"${k}.layers.0.id"}})
    out = [x["result"] for x in _vc(vcin, steps, export) if x.get("command")][k:]
    layers = out[0]["layers"]
    if len(layers) > 1:                                # a layer added by hand: one more round trip
        out += [x["result"] for x in _vc(vcin, [{"command": "document.node", "params": {"id": L["id"]}}
                                                for L in layers[1:]]) if x.get("command")]
    nodes, geo = {}, {}

    def walk(n, parent, shown):
        n["parent"], n["shown"] = parent, shown and n.get("visible", True)
        nodes[n["id"]] = n
        for c in n.get("children", []):
            walk(c, n["id"], n["shown"])

    def gwalk(g):
        geo[int(g["id"])] = g
        for c in g.get("kind", {}).get("children", []):
            gwalk(c)

    for L in layers:
        walk(L, None, True)
    for g in out[1:]:
        gwalk(g)
    for i, n in nodes.items():
        n["geo"] = geo.get(i, {})
    return nodes


def _leaves(nodes, i):
    """Drawn leaves under node i (type and compound paths count as one leaf); without clip masks."""
    n = nodes[i]
    if n["kind"] in ("Type", "Compound Path", "Image") or not n.get("children"):
        clip = nodes.get(n["parent"], {}).get("kind") == "Clip Group" and n.get("fill") == "None" \
            and n.get("stroke") == "None"
        return [] if clip else [i]
    return [x for c in n["children"] for x in _leaves(nodes, c["id"])]


def _points(node):
    """Points that move with a leaf: a text's origin and axes (scaled by its size), path anchors, image corners."""
    k = node["geo"].get("kind", {})
    t = k.get("type")
    if t == "text":
        a, b, c, d, e, f = k.get("xf", [1, 0, 0, 1, 0, 0])
        s = (k.get("runs") or [{}])[0].get("style", {}).get("size", 10)
        return [[e, f], [e + s * a, f + s * b], [e + s * c, f + s * d]]
    if t == "image":
        a, b, c, d, e, f = k["xf"]
        w, h = k.get("width", 1), k.get("height", 1)
        return [[e, f], [e + w * a, f + w * b], [e + h * c, f + h * d], [e + w * a + h * c, f + w * b + h * d]]
    subs = k.get("path", {}).get("subpaths", []) if t == "path" else \
        [sp for ch in k.get("children", []) for sp in ch.get("kind", {}).get("path", {}).get("subpaths", [])]
    return [an["p"] for sp in subs for an in sp["anchors"]]


def _sample(pts):
    idx = np.unique(np.linspace(0, len(pts) - 1, min(len(pts), NPTS)).round().astype(int)) if pts else []
    return [list(map(float, pts[i])) for i in idx]


def _fit(P, Q):
    """Affine (A, t) with Q = P A^T + t: least squares; a similarity when the points lie on a line; a move for one."""
    P, Q = np.asarray(P, float), np.asarray(Q, float)
    if len(P) == 0:
        return None
    X = np.c_[P, np.ones(len(P))]
    if np.linalg.matrix_rank(X - X.mean(0) * [1, 1, 0], tol=1e-6) >= 2 and len(P) >= 3:
        M = np.linalg.lstsq(X, Q, rcond=None)[0]
        A, t = M[:2].T, M[2]
    elif len(np.unique(P.round(6), axis=0)) >= 2:          # collinear: rotation + uniform scale
        p, q = P[:, 0] + 1j * P[:, 1], Q[:, 0] + 1j * Q[:, 1]
        (a, b) = np.linalg.lstsq(np.c_[p, np.ones(len(p))], q, rcond=None)[0]
        A, t = np.array([[a.real, -a.imag], [a.imag, a.real]]), np.array([b.real, b.imag])
    else:
        A, t = np.eye(2), (Q - P).mean(0)
    return A, t, float(np.abs(P @ A.T + t - Q).max())


def _split(A):
    """Rotation (deg, counter-clockwise on the page), uniform scale and the misfit of that pair (shear, stretch)."""
    th = np.arctan2(A[1, 0] - A[0, 1], A[0, 0] + A[1, 1])                       # y down: clockwise positive
    s = float(np.sqrt(abs(np.linalg.det(A))))
    R = s * np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    return -float(np.degrees(th)), s, float(np.abs(A - R).max() / max(s, 1e-12)), np.linalg.det(A) < 0


def _paint(paint, opacity=1.0):
    """'#rrggbb' or '#rrggbbaa' of a solid paint, 'None' for none, else None (gradient, pattern: not synced)."""
    if not paint or paint.get("type") == "none":
        return "None"
    if paint.get("type") != "solid":
        return None
    c = paint["color"]
    rgb = (c["r"], c["g"], c["b"]) if c.get("model") == "rgb" else \
        (1 - c.get("gray", c.get("k", 0)),) * 3 if c.get("model") == "gray" else None
    if rgb is None:
        return None
    return "#" + "".join(f"{round(255 * x):02x}" for x in rgb) + (f"{round(255 * opacity):02x}" if opacity < 1 else "")


def _leaf_paint(node):
    g = node["geo"]
    items = g.get("appearance", {}).get("items", [])
    fill = [_paint(i.get("paint"), i.get("opacity", 1)) for i in items if i["kind"] == "fill"]
    stroke = [i for i in items if i["kind"] == "stroke"]
    sp = _paint(stroke[0].get("paint"), stroke[0].get("opacity", 1)) if stroke else "None"
    return (fill[0] if fill else "None", sp, round(stroke[0].get("width", 0), 3) if stroke and sp != "None" else None)


def _one(vals):
    vals = set(vals)
    return vals.pop() if len(vals) == 1 else None


def snapshot(nodes, r):
    """State of one named object, found through its leaves' ids (survives grouping, ungrouping, renaming)."""
    leaves = [i for i in r["leaves"] if i in nodes]
    if not leaves:
        return None
    node = nodes.get(r["id"])
    s = {"visible": any(nodes[i]["shown"] for i in leaves) and (node is None or node["shown"]),
         "partial": len(leaves) < len(r["leaves"])}
    tl = [i for i in leaves if i not in r.get("sub", ())] or leaves
    s["pts"] = {str(i): (len(p), _sample(p)) for i in tl[:NLEAVES] for p in [_points(nodes[i])]}
    if r["kind"] == "text":
        types = [nodes[i] for i in tl if nodes[i]["kind"] == "Type"]
        if len(types) == 1 and not r.get("math"):
            g = types[0]["geo"].get("kind", {})
            s["text"] = types[0].get("text")
            s["w"] = types[0]["bounds"]["width"]
            s["justify"] = g.get("para", {}).get("justify", "Left")
        elif types:
            s["runs"] = "|".join(t.get("text") or "" for t in types)
        first = types[0] if types else nodes[tl[0]]
        run = first["geo"].get("kind", {}).get("runs") if types else None
        s["color"] = _paint(run[0]["style"].get("fill")) if run else _leaf_paint(first)[0]
    elif r["kind"] == "paint":
        pl = [_leaf_paint(nodes[i]) for i in leaves if nodes[i]["kind"] not in ("Type", "Image")]
        if pl:
            s["fill"], s["stroke"] = _one(p[0] for p in pl), _one(p[1] for p in pl)
            s["lw"] = _one(p[2] for p in pl if p[2] is not None)
    return s


def reference(nodes, names, anchors, orig):
    """At export: for every named object its id, leaves, state, anchor and the script's own values."""
    from matplotlib.axes import Axes
    from matplotlib.text import Text
    by_name = {n["name"]: i for i, n in nodes.items() if n.get("name") in names}
    ref = {}
    for name, i in by_name.items():
        a = names[name]
        kind = "frame" if name.endswith(".frame") else "axes" if isinstance(a, Axes) else \
            "text" if isinstance(a, Text) else "paint"
        r = {"id": i, "kind": kind, "leaves": _leaves(nodes, i)}
        if not r["leaves"]:
            continue                                    # draws nothing (empty line, no data)
        if kind != "frame":
            r["sig"], r["orig"] = _sig(a), orig.get(name, {})
        if name in anchors:
            r["anchor"] = [float(x) for x in anchors[name]]
        if kind == "text":
            r["ha"] = a.get_horizontalalignment()
            r["math"] = bool(a._preprocess_math(a.get_text())[1])      # mathtext comes as one garbled run
        subs = [by_name[f"{name}.{p}"] for p in SUBPARTS if f"{name}.{p}" in by_name]
        if subs:
            r["sub"] = [x for j in subs for x in _leaves(nodes, j)]
        r.update(snapshot(nodes, r) or {})
        ref[name] = r
    return ref


def _transform(r, c):
    """The fitted affine from the reference to the saved state of one object, or None (nothing to fit)."""
    P, Q = [], []
    for i, (n, p) in r["pts"].items():
        if i in c["pts"] and c["pts"][i][0] == n:
            P += p
            Q += c["pts"][i][1]
    return _fit(P, Q) if P else None


# ---------------------------------------------------------------- objects drawn new in VectorCraft
MOVETO, LINETO, CURVE4, CLOSEPOLY = 1, 2, 4, 79     # matplotlib.path.Path codes (pull runs without matplotlib)


def _path_spec(geo_node, subpaths, warn):
    verts, codes = [], []
    for sp in subpaths:
        an = sp["anchors"]
        if not an:
            continue
        verts.append(an[0]["p"])
        codes.append(MOVETO)
        segs = list(zip(an, an[1:])) + ([(an[-1], an[0])] if sp.get("closed") else [])
        for a, b in segs:
            if "out" in a or "in" in b:
                verts += [a.get("out", a["p"]), b.get("in", b["p"]), b["p"]]
                codes += [CURVE4] * 3
            else:
                verts.append(b["p"])
                codes.append(LINETO)
        if sp.get("closed"):
            verts.append(an[0]["p"])
            codes.append(CLOSEPOLY)
    spec = {"type": "path", "verts": [[round(x, 3), round(y, 3)] for x, y in verts], "codes": codes}
    for it in geo_node.get("appearance", {}).get("items", []):
        col = _paint(it.get("paint"))
        if col is None:
            warn(f"new object {geo_node['id']}: {it['paint'].get('type')} paint drawn as none")
        if col in (None, "None"):
            continue
        if it["kind"] == "fill":
            spec["fill"] = col
            if it.get("opacity", 1) < 1:
                spec["alpha"] = it["opacity"]
        elif it["kind"] == "stroke":
            spec.update(stroke=col, lw=it.get("width", 1), join=it.get("join", "miter").lower(),
                        cap=it.get("cap", "butt").lower().replace("square", "projecting"))
            if it.get("dash"):
                spec["dash"] = it["dash"]
            ends = [e for e in ("start", "end") if it.get(f"{e}_arrow")]
            if ends:
                spec["arrow"] = "both" if len(ends) == 2 else ends[0]
    return spec


def _new_specs(g, warn):
    """Overlay specs for one object drawn new, from its document.node (groups become their parts)."""
    kind = g.get("kind", {})
    t = kind.get("type")
    if t == "text":
        run = kind.get("runs") or [{}]
        st, xf = run[0].get("style", {}), kind.get("xf", [1, 0, 0, 1, 0, 0])
        if len(run) > 1:
            warn(f"new text {g['id']}: {len(run)} runs, drawn in the style of the first")
        return [{"type": "text", "text": "".join(r.get("text", "") for r in run), "x": round(xf[4], 3),
                 "y": round(xf[5], 3), "size": round(st.get("size", 8) * float(np.hypot(xf[0], xf[1])), 3),
                 "color": _paint(st.get("fill")) or "black", "font": st.get("font_family"),
                 "style": st.get("font_style", ""), "rotation": round(-np.degrees(np.arctan2(xf[1], xf[0])), 3)}]
    if t == "path":                                    # also live shapes (line, rectangle, ellipse, ...)
        return [_path_spec(g, kind.get("path", {}).get("subpaths", []), warn)]
    if t == "compound":
        return [_path_spec(g, [sp for c in kind.get("children", [])
                               for sp in c.get("kind", {}).get("path", {}).get("subpaths", [])], warn)]
    if t in ("group", "layer"):
        if kind.get("clip"):
            warn(f"new clip group {g['id']}: drawn without its clip")
        return [x for c in kind.get("children", []) for x in _new_specs(c, warn)]
    warn(f"new {t} {g.get('id')} ({g.get('name')}) not carried back: it stays in the .vectorcraft file only")
    return []


def _new_roots(nodes, known):
    """Topmost objects drawn new; a new group around exported objects (Group in the GUI) is looked into."""
    old = set()                                        # exported objects and everything that holds one
    for i in known:
        while i in nodes and i not in old:
            old.add(i)
            i = nodes[i]["parent"]
    return sorted(i for i, n in nodes.items() if i not in old and (n["parent"] is None or n["parent"] in old))


# ---------------------------------------------------------------- diff
def diff(st, nodes):
    """Edits = base edits + what changed between the exported reference and the saved file; returns (edits, warnings)."""
    ref, base = st["ref"], st["base"]
    edits, warns = copy.deepcopy(base), []
    warn = warns.append
    cur = {n: snapshot(nodes, r) for n, r in ref.items()}

    def add(n, **kw):
        e = edits.setdefault(n, {})
        if "sig" in ref[n] and "new" not in e:
            e["sig"] = ref[n]["sig"]
        for k, v in kw.items():
            if k in ("dx", "dy", "rot", "scale"):      # composes with the earlier rounds; undone ones go
                e[k] = round(e.get(k, 1.0) * v, 6) if k == "scale" else round(e.get(k, 0.0) + v, 4)
                if abs(e[k] - (k == "scale")) < {"scale": SCALE_TOL, "rot": ROT_TOL}.get(k, TOL):
                    del e[k]
            else:
                if k in PROPS and "new" not in e and k not in e.get("was", {}):
                    e.setdefault("was", {})[k] = ref[n].get("orig", {}).get(k)
                e[k] = v

    frames = {}                                        # each panel's own move, from its frame
    for n, r in ref.items():
        if r["kind"] != "frame" or cur[n] is None:
            continue
        fit = _transform(r, cur[n])
        c = np.mean([q for _, p in r["pts"].values() for q in p], 0)
        A, t, _ = fit
        rot, s, _, _ = _split(A)
        frames[n[:-6]] = (A @ c + t - c, rot, s)
        if abs(rot) > ROT_TOL or abs(s - 1) > SCALE_TOL:
            warn(f"{n[:-6]}: a panel cannot turn or scale in matplotlib: moved only (turn its parts one by one)")

    for n, r in ref.items():
        if r["kind"] == "frame":
            continue
        c = cur[n]
        if c is None or not c["visible"]:
            if r.get("visible", True):
                add(n, hidden=True)
            continue
        if not r.get("visible", True):                 # shown again in the Layers panel
            edits.setdefault(n, {}).pop("hidden", None)
        if c["partial"] and r["kind"] != "axes":
            warn(f"{n}: part of it was deleted: not carried back (hide the whole object instead)")
        retyped_math = r.get("runs") is not None and c.get("runs") not in (None, r["runs"])
        if retyped_math:
            warn(f"{n}: mathtext (or text of several runs) retyped: not carried back, and its box changed, so its "
                 f"move, turn and size in this save are not either; undo the retype, change the text in the script")
        parent = n.split(".")[0]
        if r["kind"] == "axes":
            d, rot, s = frames.get(n, (np.zeros(2), 0.0, 1.0))
            rot, s = 0.0, 1.0
        elif n.count(".") == 2 and n.rsplit(".", 1)[1] in SUBPARTS or retyped_math or "anchor" not in r:
            d, rot, s = np.zeros(2), 0.0, 1.0          # box and arrow move with their text
        else:
            fit = _transform(r, c)
            if fit is None:
                d, rot, s = np.zeros(2), 0.0, 1.0
            else:
                A, t, misfit = fit
                rot, s, shear, flip = _split(A)
                at = np.array(r["anchor"])
                new = A @ at + t
                if c.get("text") not in (None, r.get("text")) and r.get("w"):   # retyped: the width changed
                    J = {"Left": 0.0, "Center": 0.5, "Right": 1.0}.get(r.get("justify"), 0.0)
                    H = {"left": 0.0, "center": 0.5, "right": 1.0}.get(r.get("ha"), 0.0)
                    new = new + A @ np.array([(c["w"] / s - r["w"]) * (H - J), 0.0])
                if misfit > 0.01:
                    warn(f"{n}: reshaped (its points moved apart by {misfit:.2f} pt): only its move is carried back")
                    rot, s = 0.0, 1.0
                elif shear > SHEAR_TOL or flip:
                    warn(f"{n}: {'mirrored' if flip else 'sheared or stretched unevenly'}: carried back as turn "
                         f"{rot:.1f} deg and scale {s:.3f}")
                d = new - at
                if parent in frames and parent != n:
                    fd, frot, fs = frames[parent]
                    d, rot, s = d - fd, rot - frot, s / fs
        if r["kind"] == "paint" and n.endswith((".legend",)) or "legend" in n.rsplit(".", 1)[-1]:
            if abs(rot) > ROT_TOL or abs(s - 1) > SCALE_TOL:
                warn(f"{n}: a legend cannot turn or scale in matplotlib: moved only")
            rot, s = 0.0, 1.0
        if np.linalg.norm(d) > TOL:
            add(n, dx=float(d[0]), dy=float(d[1]))
        if abs(rot) > ROT_TOL:
            add(n, rot=rot)
        if abs(s - 1) > SCALE_TOL:
            add(n, scale=s)
        for key in PROPS:
            new, old = c.get(key), r.get(key)
            if new is not None and old is not None and new != old:
                add(n, **{key: new})
        if any(r.get(k) is not None and c.get(k) is None for k in ("fill", "stroke")):
            warn(f"{n}: recoloured in part (or with a gradient or pattern): not carried back")

    known = set(st["ids"])                             # objects drawn new become overlays new<k>
    k = 1 + max([int(m[3:]) for m in edits if m.startswith("new") and m[3:].isdigit()], default=-1)
    for i in _new_roots(nodes, known):
        for spec in _new_specs(nodes[i]["geo"], warn):
            edits[f"new{k}"] = {"new": spec}
            k += 1
    for e in edits.values():                           # undone turns and moves go
        for k, tol in (("dx", TOL), ("dy", TOL), ("rot", ROT_TOL)):
            if k in e and abs(e[k]) < tol:
                del e[k]
    keep = {n: e for n, e in edits.items() if set(e) - {"sig", "was"} and not ("new" in e and e.get("hidden"))}
    return keep, warns


def pull(state_file):
    t0 = time.time()
    st = json.loads(pathlib.Path(state_file).read_text())
    nodes = read(st["vcfile"])
    t1 = time.time()
    edits, warns = diff(st, nodes)
    pathlib.Path(st["edits"]).write_text(json.dumps(edits, indent=1, sort_keys=True) + "\n")
    for w in warns:
        say(w)
    say(f"pull: {len(edits)} edited objects (read {t1 - t0:.2f} s, diff {time.time() - t1:.2f} s)")
    return st, edits, warns


# ---------------------------------------------------------------- watcher
TOAST = r"""
import sys, tkinter as tk
title, body, secs = sys.argv[1], sys.argv[2], int(sys.argv[3])
r = tk.Tk(); r.overrideredirect(True); r.attributes("-topmost", True)
f = tk.Frame(r, bg="#fff8e1" if "warning" in title else "#e8f5e9", bd=1, relief="solid"); f.pack()
tk.Label(f, text=title, font=("DejaVu Sans", 11, "bold"), bg=f["bg"], anchor="w").pack(fill="x", padx=10, pady=(6, 0))
tk.Label(f, text=body, font=("DejaVu Sans", 10), bg=f["bg"], justify="left", anchor="w", wraplength=520).pack(
    fill="x", padx=10, pady=(2, 8))
r.update_idletasks()
r.geometry(f"+{r.winfo_screenwidth() - r.winfo_reqwidth() - 24}+48")
r.bind("<Button-1>", lambda e: r.destroy()); r.after(secs * 1000, r.destroy); r.mainloop()
"""


def notify(title, lines, secs=6):
    """Show a save's result: FIGSYNC_NOTIFY, else notify-send, else a small Tk window (the log keeps everything)."""
    import shlex
    body = "\n".join(lines[:12]) + (f"\n... {len(lines) - 12} more in the log" if len(lines) > 12 else "")
    cmd = shlex.split(os.environ.get("FIGSYNC_NOTIFY", "")) or (["notify-send"] if shutil.which("notify-send") else [])
    if cmd:
        try:
            if subprocess.run([*cmd, title, body], capture_output=True, timeout=20).returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    if os.environ.get("DISPLAY"):
        subprocess.Popen([sys.executable, "-c", TOAST, title, body, str(secs + 2 * bool(lines[1:]))],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _redraw(st):
    """Draw the figure again from the pickled build (fast), else rerun the script; returns (ok, output)."""
    pkl = pathlib.Path(st.get("pickle", ""))
    if pkl.is_file():
        try:
            fig = pickle.loads(pkl.read_bytes())
            sys.argv = [st["rerun"][1]]
            out = []
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                attach(fig, st["stem"], edit=False)
                for path, kw in st["saves"]:
                    fig.savefig(path, **_unbox(kw))
                for src, dst in st.get("copies", []):
                    _copy(pathlib.Path(src), pathlib.Path(dst))
            out = buf.getvalue().splitlines()
            return True, out
        except Exception as exc:                       # fall back to the script
            say(f"fast redraw failed ({exc}); running the script")
    r = subprocess.run(st["rerun"], cwd=st["cwd"], capture_output=True, text=True)
    out = [x for x in (r.stdout + r.stderr).splitlines() if x.startswith("figsync")]
    return r.returncode == 0, out if r.returncode == 0 else [r.stderr[-2000:]]


def watch(state_file, poll=0.25):
    st = json.loads(pathlib.Path(state_file).read_text())
    vc = pathlib.Path(st["vcfile"])
    last = vc.stat().st_mtime
    say(f"watching {vc}")
    gui = not os.environ.get("FIGSYNC_NOGUI")
    while True:
        time.sleep(poll)
        try:
            m = vc.stat().st_mtime
        except FileNotFoundError:
            continue
        if m == last:
            continue
        time.sleep(poll)                       # let the save finish
        last = vc.stat().st_mtime
        t0 = time.time()
        try:
            _, edits, warns = pull(state_file)
            ok, out = _redraw(st)
            msgs = [x.removeprefix("figsync: ") for x in out if x.startswith("figsync")]
            say(f"{time.strftime('%H:%M:%S')} {'synced' if ok else 'FAILED'}: {len(edits)} edits ({time.time() - t0:.1f} s)")
            if out:
                print("\n".join(out), flush=True)
            if gui:
                lines = warns + msgs
                notify(f"figsync: {'synced' if ok else 'script FAILED'} {len(edits)} edits"
                       + (f", {len(lines)} warnings" if lines else ""), lines or ["PDF/PNG updated"])
        except Exception as exc:                # keep watching
            say(f"{exc}")
            if gui:
                notify("figsync warning", [str(exc)])


# ---------------------------------------------------------------- the one call in a plot script
def _copy(src, dst):
    import filecmp
    if src.exists() and dst.parent.exists() and not (dst.exists() and filecmp.cmp(src, dst, shallow=False)):
        shutil.copy2(src, dst)
        say(f"copied {src.name} to {dst}")


def _box(kw):
    """savefig keywords as JSON (a Bbox becomes its bounds)."""
    from matplotlib.transforms import Bbox
    return {k: ({"bbox": v.bounds} if isinstance(v, Bbox) else v) for k, v in kw.items()
            if isinstance(v, (Bbox, str, int, float, bool, type(None), dict))}


def _unbox(kw):
    from matplotlib.transforms import Bbox
    return {k: (Bbox.from_bounds(*v["bbox"]) if isinstance(v, dict) and "bbox" in v else v) for k, v in kw.items()}


def _patch_svg(svg, hidden, frames):
    """Hidden artists go in as hidden objects (Layers panel: switch one on to show it again); the panel frames get a
    clear fill, since VectorCraft drops a path without fill and stroke."""
    s = svg.read_text()
    for n in hidden:
        s = s.replace(f'<g id="{n}">', f'<g id="{n}" style="display:none">', 1)
    for n in frames:
        s = re.sub(rf'(<g id="{re.escape(n)}">\s*<path [^>]*?style=")fill: none', r"\1fill: #000000; fill-opacity: 0", s, 1)
    svg.write_text(s)


def attach(fig, stem, edit=None, copies=()):
    """Name every artist, apply <stem>.edits.json; with --edit (or --edit=<stem name>, or edit=True) open the figure
    in VectorCraft. copies: (output, destination) pairs copied after the script ends, when the output changed."""
    import atexit
    from matplotlib.patches import Rectangle
    t0 = time.time()
    stem = pathlib.Path(stem)
    edits_file = stem.with_name(stem.name + ".edits.json")
    pairs = [(stem.parent / src, pathlib.Path(dst)) for src, dst in copies]
    atexit.register(lambda: [_copy(s, d) for s, d in pairs])
    flags = [a for a in sys.argv[1:] if a == "--edit" or a.startswith("--edit=")]
    edit = edit if edit is not None else any(a in ("--edit", f"--edit={stem.name}") for a in flags)
    loaded = json.loads(edits_file.read_text()) if edits_file.exists() else {}
    engine = fig.get_layout_engine()
    if (loaded or edit) and engine is not None and type(engine).__name__ != "PlaceHolderLayoutEngine":
        fig.canvas.draw()                                   # lay out once, then freeze: moved panels stay moved
        fig.set_layout_engine("none")
    work = stem.parent / "figures"
    pkl = work / f"{stem.name}.figsync.pkl"
    if edit:
        work.mkdir(exist_ok=True)
        try:                                                # the build before any edit: fast redraws on each save
            pkl.write_bytes(pickle.dumps(fig))
        except Exception as exc:
            say(f"figure not picklable ({exc}): each save reruns the script")
            pkl.unlink(missing_ok=True)
    legacy = _legacy_names(fig)
    names = name_artists(fig)
    sigs = {n: _sig(a) for n, a in names.items()}          # before any edit changes a text
    orig = {n: _values(a) for n, a in names.items()}
    base = resolve(copy.deepcopy(loaded), names, legacy)
    anchors = apply(fig, base, names)
    clean = {n: {k: v for k, v in e.items() if k != "skip"} for n, e in base.items() if set(e) - {"sig", "was", "skip"}}
    if clean != loaded:                                     # names migrated, edits overtaken by the script
        edits_file.write_text(json.dumps(clean, indent=1, sort_keys=True) + "\n")
    if not edit:
        return names
    t1 = time.time()
    import matplotlib
    svg, vcfile, state = (work / f"{stem.name}.{x}" for x in ("figsync.svg", "vectorcraft", "figsync.json"))
    if vcfile.exists():                                     # objects figsync cannot carry back stay in this copy
        shutil.copy2(vcfile, vcfile.with_suffix(".prev.vectorcraft"))
    hidden = [n for n, e in base.items() if e.get("hidden") and n in names]
    frames = []
    for n, a in names.items():                              # each panel's frame: how the whole panel moved
        if n.count(".") == 0 and hasattr(a, "transAxes"):
            frames.append(a.add_patch(Rectangle((0, 0), 1, 1, transform=a.transAxes, fill=False, lw=0, ec="none",
                                                clip_on=False, gid=f"{n}.frame", zorder=-100)))
    for n in hidden:
        names[n].set_visible(True)
    with matplotlib.rc_context({"svg.fonttype": "none"}):
        fig.savefig(svg, format="svg")          # whole canvas, no tight crop: page points = figure points
    for n in hidden:
        names[n].set_visible(False)
    for f in frames:
        names[f.get_gid()] = f
        f.remove()
    _patch_svg(svg, hidden, [f.get_gid() for f in frames])
    t2 = time.time()
    fonts = [{"command": "text.replaceFont", "params": {"from": {"family": f, "style": a}, "to": {"family": f, "style": b}}}
             for f, a, b in FONTS]
    nodes = read(svg, pre=fonts, export=["--export", str(vcfile)])   # one round trip: import, tree, save
    svg.unlink()
    ref = reference(nodes, names, anchors, orig)
    for f in frames:
        del names[f.get_gid()]
    for n, r in ref.items():
        if "sig" in r:
            r["sig"] = sigs.get(n, r["sig"])
    script = pathlib.Path(sys.argv[0]).resolve()
    saves = []
    if pkl.exists():                                        # record how the script saves this figure
        orig_save = fig.savefig

        def savefig(fname, *args, **kw):
            saves.append((str(pathlib.Path(fname).resolve()), _box(kw)))
            return orig_save(fname, *args, **kw)
        fig.savefig = savefig

    def write_state():
        state.write_text(json.dumps({
            "vcfile": str(vcfile), "edits": str(edits_file), "stem": str(stem), "base": clean, "ref": ref,
            "ids": sorted(nodes), "cwd": os.getcwd(), "pickle": str(pkl) if saves else "", "saves": saves,
            "copies": [(str(s), str(d)) for s, d in pairs],
            "rerun": [sys.executable, str(script), *[a for a in sys.argv[1:] if a not in flags]]}))
    write_state()
    atexit.register(write_state)                            # again at the end, with the saves recorded
    msg = f"{len(ref)} named objects in {vcfile} (attach {t1 - t0:.2f} s, svg {t2 - t1:.2f} s, " \
          f"VectorCraft {time.time() - t2:.2f} s)"
    if os.environ.get("FIGSYNC_NOGUI"):            # tests: no watcher, no GUI; run `figsync.py pull` by hand
        say(msg)
        return names
    log = work / (stem.name + ".figsync.log")
    unit = "figsync-watch-" + "".join(c if c.isalnum() or c in "-_" else "_" for c in stem.name)
    watcher = [sys.executable, "-u", __file__, "watch", str(state)]
    r = None
    if shutil.which("systemd-run") and shutil.which("systemctl"):   # outlives the shell that started it
        subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True)
        subprocess.run(["systemctl", "--user", "reset-failed", unit], capture_output=True)
        r = subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}",
                            "-p", f"StandardOutput=file:{log}", "-p", "StandardError=inherit", *watcher])
    if r is None or r.returncode:
        pidf = work / (stem.name + ".figsync.pid")
        if pidf.exists():
            try:
                os.kill(int(pidf.read_text()), 15)
            except (OSError, ValueError):
                pass
        with open(log, "a") as fh:
            p = subprocess.Popen(watcher, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        pidf.write_text(str(p.pid))
        unit = f"pid {p.pid}"
    subprocess.Popen([*__import__("shlex").split(OPEN), str(vcfile)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    say(f"{msg}; edit it in VectorCraft, Ctrl+S writes {edits_file.name} and redraws "
        f"(log figures/{stem.name}.figsync.log, watcher unit {unit})")
    return names


if __name__ == "__main__":
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == "pull":
        _, e, _ = pull(path)
        print(json.dumps(e, indent=1))
    elif cmd == "watch":
        watch(path)

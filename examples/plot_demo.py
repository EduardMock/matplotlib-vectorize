"""Demo: a figure with two panels and labelled clusters. Run `python plot_demo.py --edit` to edit it in a vector editor."""
import pathlib
import sys

import matplotlib
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills" / "matplotlib-vectorize" / "scripts"))
import figsync  # noqa: E402  (import figsync before you make the figure: it records the line that makes each artist)

if "--edit" not in sys.argv:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

rng = np.random.default_rng(0)
centres = {"A": (0.0, 0.0), "B": (3.0, 1.0), "C": (1.5, 3.0)}
shares = {"A": 33, "B": 41, "C": 26}
colours = {"A": "#0072B2", "B": "#E69F00", "C": "#009E73"}

fig, (ax, bx) = plt.subplots(1, 2, figsize=(7, 3.2), gridspec_kw={"width_ratios": [1.4, 1]})
for k, c in centres.items():
    pts = rng.normal(c, 0.45, size=(300, 2))
    ax.scatter(*pts.T, s=4, color=colours[k], alpha=0.6, linewidths=0)
    ax.annotate(f"{k} {shares[k]}%", xy=c, xytext=(c[0] + 0.9, c[1] - 0.9), fontsize=9,
                fontweight="bold", color="white", arrowprops=dict(arrowstyle="-", color="0.3", lw=0.8),
                bbox=dict(boxstyle="round,pad=0.25", fc=colours[k], ec="none"))
ax.set_xlabel("PC1")
ax.set_ylabel("PC2")
ax.text(-0.12, 1.02, "a", transform=ax.transAxes, fontweight="bold", fontsize=11)
bx.bar(list(centres), list(shares.values()), color=list(colours.values()))
bx.set_ylabel("population / %")
bx.text(-0.2, 1.02, "b", transform=bx.transAxes, fontweight="bold", fontsize=11)
fig.tight_layout()

figsync.attach(fig, HERE / "demo")
fig.savefig(HERE / "demo.pdf")
fig.savefig(HERE / "demo.png", dpi=200)

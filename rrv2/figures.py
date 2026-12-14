"""The style of every figure both projects draw: made at the size it is printed in a two-column IEEE paper
(3.5 in for one column, 7.16 in across both), serif, 8 pt with 9 pt axis labels and 7 pt legends, PNG at 300 dpi.
A figure has no title (its caption is the paper's) and names no run, code version or robot chip; axes read
"Quantity (unit)", panels are (a), (b), and robots are Robot 1, Robot 2 in the order the team holds them."""
from __future__ import annotations

import functools

COLUMN_IN, PAGE_IN = 3.5, 7.16
IEEE = {"font.family": "serif", "text.usetex": False, "mathtext.fontset": "dejavuserif", "font.size": 8,
        "axes.labelsize": 9, "axes.titlesize": 9, "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 7,
        "axes.grid": True, "grid.linestyle": "--", "grid.linewidth": 0.5, "grid.alpha": 0.5, "axes.linewidth": 0.5,
        "lines.linewidth": 1.0, "axes.spines.top": True, "axes.spines.right": True, "savefig.dpi": 300}
TOL_MUTED = {"indigo": "#332288", "cyan": "#88CCEE", "teal": "#44AA99", "green": "#117733", "olive": "#999933",
             "sand": "#DDCC77", "rose": "#CC6677", "wine": "#882255", "purple": "#AA4499"}
INK, MUTED, BAND, INVALID = "#0b0b0b", "#52514e", "#eeedea", "#e9e8e2"


def styled(draw):
    """`draw`, run in the IEEE style whatever the caller's settings."""
    @functools.wraps(draw)
    def in_style(*args, **kwargs):
        import matplotlib
        with matplotlib.rc_context(IEEE):
            return draw(*args, **kwargs)
    return in_style


def robot_names(count: int) -> list[str]:
    return [f"Robot {i + 1}" for i in range(count)]


def panel_label(ax, label: str):
    """(a), (b), ... in bold at a panel's top left, outside its axes, left of the y label. Call it once the axes are labelled."""
    fig = ax.figure
    fig.canvas.draw()
    left = ax.yaxis.get_tightbbox(fig.canvas.get_renderer()).x0 - ax.get_window_extent().x0
    ax.annotate(label, (0, 1), xycoords="axes fraction", xytext=(left * 72 / fig.dpi - 2, 0), textcoords="offset points",
                ha="right", va="top", fontsize=9, fontweight="bold")

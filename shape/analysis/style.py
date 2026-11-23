"""The shape project's paper figures: IEEE column widths (3.5 in, or 7.16 in across both), 8 pt Times, 600 dpi."""

COLUMN_IN, PAGE_IN = 3.5, 7.16
IEEE = {"font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"], "mathtext.fontset": "stix",
        "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
        "legend.fontsize": 7, "axes.linewidth": 0.5, "lines.linewidth": 0.8, "xtick.major.width": 0.5,
        "ytick.major.width": 0.5, "xtick.major.size": 2.5, "ytick.major.size": 2.5, "savefig.dpi": 600}
INK, MUTED, BAND, GRID, INVALID = "#0b0b0b", "#52514e", "#eeedea", "#dddcd6", "#e9e8e2"

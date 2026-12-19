"""The daily report's two charts, drawn as PNG pictures (email apps do not run scripts and Gmail hides SVG).

matplotlib is installed only in the report job (requirements-report.txt), so it is imported inside the functions:
the live app on Vercel never loads it.

Look (dataviz skill): one series per chart, so no legend except where a status marker needs its words; the data in
blue #257de0; a failed check in the status red #dc3c3d, always named "Failed check"; light grid, no frame, text in
#191919 / #666666 on white.
"""
import io
from datetime import timedelta

from django.utils import timezone

BLUE = "#257de0"
RED = "#dc3c3d"
INK = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
SIZE = (6.0, 2.2)  # inches, at 200 dpi: 1200 × 440 px, shown 600 px wide (sharp on phones)
DPI = 200


def _plt():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "text.color": INK, "axes.labelcolor": MUTED,
        "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": GRID, "axes.linewidth": 0.8,
    })
    return plt


def _style(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, pad=4)


def _png(fig):
    plt = _plt()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=DPI, facecolor="white", bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)
    return buffer.getvalue()


def activity_png(changes_by_hour, start):
    """24 bars: changes made in each hour from 22:00 IST. The busiest hour carries its number."""
    plt = _plt()
    from matplotlib.ticker import MaxNLocator

    fig, ax = plt.subplots(figsize=SIZE)
    hours = range(len(changes_by_hour))
    ax.bar(hours, changes_by_hour, width=0.72, color=BLUE, linewidth=0)
    local = timezone.localtime(start)
    ax.set_xticks(list(range(0, 24, 3)))
    ax.set_xticklabels([(local + timedelta(hours=h)).strftime("%H:%M") for h in range(0, 24, 3)])
    ax.set_xlim(-0.6, 23.6)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=4))
    top = max(changes_by_hour or [0])
    ax.set_ylim(0, max(1, top) * 1.22)
    if top:
        busiest = changes_by_hour.index(top)
        ax.annotate(f"{top}", (busiest, top), xytext=(0, 3), textcoords="offset points", ha="center",
                    va="bottom", fontsize=8, color=INK, fontweight="bold")
    ax.set_ylabel("Changes")
    _style(ax)
    return _png(fig)


def response_png(points, start, end):
    """Database response (ms) through the day; failed checks as red markers on the baseline, named in a legend."""
    plt = _plt()
    import matplotlib.dates as mdates

    fig, ax = plt.subplots(figsize=SIZE)
    tz = timezone.get_current_timezone()
    ok = [(t, ms) for t, ms, good in points if good and ms is not None]
    failed = [t for t, _ms, good in points if not good]
    if ok:
        # A failed check breaks the line (NaN), so no line is drawn across a time the database did not answer.
        times = [t for t, _ms, _good in points]
        values = [ms if good and ms is not None else float("nan") for _t, ms, good in points]
        ax.plot(times, values, color=BLUE, linewidth=2, marker="o", markersize=4, markeredgecolor="white",
                markeredgewidth=0.8, label="Database response (ms)", zorder=3)
        top = max(ms for _t, ms in ok)
        ax.set_ylim(0, top * 1.3 + 1)
    else:
        ax.set_ylim(0, 10)
    if failed:
        ax.scatter(failed, [0] * len(failed), s=46, color=RED, marker="X", linewidths=0.5, edgecolors="white",
                   label="Failed check", zorder=4, clip_on=False)
    if not points:
        ax.text(0.5, 0.5, "No readings in this period", transform=ax.transAxes, ha="center", va="center",
                color=MUTED, fontsize=9)
    if ok and failed:
        ax.legend(loc="upper left", frameon=False, ncol=2, fontsize=8, handlelength=1.4)
    ax.set_xlim(start, end)
    ax.xaxis.set_major_locator(mdates.HourLocator(byhour=range(1, 24, 3), tz=tz))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=tz))
    ax.set_ylabel("ms")
    _style(ax)
    return _png(fig)

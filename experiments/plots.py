"""
Figures de l'article (matplotlib, PNG 300 dpi), lues dans les CSV de
results/. Chaque strategie garde toujours la meme couleur.
"""

import csv
import os
import statistics

import matplotlib
import matplotlib.patches
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ORDER = ["selfish", "nash", "cbba", "optimum", "fixed1", "fixed2", "fixed3"]
LABELS = {
    "selfish": "(1) Selfish",
    "nash": "(2) Nash",
    "cbba": "(3) CBBA",
    "optimum": "(4) Optimum",
    "fixed1": "Fixed 1x/day",
    "fixed2": "Fixed 2x/day",
    "fixed3": "Fixed 3x/day",
}
# Palette categorielle de reference (ordre fixe, jamais cycle).
COLORS = {
    "selfish": "#257de0",
    "nash": "#f47230",
    "cbba": "#00b894",
    "optimum": "#f2a600",
    "fixed1": "#ee7fac",
    "fixed2": "#008a17",
    "fixed3": "#6a4ce2",
}
TEXT = "#191919"
TEXT2 = "#666666"
GRID = "#e5e5e5"
RATE_LABEL = {"mqtt": "Fill rate 7.5 %/h (MQTT simulator)",
              "lent": "Fill rate 3.5 %/h (sensitivity)"}

plt.rcParams.update({
    "font.size": 8,
    "axes.edgecolor": TEXT2,
    "axes.labelcolor": TEXT,
    "xtick.color": TEXT2,
    "ytick.color": TEXT2,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "axes.axisbelow": True,
    "legend.frameon": False,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})


def read(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (TypeError, ValueError):
                pass
    return rows


def _bar_panel(ax, rows, metric, ylabel, strategies):
    xs, means, stds, colors = [], [], [], []
    for s in strategies:
        vals = [r[metric] for r in rows if r["strategy"] == s]
        if not vals:
            continue
        xs.append(LABELS[s])
        means.append(statistics.mean(vals))
        stds.append(statistics.stdev(vals) if len(vals) > 1 else 0.0)
        colors.append(COLORS[s])
    bars = ax.bar(xs, means, yerr=stds, color=colors, width=0.6,
                  edgecolor="white", linewidth=1.0,
                  error_kw={"elinewidth": 0.8, "capsize": 2,
                            "ecolor": TEXT2})
    for b, m, sd in zip(bars, means, stds):
        ax.annotate(f"{m:.0f}" if abs(m) >= 10 else f"{m:.2f}",
                    (b.get_x() + b.get_width() / 2, b.get_height() + sd),
                    xytext=(0, 2), textcoords="offset points",
                    ha="center", va="bottom", fontsize=6.5, color=TEXT)
    ax.set_ylabel(ylabel)
    ax.tick_params(axis="x", labelrotation=30)
    for lbl in ax.get_xticklabels():
        lbl.set_ha("right")


def fig_by_rate(runs, metric, ylabel, fname, out, strategies=ORDER):
    base = [r for r in runs if not r.get("failure")]
    rates = [x for x in ("mqtt", "lent")
             if any(r["fill_rate"] == x for r in base)]
    fig, axes = plt.subplots(1, len(rates), figsize=(3.4 * len(rates), 2.6),
                             sharey=False)
    if len(rates) == 1:
        axes = [axes]
    for ax, rate in zip(axes, rates):
        _bar_panel(ax, [r for r in base if r["fill_rate"] == rate],
                   metric, ylabel, strategies)
        ax.set_title(RATE_LABEL[rate], fontsize=8, color=TEXT)
    fig.savefig(os.path.join(out, "figures", fname))
    plt.close(fig)


def fig_jain(runs, out):
    base = [r for r in runs if not r.get("failure") and r["fill_rate"] == "mqtt"]
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    width = 0.38
    series = [("jain_km", "Distance (km)", "#257de0"),
              ("jain_volume", "Collected volume", "#f47230")]
    for i, (metric, name, color) in enumerate(series):
        means = [statistics.mean([r[metric] for r in base if r["strategy"] == s])
                 for s in ORDER]
        xs = [k + (i - 0.5) * width for k in range(len(ORDER))]
        ax.bar(xs, means, width=width, color=color, edgecolor="white",
               linewidth=1.0, label=name)
    ax.set_xticks(range(len(ORDER)), [LABELS[s] for s in ORDER],
                  rotation=30, ha="right")
    ax.set_ylim(0, 1.05)
    ax.axhline(0.25, color=TEXT2, linewidth=0.6, linestyle=":")
    ax.text(len(ORDER) - 0.5, 0.27, "1/N", color=TEXT2, fontsize=6.5,
            ha="right")
    ax.set_ylabel("Jain index")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2,
              fontsize=7)
    fig.savefig(os.path.join(out, "figures", "fig_jain.png"))
    plt.close(fig)


def fig_convergence(out):
    epochs = read(os.path.join(out, "cbba_epochs.csv"))
    conv = read(os.path.join(out, "convergence_failure.csv"))
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.5))

    its = [int(r["iterations"]) for r in epochs if not r.get("failure")]
    top = max(its) if its else 1
    counts = [its.count(k) for k in range(top + 1)]
    ax = axes[0]
    ax.bar(range(top + 1), [c / len(its) * 100 for c in counts],
           color=COLORS["cbba"], width=0.7, edgecolor="white")
    ax.set_xlabel("CBBA iterations to convergence")
    ax.set_ylabel("Decision epochs (%)")
    ax.set_title(f"Dynamic runs ({len(its)} epochs)", fontsize=8, color=TEXT)

    ax = axes[1]
    sizes = sorted({int(r["n_bins"]) for r in conv})
    before = [[r["iterations"] for r in conv if int(r["n_bins"]) == n]
              for n in sizes]
    after = [[r["iterations_after_failure"] for r in conv
              if int(r["n_bins"]) == n] for n in sizes]
    pos = range(len(sizes))
    b1 = ax.boxplot(before, positions=[p - 0.18 for p in pos], widths=0.3,
                    patch_artist=True, showfliers=True)
    b2 = ax.boxplot(after, positions=[p + 0.18 for p in pos], widths=0.3,
                    patch_artist=True, showfliers=True)
    for box, color in ((b1, COLORS["cbba"]), (b2, "#ec4647")):
        for patch in box["boxes"]:
            patch.set_facecolor(color)
            patch.set_edgecolor(TEXT2)
        for part in ("medians", "whiskers", "caps"):
            for line in box[part]:
                line.set_color(TEXT2)
        for f in box["fliers"]:
            f.set_markeredgecolor(TEXT2)
            f.set_markersize(3)
    ax.set_xticks(list(pos), [str(n) for n in sizes])
    ax.set_xlabel("Bins to allocate")
    ax.set_ylabel("Iterations")
    ax.legend([b1["boxes"][0], b2["boxes"][0]],
              ["Initial allocation", "After a truck failure"], fontsize=7,
              loc="upper left")
    ax.set_title("Frozen instances (4 trucks)", fontsize=8, color=TEXT)
    fig.savefig(os.path.join(out, "figures", "fig_convergence.png"))
    plt.close(fig)


def fig_poa(out):
    snaps = read(os.path.join(out, "poa_snapshots.csv"))
    epochs = read(os.path.join(out, "poa_epochs.csv"))
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.5))

    ax = axes[0]
    poa = sorted(r["poa"] for r in epochs if r["opt"] > 1e-9)
    n = len(poa)
    ax.step(poa, [(i + 1) / n * 100 for i in range(n)], where="post",
            color=COLORS["nash"], linewidth=2)
    ax.set_xlabel("Price of anarchy (opt / worst Nash)")
    ax.set_ylabel("Decision epochs (%, cumulative)")
    share = sum(1 for p in poa if p > 1 + 1e-9) / n * 100 if n else 0
    ax.set_title(f"Dynamic runs: PoA > 1 in {share:.0f} % of epochs",
                 fontsize=8, color=TEXT)

    ax = axes[1]
    sizes = sorted({int(r["n_bins"]) for r in snaps})
    for key, label, color in (
        ("nash_efficiency", "(2) Worst Nash", COLORS["nash"]),
        ("selfish_efficiency", "(1) Selfish", COLORS["selfish"]),
    ):
        means = [statistics.mean([r[key] for r in snaps
                                  if int(r["n_bins"]) == s]) for s in sizes]
        ax.plot(sizes, means, color=color, linewidth=2, marker="o",
                markersize=4, label=label)
        ax.annotate(label, (sizes[-1], means[-1]), xytext=(4, 0),
                    textcoords="offset points", fontsize=7, color=TEXT,
                    va="center")
    ax.axhline(1.0, color=COLORS["optimum"], linewidth=2)
    ax.annotate("(4) Optimum", (sizes[0], 1.0), xytext=(0, 3),
                textcoords="offset points", fontsize=7, color=TEXT)
    ax.set_xlabel("Bins to allocate")
    ax.set_ylabel("Utility / optimum")
    ax.set_xlim(sizes[0] - 1, sizes[-1] + 6)
    ax.legend(fontsize=7, loc="lower right")
    ax.set_title("Frozen instances (mean)", fontsize=8, color=TEXT)
    fig.savefig(os.path.join(out, "figures", "fig_poa.png"))
    plt.close(fig)


def fig_shapley(out):
    rows = read(os.path.join(out, "coalitions.csv"))
    trucks = ["T001", "T002", "T003", "T004"]
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    width = 0.38
    series = [("phi", "Shapley value", "#257de0"),
              ("plan_utility", "Own route utility", "#f47230")]
    for i, (key, name, color) in enumerate(series):
        means = [statistics.mean([r[f"{key}_{t}"] for r in rows])
                 for t in trucks]
        xs = [k + (i - 0.5) * width for k in range(len(trucks))]
        ax.bar(xs, means, width=width, color=color, edgecolor="white",
               linewidth=1.0, label=name)
    ax.set_xticks(range(len(trucks)), trucks)
    ax.set_ylabel("Utility (mean per instance)")
    core = sum(1 for r in rows if r["shapley_in_core"] in (True, "True")) / len(rows) * 100
    ax.set_title(f"Shapley in the core: {core:.0f} % of instances",
                 fontsize=8, color=TEXT)
    ax.legend(fontsize=7)
    fig.savefig(os.path.join(out, "figures", "fig_shapley.png"))
    plt.close(fig)


def fig_failure(runs, out):
    rows = [r for r in runs if r["fill_rate"] == "mqtt"
            and r["strategy"] in ("nash", "cbba", "optimum")]
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    width = 0.38
    strategies = ["nash", "cbba", "optimum"]
    for i, (failed, name, color) in enumerate(
            ((False, "No failure", "#257de0"),
             (True, "T003 fails (Tue 18:10)", "#ec4647"))):
        means = []
        for s in strategies:
            vals = [r["overflows"] for r in rows if r["strategy"] == s
                    and bool(r.get("failure")) == failed]
            means.append(statistics.mean(vals) if vals else 0.0)
        xs = [k + (i - 0.5) * width for k in range(len(strategies))]
        ax.bar(xs, means, width=width, color=color, edgecolor="white",
               linewidth=1.0, label=name)
    ax.set_xticks(range(len(strategies)), [LABELS[s] for s in strategies])
    ax.set_ylabel("Overflows per week")
    ax.legend(fontsize=7)
    fig.savefig(os.path.join(out, "figures", "fig_failure.png"))
    plt.close(fig)


def fig_c_tradeoff(runs, out):
    """Compromis debordements / km / equite selon c (rythme MQTT)."""
    path = os.path.join(out, "c_sweep_runs.csv")
    if not os.path.exists(path):
        return
    rows = [r for r in read(path) if r["fill_rate"] == "mqtt"]
    fixed = [r for r in runs if r["strategy"] == "fixed1"
             and r["fill_rate"] == "mqtt" and not r.get("failure")]
    cs = sorted({r["distance_cost"] for r in rows})
    panels = [("overflow_hours", "Bin-hours in overflow / week"),
              ("km_total", "Distance per week (km)"),
              ("jain_km", "Jain index (km)")]
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.4))
    for ax, (metric, ylabel) in zip(axes, panels):
        for s in ("cbba", "optimum"):
            ys = [statistics.mean([r[metric] for r in rows
                                   if r["strategy"] == s
                                   and r["distance_cost"] == c]) for c in cs]
            ax.plot(cs, ys, color=COLORS[s], linewidth=2, marker="o",
                    markersize=4, label=LABELS[s])
        if fixed and metric != "jain_km":
            ref = statistics.mean([r[metric] for r in fixed])
            ax.axhline(ref, color=COLORS["fixed1"], linewidth=1.2,
                       linestyle="--", label=LABELS["fixed1"])
        ax.axvline(0.04, color=TEXT2, linewidth=0.6, linestyle=":")
        if metric == "overflow_hours":
            ax.set_yscale("log")
        ax.set_xlabel("Distance cost c (per km)")
        ax.set_ylabel(ylabel)
    axes[1].legend(fontsize=6.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "figures", "fig_c_tradeoff.png"))
    plt.close(fig)


def fig_grouping(out):
    """Km et debordements avec / sans collecte groupee (rythme MQTT)."""
    path = os.path.join(out, "grouping_runs.csv")
    if not os.path.exists(path):
        return
    rows = [r for r in read(path) if r["fill_rate"] == "mqtt"]
    strategies = [s for s in ("selfish", "nash", "cbba", "optimum")
                  if any(r["strategy"] == s for r in rows)]
    panels = [("km_total", "Distance per week (km)"),
              ("overflows", "Overflows per week")]
    variants = [(False, "Without grouping", "////"),
                (True, "With grouping (>= 60 %)", None)]
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.5))
    width = 0.38
    for ax, (metric, ylabel) in zip(axes, panels):
        for k, (on, label, hatch) in enumerate(variants):
            xs, ys = [], []
            for i, s in enumerate(strategies):
                vals = [r[metric] for r in rows if r["strategy"] == s
                        and (r["grouped_threshold"] != "") == on]
                if vals:
                    xs.append(i + (k - 0.5) * width)
                    ys.append(statistics.mean(vals))
            bars = ax.bar(xs, ys, width=width - 0.04,
                          color=[COLORS[s] for s in strategies],
                          alpha=0.45 if not on else 1.0, hatch=hatch,
                          edgecolor="white", linewidth=1.0, label=label)
            for b, y in zip(bars, ys):
                ax.annotate(f"{y:.0f}" if y >= 10 else f"{y:.1f}",
                            (b.get_x() + b.get_width() / 2, y),
                            xytext=(0, 2), textcoords="offset points",
                            ha="center", va="bottom", fontsize=6,
                            color=TEXT)
        ax.set_xticks(range(len(strategies)))
        ax.set_xticklabels([LABELS[s] for s in strategies])
        ax.set_ylabel(ylabel)
    handles = [
        matplotlib.patches.Patch(facecolor="#bbbbbb", hatch="////",
                                 edgecolor="white", label=variants[0][1]),
        matplotlib.patches.Patch(facecolor="#555555", label=variants[1][1]),
    ]
    axes[0].legend(handles=handles, fontsize=6.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "figures", "fig_grouping.png"))
    plt.close(fig)


def fig_front(runs, out):
    """
    Front km / debordements : chaque scenario est un point (moyenne
    sur les graines). Les tournees fixes 1x, 2x et 3x par jour sont
    reliees : c'est ce que l'on obtient en ajoutant des passages.
    """
    base = [r for r in runs if not r.get("failure")]
    rates = [x for x in ("mqtt", "lent")
             if any(r["fill_rate"] == x for r in base)]
    fig, axes = plt.subplots(1, len(rates), figsize=(3.5 * len(rates), 2.8))
    if len(rates) == 1:
        axes = [axes]
    fixed = ["fixed1", "fixed2", "fixed3"]
    for ax, rate in zip(axes, rates):
        pts = {}
        for s in ORDER:
            rs = [r for r in base if r["fill_rate"] == rate
                  and r["strategy"] == s]
            if rs:
                pts[s] = (statistics.mean(r["km_total"] for r in rs),
                          statistics.mean(r["overflows"] for r in rs))
        line = [pts[s] for s in fixed if s in pts]
        if len(line) > 1:
            ax.plot([p[0] for p in line], [p[1] for p in line],
                    color=TEXT2, linewidth=1.0, linestyle="--", zorder=1)
        # Decalage des etiquettes : Nash, CBBA et optimum sont
        # presque au meme point.
        offsets = {
            "selfish": (0, 7, "center"), "nash": (-6, -11, "right"),
            "cbba": (6, 4, "left"), "optimum": (-6, 4, "right"),
            "fixed1": (0, 7, "center"), "fixed2": (0, -12, "center"),
            "fixed3": (0, 7, "center"),
        }
        for s, (x, y) in pts.items():
            ax.scatter([x], [y], s=36, color=COLORS[s], zorder=3,
                       edgecolor="white", linewidth=1.0)
            dx, dy, ha = offsets[s]
            ax.annotate(LABELS[s], (x, y), xytext=(dx, dy),
                        textcoords="offset points", fontsize=6.5,
                        color=TEXT, ha=ha, va="center")
        ax.set_xscale("log")
        ax.set_yscale("symlog", linthresh=1.0)
        top = max(p[1] for p in pts.values())
        ax.set_ylim(-0.3, top * 4)
        xs = [p[0] for p in pts.values()]
        ax.set_xlim(min(xs) / 1.5, max(xs) * 1.5)
        ax.xaxis.set_major_formatter(
            matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}"))
        ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
        ax.set_xlabel("Distance per week (km, log scale)")
        ax.set_ylabel("Overflows per week")
        ax.set_title(RATE_LABEL[rate], fontsize=8, color=TEXT)
        ax.grid(True, axis="both", color=GRID, linewidth=0.6)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "figures", "fig_front.png"))
    plt.close(fig)


def make_all_figures(out="results"):
    runs = read(os.path.join(out, "runs.csv"))
    fig_by_rate(runs, "overflows", "Overflows per week", "fig_overflows.png", out)
    fig_by_rate(runs, "km_total", "Distance per week (km)", "fig_km.png", out)
    fig_by_rate(runs, "mean_fill_at_collection",
                "Mean fill at collection (%)", "fig_fill.png", out)
    fig_jain(runs, out)
    fig_convergence(out)
    fig_poa(out)
    fig_shapley(out)
    fig_failure(runs, out)
    fig_c_tradeoff(runs, out)
    fig_grouping(out)
    fig_front(runs, out)


if __name__ == "__main__":
    make_all_figures()

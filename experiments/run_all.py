"""
Reproduit toutes les experiences de l'article.

    python -m experiments.run_all            # campagne complete
    python -m experiments.run_all --quick    # verification rapide

Resultats dans results/ (tableaux CSV) et results/figures/ (PNG).
Tout est deterministe : memes graines => memes chiffres.
"""

import argparse
import csv
import math
import os
import statistics
import time
from multiprocessing import Pool

from experiments import config as cfg
from experiments.analysis import (
    cbba_convergence_and_failure,
    coalition_snapshot,
    poa_snapshot,
)
from experiments.simulator import Simulator
from experiments.strategies import (
    CBBAStrategy,
    FixedRoutesStrategy,
    NashStrategy,
    OptimumStrategy,
    SelfishStrategy,
)

STRATEGY_ORDER = ["selfish", "nash", "cbba", "optimum",
                  "fixed1", "fixed2", "fixed3"]
LABELS = {
    "selfish": "(1) Egoistes",
    "nash": "(2) Nash",
    "cbba": "(3) CBBA",
    "optimum": "(4) Optimum",
    "fixed1": "Fixes 1x/j",
    "fixed2": "Fixes 2x/j",
    "fixed3": "Fixes 3x/j",
}
# Panne pour la question 2 : T003 (le plus gros camion) tombe en
# panne le mardi a 18h10, pendant l'ouverture des quartiers D03/D04.
FAILURE = ("T003", 1 * 24 * 60 + 18 * 60 + 10)


def make_strategy(name, seed):
    if name == "selfish":
        return SelfishStrategy()
    if name == "nash":
        return NashStrategy(seed=seed)
    if name == "cbba":
        return CBBAStrategy()
    if name == "optimum":
        return OptimumStrategy()
    if name == "fixed1":
        return FixedRoutesStrategy(1)
    if name == "fixed2":
        return FixedRoutesStrategy(2)
    if name == "fixed3":
        return FixedRoutesStrategy(3)
    raise ValueError(name)


# Analyse de sensibilite du cout par km c (etape 5, point 2).
C_SWEEP = [0.04, 0.05, 0.06, 0.08, 0.10, 0.15, 0.20]
C_SWEEP_STRATEGIES = ["cbba", "optimum"]

# Collecte groupee : memes scenarios sans la regle (avant / apres).
GROUPING_STRATEGIES = ["selfish", "nash", "cbba", "optimum"]


def run_one(job):
    name, seed, days, rate, failure = job[:5]
    distance_cost = job[5] if len(job) > 5 else None
    grouped = job[6] if len(job) > 6 else "config"
    strategy = make_strategy(name, seed)
    sim = Simulator(strategy, seed, n_days=days, fill_rate=rate,
                    failure=failure, distance_cost=distance_cost,
                    grouped_threshold=grouped)
    row = sim.run()
    extra = {"poa": [], "cbba": []}
    if isinstance(strategy, NashStrategy):
        for r in strategy.poa_records:
            extra["poa"].append(dict(r, seed=seed, fill_rate=rate))
    if isinstance(strategy, CBBAStrategy):
        for r in strategy.records:
            extra["cbba"].append(dict(
                r, seed=seed, fill_rate=rate,
                failure=row["failure"],
            ))
    return row, extra


def write_csv(path, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow({
                k: (round(v, 6) if isinstance(v, float) else v)
                for k, v in r.items()
            })


def summarize(rows, keys, metrics):
    groups = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in keys), []).append(r)
    out = []
    for key, rs in groups.items():
        row = dict(zip(keys, key))
        row["runs"] = len(rs)
        for m in metrics:
            vals = [r[m] for r in rs if isinstance(r[m], (int, float))
                    and math.isfinite(r[m])]
            if not vals:
                continue
            row[f"{m}_mean"] = statistics.mean(vals)
            row[f"{m}_std"] = statistics.stdev(vals) if len(vals) > 1 else 0.0
        out.append(row)
    return out


RUN_METRICS = [
    "overflows", "overflow_hours", "collections", "mean_fill_at_collection",
    "km_total", "km_per_collection", "utility_total", "wasted_visits",
    "iterations_mean", "iterations_max", "not_converged",
    "jain_km", "jain_volume", "jain_utility",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true",
                        help="3 graines, 2 jours (verification)")
    parser.add_argument("--seeds", type=int, default=None)
    parser.add_argument("--days", type=int, default=cfg.DEFAULT_N_DAYS)
    parser.add_argument("--out", default="results")
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    args = parser.parse_args()

    n_seeds = args.seeds or (3 if args.quick else len(cfg.DEFAULT_SEEDS))
    seeds = list(range(1, n_seeds + 1))
    days = 2 if args.quick else args.days
    sizes = [4, 8, 12] if args.quick else [4, 8, 12, 16, 20]
    coalition_sizes = [4, 8] if args.quick else [4, 8, 12, 16]
    out = args.out
    os.makedirs(os.path.join(out, "figures"), exist_ok=True)
    t0 = time.time()

    # 1. Simulations dynamiques (4 scenarios + tournees fixes).
    jobs = [
        (name, seed, days, rate, None)
        for rate in cfg.FILL_RATES
        for name in STRATEGY_ORDER
        for seed in seeds
    ]
    # Question 2 : la meme semaine avec une panne.
    jobs += [
        (name, seed, days, cfg.DEFAULT_FILL_RATE, FAILURE)
        for name in ("nash", "cbba", "optimum")
        for seed in seeds
    ]
    with Pool(args.workers) as pool:
        results = pool.map(run_one, jobs)
    runs = [r for r, _ in results]
    poa_epochs = [x for _, e in results for x in e["poa"]]
    cbba_epochs = [x for _, e in results for x in e["cbba"]]
    for r in poa_epochs:
        r["poa"] = (
            r["opt"] / r["nash_worst"] if r["nash_worst"] > 1e-12 else 1.0
        )
    write_csv(os.path.join(out, "runs.csv"), runs)
    write_csv(os.path.join(out, "summary.csv"), summarize(
        runs, ["fill_rate", "failure", "strategy"], RUN_METRICS))
    write_csv(os.path.join(out, "poa_epochs.csv"), poa_epochs)
    write_csv(os.path.join(out, "cbba_epochs.csv"), cbba_epochs)
    print(f"Simulations : {len(runs)} executions ({time.time() - t0:.0f} s)")

    # 1b. Sensibilite au cout par km c (compromis debordements/km).
    c_values = [0.04, 0.08] if args.quick else C_SWEEP
    c_jobs = [
        (name, seed, days, rate, None, c)
        for rate in cfg.FILL_RATES
        for name in C_SWEEP_STRATEGIES
        for c in c_values
        for seed in seeds
    ]
    with Pool(args.workers) as pool:
        c_runs = [r for r, _ in pool.map(run_one, c_jobs)]
    write_csv(os.path.join(out, "c_sweep_runs.csv"), c_runs)
    write_csv(os.path.join(out, "c_sweep.csv"), summarize(
        c_runs, ["fill_rate", "strategy", "distance_cost"], RUN_METRICS))
    print(f"Sensibilite a c : {len(c_runs)} executions "
          f"({time.time() - t0:.0f} s)")

    # 1c. Collecte groupee : les memes semaines sans la regle des 60 %.
    off_jobs = [
        (name, seed, days, rate, None, None, None)
        for rate in cfg.FILL_RATES
        for name in GROUPING_STRATEGIES
        for seed in seeds
    ]
    with Pool(args.workers) as pool:
        off_runs = [r for r, _ in pool.map(run_one, off_jobs)]
    on_runs = [
        r for r in runs
        if r["strategy"] in GROUPING_STRATEGIES and not r["failure"]
    ]
    grouping_runs = off_runs + on_runs
    write_csv(os.path.join(out, "grouping_runs.csv"), grouping_runs)
    write_csv(os.path.join(out, "grouping.csv"), summarize(
        grouping_runs, ["fill_rate", "strategy", "grouped_threshold"],
        RUN_METRICS))
    print(f"Collecte groupee : {len(off_runs)} executions sans la regle "
          f"({time.time() - t0:.0f} s)")

    # 2. Instances figees : convergence/panne, PoA, coalitions.
    snap_jobs = [(s, n) for n in sizes for s in seeds]
    coal_jobs = [(s, n) for n in coalition_sizes for s in seeds]
    with Pool(args.workers) as pool:
        conv = pool.starmap(cbba_convergence_and_failure, snap_jobs)
        poa = pool.starmap(poa_snapshot, snap_jobs)
        coal = pool.starmap(coalition_snapshot, coal_jobs)
    write_csv(os.path.join(out, "convergence_failure.csv"), conv)
    write_csv(os.path.join(out, "poa_snapshots.csv"), poa)
    write_csv(os.path.join(out, "coalitions.csv"), coal)
    print(f"Instances figees : {len(conv)} + {len(coal)} "
          f"({time.time() - t0:.0f} s)")

    # 3. Figures.
    from experiments.plots import make_all_figures
    make_all_figures(out)
    print(f"Termine en {time.time() - t0:.0f} s. Resultats : {out}/")


if __name__ == "__main__":
    main()

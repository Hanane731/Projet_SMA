"""
Analyses sur des instances figees (snapshots) :
- question 2 : iterations de CBBA jusqu'a convergence, puis apres la
  panne d'un camion ; perte d'utilite ;
- question 1 : prix de l'anarchie (optimum / pire equilibre de Nash)
  et cout des agents egoistes sans coordination ;
- jeu cooperatif : v(S), valeur de Shapley, coeur, gain de la
  cooperation et transferts (partage des couts).
"""

import contextlib
import io
import itertools
import random

from game.coalition import make_characteristic_function, shapley_values
from game.metrics import jain_index
from game.nash import best_response, price_of_anarchy_instance
from game.subsets import build_table, optimal_allocation_dp
from game.utility import arrival_minutes, route_distance, route_utility

from experiments import config as cfg
from experiments.strategies import CBBAStrategy
from experiments.world import World

DAY_MIN = 24 * 60
SNAPSHOT_HOURS = [4, 6, 18, 21]


def make_snapshot(seed, n_bins, minute=None):
    """
    Instance figee : n_bins bacs tires au hasard, remplis entre 80 et
    100 %, a une minute de la semaine. Les 4 camions sont au depot.
    """
    rng = random.Random(seed * 1000 + n_bins)
    world = World(seed)
    if minute is None:
        # Un jour au hasard, a une heure ou l'un des horaires de
        # quartier est ouvert (04:00, 06:00, 18:00 ou 21:00).
        day = rng.randrange(7)
        minute = day * DAY_MIN + rng.choice(SNAPSHOT_HOURS) * 60
    chosen = rng.sample(sorted(world.bins), n_bins)
    for b in world.bins.values():
        b.fill = rng.uniform(80.0, 100.0) if b.bin_id in chosen else 20.0
    truck_ids = [c for c, _ in cfg.TRUCKS]
    return world, minute, sorted(chosen), truck_ids


def allocation_value(inst, routes):
    return sum(
        route_utility(inst, inst.trucks[c], r) for c, r in routes.items() if r
    )


# ------------------------------------------------------------------
# Question 2 : convergence et panne
# ------------------------------------------------------------------

def cbba_convergence_and_failure(seed, n_bins, minute=None):
    world, minute, task_ids, truck_ids = make_snapshot(seed, n_bins, minute)
    inst = world.instance(minute, task_ids, truck_ids)
    strat = CBBAStrategy()

    with contextlib.redirect_stdout(io.StringIO()):
        bin_agents, agents, observer, converged, rounds, msgs = (
            strat.run_consensus(world, minute, task_ids, truck_ids)
        )
        iterations = (
            observer.convergence_history[-1]
            if observer.convergence_history else 0
        )
        routes = {a.truck.truck_id: list(a.cbba_path) for a in agents}
        u_cbba = allocation_value(inst, routes)

        table = build_table(inst)
        opt = allocation_value(inst, optimal_allocation_dp(inst, table=table))

        # Panne du camion qui a le plus de bacs.
        failed = max(agents, key=lambda a: (len(a.cbba_path), a.truck.truck_id))
        failed_id = failed.truck.truck_id
        released = failed.fail()
        for a in agents:
            if a is not failed:
                a.remove_peer(failed_id)
        observer.record_failure(failed_id)
        rest = [a for a in agents if a is not failed]
        conv2, rounds2, msgs2 = strat.exchange(
            observer, rest, 3 * strat.max_iterations + 3
        )
        iterations2 = (
            observer.failure_events[-1]["iterations_to_reassign"] or 0
        )
        routes2 = {a.truck.truck_id: list(a.cbba_path) for a in rest}
        u_after = allocation_value(inst, routes2)
        rest_ids = sorted(routes2)
        opt_after = allocation_value(
            inst, optimal_allocation_dp(inst, rest_ids, table=table)
        )
        reassigned = sum(
            1 for b in released if any(b in r for r in routes2.values())
        )

    return {
        "seed": seed,
        "n_bins": n_bins,
        "minute": minute,
        "converged": converged,
        "iterations": iterations,
        "rounds": rounds,
        "messages": msgs,
        "utility_cbba": u_cbba,
        "utility_opt": opt,
        "ratio_cbba_opt": u_cbba / opt if opt > 1e-12 else 1.0,
        "failed_truck": failed_id,
        "released_bins": len(released),
        "reassigned_bins": reassigned,
        "converged_after_failure": conv2,
        "iterations_after_failure": iterations2,
        "messages_after_failure": msgs2,
        "utility_after_failure": u_after,
        "utility_opt_after_failure": opt_after,
        "utility_loss": u_cbba - u_after,
    }


# ------------------------------------------------------------------
# Question 1 : PoA et egoistes sans coordination
# ------------------------------------------------------------------

def selfish_realized_utility(inst):
    """
    Chaque camion prend sa meilleure tournee sur TOUS les bacs, sans
    coordination. Un bac rapporte seulement au premier camion arrive ;
    tous les camions paient leur distance.
    """
    table = build_table(inst)
    full = (1 << len(table.task_ids)) - 1
    routes = {}
    for c in sorted(inst.trucks):
        mask, _ = best_response(table, inst.trucks[c].capacity, full)
        routes[c] = table.route(mask) if mask else []
    first = {}
    for c, r in routes.items():
        for b, t in zip(r, arrival_minutes(inst, inst.trucks[c], r)):
            if b not in first or (t, c) < first[b]:
                first[b] = (t, c)
    total = 0.0
    for c, r in routes.items():
        for b in r:
            if first[b][1] == c:
                task = inst.tasks[b]
                total += task.weight * task.fill
        total -= inst.distance_cost * route_distance(inst, inst.trucks[c], r)
    return total


def poa_snapshot(seed, n_bins, minute=None, restarts=cfg.NASH_RESTARTS):
    world, minute, task_ids, truck_ids = make_snapshot(seed, n_bins, minute)
    inst = world.instance(minute, task_ids, truck_ids)
    res = price_of_anarchy_instance(inst, restarts=restarts, seed=seed)
    selfish = selfish_realized_utility(inst)
    return {
        "seed": seed,
        "n_bins": n_bins,
        "minute": minute,
        "opt": res["opt"],
        "nash_worst": res["nash_worst"],
        "nash_best": res["nash_best"],
        "poa": res["poa"],
        "br_rounds_max": res["rounds_max"],
        "selfish": selfish,
        # Efficacite = utilite obtenue / optimum (1 = optimal).
        "nash_efficiency": (
            res["nash_worst"] / res["opt"] if res["opt"] > 1e-12 else 1.0
        ),
        "selfish_efficiency": (
            selfish / res["opt"] if res["opt"] > 1e-12 else 1.0
        ),
    }


# ------------------------------------------------------------------
# Jeu cooperatif : coalitions et Shapley
# ------------------------------------------------------------------

def owned_tasks(world, task_ids):
    """Secteur de chaque camion : les bacs de son quartier
    (meme affectation que les tournees fixes)."""
    return {
        c: [t for t in task_ids if world.bins[t].district == d]
        for c, d in cfg.FIXED_ASSIGNMENT.items()
    }


def coalition_snapshot(seed, n_bins, minute=None):
    """
    Jeu de cooperation horizontale : chaque camion a son secteur (son
    quartier). Une coalition S met en commun les demandes de ses
    secteurs et ses camions : v(S) = meilleure utilite des camions de
    S sur les bacs des secteurs de S. On en deduit la valeur de
    Shapley (partage du gain) et on verifie le coeur.
    """
    world, minute, task_ids, truck_ids = make_snapshot(seed, n_bins, minute)
    inst = world.instance(minute, task_ids, truck_ids)
    owned = owned_tasks(world, task_ids)
    v = make_characteristic_function(inst, solver="dp", owned_tasks=owned)
    phi, v_n = shapley_values(inst, solver="dp", owned_tasks=owned)
    players = sorted(truck_ids)

    in_core = True
    superadditive = True
    for k in range(1, len(players)):
        for s in itertools.combinations(players, k):
            if sum(phi[p] for p in s) < v(set(s)) - 1e-9:
                in_core = False
            rest = [p for p in players if p not in s]
            if v(set(players)) < v(set(s)) + v(set(rest)) - 1e-9:
                superadditive = False

    singles = {p: v({p}) for p in players}
    plan = optimal_allocation_dp(inst, players)
    own = {
        p: route_utility(inst, inst.trucks[p], plan[p]) if plan[p] else 0.0
        for p in players
    }
    row = {
        "seed": seed,
        "n_bins": n_bins,
        "minute": minute,
        "v_grand": v_n,
        "sum_singletons": sum(singles.values()),
        "cooperation_gain": v_n - sum(singles.values()),
        "shapley_in_core": in_core,
        "superadditive": superadditive,
        "jain_shapley": jain_index([max(0.0, phi[p]) for p in players]),
        "jain_plan_utility": jain_index([max(0.0, own[p]) for p in players]),
    }
    for p in players:
        row[f"phi_{p}"] = phi[p]
        row[f"v_single_{p}"] = singles[p]
        row[f"plan_utility_{p}"] = own[p]
        # Transfert = part de Shapley - utilite de sa propre tournee :
        # c'est le partage des couts entre les membres de la coalition.
        row[f"transfer_{p}"] = phi[p] - own[p]
    return row

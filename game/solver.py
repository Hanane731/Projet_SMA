"""
Allocations centralisees des bacs aux camions.

- greedy_allocation : heuristique d'insertion (rapide, toute taille).
- exact_allocation  : optimum exact par enumeration (petites instances),
  sert de reference pour valider l'heuristique et calculer le PoA.
"""

import itertools

from game.utility import best_insertion, best_route, route_utility

EXACT_MAX_COMBINATIONS = 300_000


def allocation_utility(inst, allocation):
    return sum(
        route_utility(inst, inst.trucks[c], route)
        for c, route in allocation.items()
    )


def greedy_allocation(inst, truck_ids=None, task_ids=None):
    """A chaque tour, on affecte le couple (camion, bac, position) de
    plus grand gain marginal strictement positif. Les bacs sont
    disjoints par construction. Retourne {truck_id: route}."""
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    remaining = set(inst.tasks if task_ids is None else task_ids)
    allocation = {c: [] for c in truck_ids}

    while remaining:
        best = None   # (gain, truck_id, task_id, position)
        for c in truck_ids:
            truck = inst.trucks[c]
            for t in sorted(remaining):
                ins = best_insertion(inst, truck, allocation[c], t)
                if ins is None:
                    continue
                pos, gain = ins
                key = (gain, c, t, pos)
                if gain > 1e-12 and (
                    best is None
                    or gain > best[0] + 1e-12
                    or (abs(gain - best[0]) <= 1e-12 and (c, t) < (best[1], best[2]))
                ):
                    best = key
        if best is None:
            break
        _, c, t, pos = best
        allocation[c].insert(pos, t)
        remaining.discard(t)
    return allocation


def exact_allocation(inst, truck_ids=None, task_ids=None):
    """Optimum exact : chaque bac va a un camion ou reste non collecte."""
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    task_ids = sorted(inst.tasks if task_ids is None else task_ids)
    n_choices = len(truck_ids) + 1
    if n_choices ** len(task_ids) > EXACT_MAX_COMBINATIONS:
        raise ValueError("Instance trop grande pour l'optimum exact.")

    cache = {}

    def value(c, subset):
        key = (c, subset)
        if key not in cache:
            res = best_route(inst, inst.trucks[c], list(subset))
            cache[key] = res
        return cache[key]

    best_total, best_alloc = 0.0, {c: [] for c in truck_ids}
    for assign in itertools.product(range(n_choices), repeat=len(task_ids)):
        groups = {c: [] for c in truck_ids}
        for t, a in zip(task_ids, assign):
            if a > 0:
                groups[truck_ids[a - 1]].append(t)
        total, alloc, ok = 0.0, {}, True
        for c in truck_ids:
            res = value(c, tuple(groups[c]))
            if res is None:
                ok = False
                break
            alloc[c], u = res
            total += u
        if ok and total > best_total + 1e-12:
            best_total, best_alloc = total, alloc
    return best_alloc

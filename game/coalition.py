"""
Jeu cooperatif entre camions.

Joueurs        : les camions.
v(S)           : meilleure utilite totale que la coalition S de camions
                 peut obtenir seule sur les bacs en attente (v(vide)=0).
Valeur Shapley : contribution marginale moyenne d'un camion sur tous
                 les ordres d'arrivee ; la somme vaut v(N) (efficacite).
"""

import itertools
from math import factorial

from game.solver import allocation_utility, exact_allocation, greedy_allocation
from game.subsets import build_table, optimal_allocation_dp


def make_characteristic_function(inst, solver="greedy", owned_tasks=None):
    """Retourne v(S) memorisee. solver : 'greedy', 'exact' ou 'dp'
    (optimum exact par programmation dynamique, game/subsets.py ;
    les camions doivent partir du meme point).

    owned_tasks : {truck_id: bacs de son secteur}. Si donne, la
    coalition S ne sert que les bacs des secteurs de ses membres
    (cooperation horizontale : les camions mettent leurs demandes en
    commun). Sinon, S peut servir tous les bacs."""
    cache = {}
    if solver == "dp":
        table = build_table(inst)

        def solve(inst, truck_ids, task_ids=None):
            return optimal_allocation_dp(
                inst, truck_ids, task_ids=task_ids, table=table
            )
    elif solver == "greedy":
        solve = greedy_allocation
    else:
        solve = exact_allocation

    def v(coalition):
        key = frozenset(coalition)
        if not key:
            return 0.0
        if key not in cache:
            task_ids = None
            if owned_tasks is not None:
                task_ids = sorted(
                    t for c in key for t in owned_tasks.get(c, ())
                    if t in inst.tasks
                )
            alloc = solve(inst, truck_ids=sorted(key), task_ids=task_ids)
            cache[key] = allocation_utility(inst, alloc)
        return cache[key]

    return v


def shapley_values(inst, solver="greedy", owned_tasks=None):
    """Valeur de Shapley exacte (2^n coalitions). Retourne
    (phi: {truck_id: float}, v_grand_coalition)."""
    players = inst.truck_ids()
    n = len(players)
    v = make_characteristic_function(inst, solver, owned_tasks)

    phi = {p: 0.0 for p in players}
    for p in players:
        others = [q for q in players if q != p]
        for k in range(n):
            weight = factorial(k) * factorial(n - k - 1) / factorial(n)
            for subset in itertools.combinations(others, k):
                phi[p] += weight * (v(set(subset) | {p}) - v(subset))
    return phi, v(set(players))


def failure_loss(inst, failed_truck, solver="greedy"):
    """Perte d'utilite totale si un camion tombe en panne :
    v(N) - v(N sans ce camion). Sert a la question 2."""
    v = make_characteristic_function(inst, solver)
    everyone = set(inst.trucks)
    return v(everyone) - v(everyone - {failed_truck})

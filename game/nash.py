"""
Equilibre de Nash du jeu de collecte (question 1).

Joueurs     : les camions.
Strategie   : une tournee faisable B_c (capacite, T_max, horaires).
Gain        : U_c(B_c) = sum_{b in B_c} w_b f_b - c * delta(B_c).
Contrainte couplante : B_c et B_c' disjoints. Un camion ne peut
choisir que des bacs que les autres n'ont pas pris.

U_c ne depend que de B_c : quand un camion change de tournee (en
respectant la contrainte), la somme Phi = sum_c U_c change exactement
de la variation de son propre gain. Phi est donc un potentiel exact
(Monderer et Shapley, 1996). Chaque meilleure reponse qui ameliore
strictement un gain augmente Phi, qui ne prend qu'un nombre fini de
valeurs : la dynamique de meilleure reponse s'arrete toujours, sur un
equilibre de Nash (pur).

Le prix de l'anarchie compare l'optimum social au PIRE equilibre.
On le cherche en relancant la dynamique depuis plusieurs ordres de
jeu et allocations de depart aleatoires (pire equilibre trouve).
"""

import random

from game.subsets import build_table, optimal_allocation_dp


def best_response(table, capacity, available_mask):
    """Meilleure tournee d'un camion parmi les bacs disponibles.
    Retourne (masque, utilite) ; (0, 0.0) = rester au depot."""
    best_mask, best_u = 0, 0.0
    for mask in table.candidates(capacity, allowed_mask=available_mask):
        u = table.utility(mask)
        if u > best_u + 1e-12 or (
            abs(u - best_u) <= 1e-12 and best_mask and mask < best_mask
        ):
            best_mask, best_u = mask, u
    return best_mask, best_u


def best_response_dynamics(inst, table, truck_ids, order=None,
                           start=None, max_rounds=100):
    """
    Dynamique de meilleure reponse sequentielle.
    start : {truck_id: masque} de depart (defaut : tout vide).
    Retourne (choix {truck_id: masque}, nombre de tours, nombre de
    changements de strategie).
    """
    order = list(order or truck_ids)
    choice = {c: 0 for c in truck_ids}
    if start:
        choice.update(start)
    full = (1 << len(table.task_ids)) - 1
    changes = 0
    for rounds in range(1, max_rounds + 1):
        improved = False
        for c in order:
            others = 0
            for d in truck_ids:
                if d != c:
                    others |= choice[d]
            current = table.utility(choice[c]) if choice[c] else 0.0
            mask, u = best_response(
                table, inst.trucks[c].capacity, full & ~others
            )
            if u > current + 1e-9:
                choice[c] = mask
                improved = True
                changes += 1
        if not improved:
            return choice, rounds, changes
    return choice, max_rounds, changes


def _random_start(table, inst, truck_ids, rng):
    """Allocation de depart aleatoire et faisable."""
    used = 0
    start = {}
    for c in rng.sample(list(truck_ids), len(truck_ids)):
        cands = [
            m for m in table.candidates(
                inst.trucks[c].capacity, positive=False
            )
            if not m & used
        ]
        cands.append(0)
        m = rng.choice(cands)
        start[c] = m
        used |= m
    return start


def social_utility(table, choice):
    return sum(table.utility(m) for m in choice.values() if m)


def nash_equilibria(inst, truck_ids=None, task_ids=None, restarts=10,
                    seed=0, table=None):
    """
    Plusieurs equilibres par la dynamique de meilleure reponse.
    Le premier part de l'allocation vide dans l'ordre des
    identifiants ; les suivants partent d'ordres et d'allocations
    aleatoires. Retourne une liste de dicts
    {choice, utility, rounds, changes}.
    """
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    if table is None:
        table = build_table(inst, truck_ids, task_ids)
    rng = random.Random(seed)
    out = []
    for r in range(restarts):
        if r == 0:
            order, start = truck_ids, None
        else:
            order = rng.sample(truck_ids, len(truck_ids))
            start = _random_start(table, inst, truck_ids, rng)
        choice, rounds, changes = best_response_dynamics(
            inst, table, truck_ids, order=order, start=start
        )
        out.append({
            "choice": choice,
            "utility": social_utility(table, choice),
            "rounds": rounds,
            "changes": changes,
        })
    return out


def is_nash_equilibrium(inst, table, choice, truck_ids=None):
    """Aucun camion ne gagne a changer seul de tournee."""
    truck_ids = sorted(choice if truck_ids is None else truck_ids)
    full = (1 << len(table.task_ids)) - 1
    for c in truck_ids:
        others = 0
        for d in truck_ids:
            if d != c:
                others |= choice[d]
        current = table.utility(choice[c]) if choice[c] else 0.0
        _, u = best_response(table, inst.trucks[c].capacity, full & ~others)
        if u > current + 1e-9:
            return False
    return True


def price_of_anarchy_instance(inst, truck_ids=None, task_ids=None,
                              restarts=10, seed=0):
    """
    PoA empirique d'une instance : optimum / pire equilibre trouve.
    Retourne dict(opt, nash_worst, nash_best, poa, rounds_max).
    """
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    table = build_table(inst, truck_ids, task_ids)
    opt_alloc = optimal_allocation_dp(inst, truck_ids, table=table)
    opt = sum(
        table.utility(table.mask_of(route))
        for route in opt_alloc.values() if route
    )
    eqs = nash_equilibria(inst, truck_ids, restarts=restarts, seed=seed,
                          table=table)
    worst = min(e["utility"] for e in eqs)
    best = max(e["utility"] for e in eqs)
    poa = opt / worst if worst > 1e-12 else (1.0 if opt <= 1e-12 else float("inf"))
    return {
        "opt": opt,
        "nash_worst": worst,
        "nash_best": best,
        "poa": poa,
        "rounds_max": max(e["rounds"] for e in eqs),
    }

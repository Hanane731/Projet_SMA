"""
Utilite d'un camion, faisabilite d'une tournee et meilleure tournee.

    U_c(B_c) = sum_{b in B_c} w_b f_b - c * delta(B_c)

delta(B_c) est la distance de la tournee complete :
position de depart -> bacs -> depot.
"""

import itertools
import math
from functools import lru_cache

EXACT_ROUTE_LIMIT = 7   # au-dela : insertion au plus proche


@lru_cache(maxsize=None)
def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _points(inst, truck, route):
    pts = [(truck.lat, truck.lon)]
    pts += [(inst.tasks[t].lat, inst.tasks[t].lon) for t in route]
    pts.append(inst.depot)
    return pts


def route_distance(inst, truck, route):
    """Distance de la tournee (depart -> bacs -> depot), en km.
    Une tournee vide ne bouge pas : distance 0."""
    if not route:
        return 0.0
    pts = _points(inst, truck, route)
    return sum(haversine_km(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1))


def route_duration_min(inst, truck, route):
    if not route:
        return 0.0
    travel = route_distance(inst, truck, route) / inst.speed_kmh * 60.0
    return travel + inst.service_min * len(route)


def route_volume(inst, route):
    return sum(inst.tasks[t].volume for t in route)


def time_allowed(inst, task, minute):
    """Collecte permise a cette heure ? (urgence ou horaire du quartier)"""
    if task.fill >= inst.emergency_fill:
        return True
    window = inst.schedules.get(task.district)
    if window is None:
        return True
    start, end = window
    m = minute % (24 * 60)
    if start <= end:
        return start <= m <= end
    return m >= start or m <= end      # horaire passant minuit


def arrival_minutes(inst, truck, route):
    """Heure d'arrivee (minutes depuis minuit) a chaque bac."""
    pts = _points(inst, truck, route)
    now = inst.start_minute
    out = []
    for i, t in enumerate(route):
        now += haversine_km(*pts[i], *pts[i + 1]) / inst.speed_kmh * 60.0
        out.append(now)
        now += inst.service_min
    return out


def is_feasible(inst, truck, route):
    """Retourne (ok, raison). Verifie capacite, T_max et horaires."""
    if len(set(route)) != len(route):
        return False, "bac en double"
    if route_volume(inst, route) > truck.capacity + 1e-9:
        return False, "capacite depassee"
    if route_duration_min(inst, truck, route) > inst.tmax_min + 1e-9:
        return False, "T_max depasse"
    for t, minute in zip(route, arrival_minutes(inst, truck, route)):
        if not time_allowed(inst, inst.tasks[t], minute):
            return False, f"horaire non autorise pour {t}"
    return True, "ok"


def reward(inst, route):
    return sum(inst.tasks[t].weight * inst.tasks[t].fill for t in route)


def route_utility(inst, truck, route):
    return reward(inst, route) - inst.distance_cost * route_distance(inst, truck, route)


def best_insertion(inst, truck, route, task_id):
    """Meilleure position d'insertion faisable de task_id dans route.
    Retourne (position, gain_marginal) ou None."""
    base = route_utility(inst, truck, route)
    best = None
    for pos in range(len(route) + 1):
        cand = route[:pos] + [task_id] + route[pos:]
        ok, _ = is_feasible(inst, truck, cand)
        if not ok:
            continue
        gain = route_utility(inst, truck, cand) - base
        if best is None or gain > best[1] + 1e-12:
            best = (pos, gain)
    return best


def best_route(inst, truck, task_ids):
    """Meilleure tournee faisable couvrant TOUS les bacs donnes.
    Retourne (route, utilite) ou None si aucune tournee faisable."""
    ids = list(task_ids)
    if not ids:
        return [], 0.0
    if len(ids) <= EXACT_ROUTE_LIMIT:
        best = None
        for perm in itertools.permutations(ids):
            route = list(perm)
            ok, _ = is_feasible(inst, truck, route)
            if not ok:
                continue
            u = route_utility(inst, truck, route)
            if best is None or u > best[1] + 1e-12:
                best = (route, u)
        return best
    route = []
    for t in sorted(ids):
        ins = best_insertion(inst, truck, route, t)
        if ins is None:
            return None
        route.insert(ins[0], t)
    return route, route_utility(inst, truck, route)


def urgency_order(inst, truck, route, limit=6):
    """
    Departage de l'ordre de visite par l'urgence : parmi les ordres
    faisables de MEME distance que route (par exemple la tournee
    inverse), garde celui qui visite d'abord les bacs les plus pleins.
    L'utilite ne change pas. Meme regle que TruckAgent (etape 5).
    """
    route = list(route)
    if len(route) < 2:
        return route

    def key(r):
        return (sum(k * inst.tasks[t].fill for k, t in enumerate(r)), tuple(r))

    reference = route_distance(inst, truck, route)
    orders = (
        itertools.permutations(route) if len(route) <= limit
        else [tuple(route), tuple(reversed(route))]
    )
    best, best_key = route, key(route)
    for order in orders:
        cand = list(order)
        k = key(cand)
        if k >= best_key:
            continue
        if not math.isclose(route_distance(inst, truck, cand), reference,
                            rel_tol=1e-9, abs_tol=1e-9):
            continue
        if not is_feasible(inst, truck, cand)[0]:
            continue
        best, best_key = cand, k
    return best

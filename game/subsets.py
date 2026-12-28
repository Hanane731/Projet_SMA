"""
Table des meilleures tournees par sous-ensemble de bacs.

Pour chaque sous-ensemble S de bacs (taille limitee par la capacite),
on calcule la meilleure tournee faisable couvrant exactement S, et son
utilite  U(S) = sum_{b in S} w_b f_b - c * delta(S).

Calcul : programmation dynamique de Held-Karp sur (S, dernier bac).
Pour un ensemble S fixe, la recompense est fixe : la meilleure tournee
est la plus courte qui respecte T_max et les horaires. La duree d'un
chemin partiel croit avec sa distance, donc garder le chemin le plus
court pour chaque (S, dernier) est exact, SAUF si un horaire de
quartier OUVRE pendant la tournee possible (arriver trop tot serait
interdit, et un detour pourrait aider). Dans ce cas, on enumere
toutes les sequences (methode exhaustive, exacte aussi).

Tous les camions partent du meme point (le depot) : la table ne
depend du camion que par sa capacite, verifiee a la lecture.

Cette table sert a :
- l'optimum centralise exact (partition des bacs entre camions) ;
- la meilleure reponse d'un camion (equilibre de Nash) ;
- la fonction caracteristique v(S) des coalitions (Shapley).
"""

from game.utility import haversine_km, time_allowed

DAY_MIN = 24 * 60


def _window_opens_during(inst, task_ids):
    """Vrai si un horaire de quartier ouvre pendant [depart, depart+T_max]."""
    start = inst.start_minute
    for t in task_ids:
        task = inst.tasks[t]
        if task.fill >= inst.emergency_fill:
            continue
        window = inst.schedules.get(task.district)
        if window is None:
            continue
        opening = window[0]
        delta = (opening - start) % DAY_MIN
        if 0 < delta <= inst.tmax_min:
            return True
    return False


class SubsetTable:
    """
    best[mask] = (utilite, route) de la meilleure tournee faisable
    couvrant exactement les bacs de mask. volume[mask] = volume total.
    Les masques sont des entiers (bit i = task_ids[i]).
    """

    def __init__(self, inst, start, task_ids, max_volume, max_size=None):
        self.inst = inst
        self.start = start
        self.task_ids = list(task_ids)
        self.index = {t: i for i, t in enumerate(self.task_ids)}
        self.max_volume = max_volume
        self.max_size = max_size
        self.exhaustive = _window_opens_during(inst, self.task_ids)
        self.best = {}
        self.volume = {}
        self._build()

    # ------------------------------------------------------------
    def _build(self):
        inst = self.inst
        ids = self.task_ids
        n = len(ids)
        tasks = [inst.tasks[t] for t in ids]
        pts = [(t.lat, t.lon) for t in tasks]
        self._d0 = [haversine_km(*self.start, *p) for p in pts]
        self._dd = [haversine_km(*p, *inst.depot) for p in pts]
        self._d = [[haversine_km(*a, *b) for b in pts] for a in pts]
        self._rew = [t.weight * t.fill for t in tasks]
        self._vol = [t.volume for t in tasks]
        self._tasks = tasks
        if self.exhaustive:
            self._build_exhaustive(n)
        else:
            self._build_held_karp(n)

    def _minutes(self, dist_km):
        return dist_km / self.inst.speed_kmh * 60.0

    def _finish(self, mask, last, dist, k, route):
        inst = self.inst
        total = dist + self._dd[last]
        if self._minutes(total) + inst.service_min * k > inst.tmax_min + 1e-9:
            return
        reward = sum(self._rew[i] for i in range(len(self.task_ids)) if mask >> i & 1)
        u = reward - inst.distance_cost * total
        old = self.best.get(mask)
        if old is None or u > old[0] + 1e-12:
            self.best[mask] = (u, route)

    def _build_held_karp(self, n):
        inst = self.inst
        start_min = inst.start_minute
        service = inst.service_min
        # labels[mask] = {last: (dist, route_tuple)}
        frontier = {}
        for i in range(n):
            if self._vol[i] > self.max_volume + 1e-9:
                continue
            arr = start_min + self._minutes(self._d0[i])
            if not time_allowed(inst, self._tasks[i], arr):
                continue
            mask = 1 << i
            self.volume[mask] = self._vol[i]
            frontier.setdefault(mask, {})[i] = (self._d0[i], (i,))
        size = 1
        while frontier:
            for mask, by_last in frontier.items():
                for last, (dist, route) in by_last.items():
                    self._finish(mask, last, dist, size, route)
            if self.max_size is not None and size >= self.max_size:
                break
            nxt = {}
            for mask, by_last in frontier.items():
                vol = self.volume[mask]
                for last, (dist, route) in by_last.items():
                    for j in range(n):
                        if mask >> j & 1:
                            continue
                        if vol + self._vol[j] > self.max_volume + 1e-9:
                            continue
                        nd = dist + self._d[last][j]
                        # Duree minimale restante : retour au depot.
                        if (
                            self._minutes(nd + self._dd[j])
                            + service * (size + 1)
                            > inst.tmax_min + 1e-9
                        ):
                            continue
                        arr = start_min + self._minutes(nd) + service * size
                        if not time_allowed(inst, self._tasks[j], arr):
                            continue
                        nmask = mask | (1 << j)
                        slot = nxt.setdefault(nmask, {})
                        old = slot.get(j)
                        if old is None or nd < old[0] - 1e-12:
                            slot[j] = (nd, route + (j,))
                        self.volume[nmask] = vol + self._vol[j]
            frontier = nxt
            size += 1

    def _build_exhaustive(self, n):
        inst = self.inst
        start_min = inst.start_minute
        service = inst.service_min

        def extend(mask, last, dist, k, vol, route):
            for j in range(n):
                if mask >> j & 1:
                    continue
                if vol + self._vol[j] > self.max_volume + 1e-9:
                    continue
                nd = (self._d0[j] if last is None else dist + self._d[last][j])
                if (
                    self._minutes(nd + self._dd[j]) + service * (k + 1)
                    > inst.tmax_min + 1e-9
                ):
                    continue
                arr = start_min + self._minutes(nd) + service * k
                if not time_allowed(inst, self._tasks[j], arr):
                    continue
                nmask = mask | (1 << j)
                self.volume[nmask] = vol + self._vol[j]
                nroute = route + (j,)
                self._finish(nmask, j, nd, k + 1, nroute)
                if self.max_size is None or k + 1 < self.max_size:
                    extend(nmask, j, nd, k + 1, vol + self._vol[j], nroute)

        extend(0, None, 0.0, 0, 0.0, ())

    # ------------------------------------------------------------
    def route(self, mask):
        return [self.task_ids[i] for i in self.best[mask][1]]

    def utility(self, mask):
        return self.best[mask][0]

    def mask_of(self, task_ids):
        m = 0
        for t in task_ids:
            m |= 1 << self.index[t]
        return m

    def candidates(self, capacity, allowed_mask=None, positive=True):
        """Sous-ensembles faisables pour cette capacite (et inclus
        dans allowed_mask), d'utilite > 0 si positive."""
        out = []
        for mask, (u, _) in self.best.items():
            if positive and u <= 1e-12:
                continue
            if self.volume[mask] > capacity + 1e-9:
                continue
            if allowed_mask is not None and mask & ~allowed_mask:
                continue
            out.append(mask)
        return out


def build_table(inst, truck_ids=None, task_ids=None):
    """Table commune a des camions qui partent du meme point."""
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    task_ids = sorted(inst.tasks if task_ids is None else task_ids)
    starts = {(inst.trucks[c].lat, inst.trucks[c].lon) for c in truck_ids}
    if len(starts) != 1:
        raise ValueError("Les camions doivent partir du meme point.")
    max_volume = max(inst.trucks[c].capacity for c in truck_ids)
    return SubsetTable(inst, starts.pop(), task_ids, max_volume)


def optimal_allocation_dp(inst, truck_ids=None, task_ids=None, table=None):
    """
    Optimum social exact : partition des bacs entre les camions
    (un bac peut rester non collecte) qui maximise sum_c U_c(B_c).
    Programmation dynamique camion par camion sur les masques deja
    utilises. Retourne {truck_id: route}.
    task_ids : bacs autorises (defaut : tous ceux de la table).
    """
    truck_ids = sorted(inst.trucks if truck_ids is None else truck_ids)
    if table is None:
        table = build_table(inst, truck_ids, task_ids)
    allowed = None
    if task_ids is not None:
        allowed = table.mask_of([t for t in task_ids if t in table.index])

    # Pour chaque capacite, ses sous-ensembles candidats.
    cand = {
        c: table.candidates(inst.trucks[c].capacity, allowed_mask=allowed)
        for c in truck_ids
    }
    # states[used] = (valeur, choix par camion)
    states = {0: (0.0, ())}
    for c in truck_ids:
        new = dict(states)
        for used, (val, choice) in states.items():
            for mask in cand[c]:
                if mask & used:
                    continue
                key = used | mask
                nv = val + table.utility(mask)
                old = new.get(key)
                if old is None or nv > old[0] + 1e-12:
                    new[key] = (nv, choice + ((c, mask),))
        # Pour une meme valeur des masques, seuls les meilleurs etats
        # comptent ; on garde tout (les masques sont petits).
        states = new
    best_val, best_choice = 0.0, ()
    for val, choice in states.values():
        if val > best_val + 1e-12:
            best_val, best_choice = val, choice
    alloc = {c: [] for c in truck_ids}
    for c, mask in best_choice:
        alloc[c] = table.route(mask)
    return alloc

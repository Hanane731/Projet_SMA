# -*- coding: utf-8 -*-
"""
Moteur de l'application visuelle.

On ne refait pas la simulation : `LiveSimulation` herite du simulateur
des experiences (`experiments/simulator.py`) et des vraies strategies
(`experiments/strategies.py`). La seule difference avec `Simulator.run`
est qu'on avance pas a pas (10 min de simulation par pas), pour que
l'interface puisse afficher l'etat entre deux pas :

- la position de chaque camion, minute par minute (pour l'animation) ;
- les evenements (collecte, debordement, visite inutile, tournee
  decidee, panne, reparation) ;
- pour chaque epoque de decision : iterations CBBA, utilite du plan et
  utilite de l'optimum sur la meme instance (indicateur du prix de
  l'anarchie, PoA = U_opt / U_plan).

Avec les memes parametres, les chiffres sont exactement ceux de
`Simulator.run` (voir test_app_visuelle.py).
"""

import contextlib
import io
import math
import time

from game.metrics import jain_index
from game.subsets import optimal_allocation_dp
from game.utility import arrival_minutes, haversine_km, route_distance

from experiments import config as cfg
from experiments.run_all import FAILURE, LABELS, STRATEGY_ORDER, make_strategy
from experiments.simulator import DEPOT, Simulator

DAY_MIN = 24 * 60
JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi",
         "Dimanche"]

SCENARIOS = [
    {"id": name, "label": LABELS[name]} for name in STRATEGY_ORDER
]


def realized_utility(inst, routes):
    """
    Utilite totale reellement obtenue par un plan : un bac ne rapporte
    qu'au premier camion arrive (cas des egoistes, qui peuvent viser
    le meme bac), mais chaque camion paie toute sa distance.
    Sans doublon, c'est la somme des U_c(B_c).
    """
    first = {}
    for c, r in routes.items():
        if not r:
            continue
        for b, t in zip(r, arrival_minutes(inst, inst.trucks[c], r)):
            if b not in first or (t, c) < first[b]:
                first[b] = (t, c)
    total = 0.0
    for c, r in routes.items():
        if not r:
            continue
        for b in r:
            if first[b][1] == c:
                task = inst.tasks[b]
                total += task.weight * task.fill
        total -= inst.distance_cost * route_distance(inst, inst.trucks[c], r)
    return total


class LiveSimulation(Simulator):
    """Simulateur des experiences, avance pas a pas pour l'affichage."""

    def __init__(self, scenario="cbba", seed=1, fill_rate="mqtt",
                 grouped=True, n_days=7):
        strategy = make_strategy(scenario, seed)
        super().__init__(
            strategy, seed, n_days=n_days, fill_rate=fill_rate,
            grouped_threshold="config" if grouped else None,
        )
        self.scenario = scenario
        self.minute = 0
        self.events = []
        self.epoch_log = []
        self._event_id = 0
        self._wrap_strategy()
        self._snapshot_counters()

    # ------------------------------------------------------------
    # Mesure des epoques (sans changer la decision)
    # ------------------------------------------------------------
    def _wrap_strategy(self):
        strategy = self.strategy
        if strategy.fixed_schedule:
            return
        inner = strategy.plan

        def measured_plan(world, minute, task_ids, truck_ids):
            t0 = time.perf_counter()
            plan = inner(world, minute, task_ids, truck_ids)
            decision_ms = (time.perf_counter() - t0) * 1000.0
            # world.instance ne tire aucun nombre au hasard : la mesure
            # ne change pas la suite de la simulation.
            inst = world.instance(minute, task_ids, truck_ids)
            with contextlib.redirect_stdout(io.StringIO()):
                opt_routes = optimal_allocation_dp(inst, sorted(truck_ids))
            u_opt = realized_utility(inst, opt_routes)
            u_plan = realized_utility(inst, plan.routes)
            record = {
                "minute": minute,
                "n_bins": len(task_ids),
                "n_trucks": len(truck_ids),
                "iterations": plan.iterations,
                "converged": plan.converged,
                "u_plan": u_plan,
                "u_opt": u_opt,
                "routes": {c: list(r) for c, r in plan.routes.items() if r},
                "decision_ms": decision_ms,
                # Messages echanges (CBBA seulement, echange en memoire).
                "messages": (
                    strategy.records[-1]["messages"]
                    if getattr(strategy, "records", None) else None
                ),
            }
            self.epoch_log.append(record)
            self._on_epoch(record)
            return plan

        strategy.plan = measured_plan

    def _on_epoch(self, rec):
        if not rec["routes"]:
            return
        parts = [f"{c} -> {', '.join(r)}" for c, r in sorted(rec["routes"].items())]
        it = rec["iterations"]
        extra = ""
        if self.scenario == "cbba":
            extra = f" ({it} itération{'s' if it and it > 1 else ''} CBBA"
            extra += ")" if rec["converged"] else ", non convergé)"
        elif self.scenario == "nash" and it is not None:
            extra = f" ({it} tours de meilleure réponse)"
        self._event("plan", f"Décision{extra} : " + " ; ".join(parts),
                    rec["minute"])

    # ------------------------------------------------------------
    # Evenements par difference d'etat
    # ------------------------------------------------------------
    def _snapshot_counters(self):
        self._overflow_seen = {
            b.bin_id: b.overflow_count for b in self.world.bins.values()
        }
        self._collected_seen = {
            b.bin_id: len(b.collected_levels) for b in self.world.bins.values()
        }
        self._wasted_seen = {
            c: t.wasted_visits for c, t in self.trucks.items()
        }
        self._tours_seen = {c: t.tours for c, t in self.trucks.items()}

    def _event(self, kind, text, minute=None):
        self._event_id += 1
        self.events.append({
            "id": self._event_id,
            "minute": self.minute if minute is None else minute,
            "kind": kind,
            "text": text,
        })
        if len(self.events) > 400:
            self.events = self.events[-300:]

    def _diff_events(self, minute, truck_id=None):
        trucks = [truck_id] if truck_id else list(self.trucks)
        for c in trucks:
            t = self.trucks[c]
            if t.wasted_visits > self._wasted_seen[c]:
                self._event(
                    "wasted",
                    f"{c} arrive à un bac déjà vidé par un autre camion "
                    f"(trajet inutile)", minute)
                self._wasted_seen[c] = t.wasted_visits
        for b in self.world.bins.values():
            n = len(b.collected_levels)
            if n > self._collected_seen[b.bin_id]:
                level = b.collected_levels[-1]
                who = truck_id or "?"
                self._event("collect",
                            f"{who} vide {b.bin_id} ({b.district}) à {level:.0f} %",
                            minute)
                self._collected_seen[b.bin_id] = n

    def _overflow_events(self):
        for b in self.world.bins.values():
            if b.overflow_count > self._overflow_seen[b.bin_id]:
                self._event("overflow",
                            f"Débordement de {b.bin_id} ({b.district})")
                self._overflow_seen[b.bin_id] = b.overflow_count

    # ------------------------------------------------------------
    # Position d'un camion a une minute donnee
    # ------------------------------------------------------------
    def truck_position(self, truck, minute):
        if truck.t_next is None or not truck.stops:
            return truck.pos
        dest = self._point(truck.stops[0])
        travel = truck._leg_km / cfg.SPEED_KMH * 60.0
        depart = truck.t_next - travel
        if minute <= depart or travel <= 0:
            return truck.pos
        a = min(1.0, (minute - depart) / travel)
        return (truck.pos[0] + a * (dest[0] - truck.pos[0]),
                truck.pos[1] + a * (dest[1] - truck.pos[1]))

    # ------------------------------------------------------------
    # Un pas de simulation (meme ordre que Simulator.run)
    # ------------------------------------------------------------
    @property
    def finished(self):
        return self.minute >= self.n_days * DAY_MIN

    def step(self):
        """Avance de STEP_MIN minutes. Retourne la trajectoire des
        camions minute par minute : {truck_id: [(minute, lat, lon)]}."""
        if self.finished:
            return {}
        step = cfg.STEP_MIN
        start = self.minute
        self.world.fill_step(start, step)
        self._overflow_events()
        track = {c: [] for c in self.trucks}
        # Meme ordre que Simulator.run : chaque camion avance jusqu'a la
        # fin du pas, l'un apres l'autre. On le fait minute par minute
        # (_advance_truck traite toutes les arrivees <= now, donc le
        # resultat est identique) pour noter la trajectoire.
        for c, t in self.trucks.items():
            for sub in range(1, step + 1):
                now = start + sub
                if not t.failed:
                    self._advance_truck(t, now)
                    self._diff_events(now, c)
                track[c].append((now,) + tuple(self.truck_position(t, now)))
        self.minute = start + step
        self._decide(self.minute)
        return track

    # ------------------------------------------------------------
    # Panne et reparation (boutons de l'interface)
    # ------------------------------------------------------------
    def fail_truck(self, truck_id):
        t = self.trucks[truck_id]
        if t.failed:
            return
        here = self.truck_position(t, self.minute)
        # Le camion s'arrete ou il est (distance deja faite comptee).
        t.km += haversine_km(*t.pos, *here) if t.t_next is not None else 0.0
        released = [b for b in t.stops if b != DEPOT]
        t.pos = here
        self._fail_truck(truck_id)
        msg = f"PANNE de {truck_id}"
        if released:
            msg += " : bacs libérés " + ", ".join(released)
            msg += " (repris à la prochaine époque par les autres camions)"
        self._event("failure", msg)

    def repair_truck(self, truck_id):
        t = self.trucks[truck_id]
        if not t.failed:
            return
        t.failed = False
        t.stops = [DEPOT]
        d = haversine_km(*t.pos, *self.world.depot)
        t._leg_km = d
        t.t_next = self.minute + d / cfg.SPEED_KMH * 60.0
        self._event("repair", f"{truck_id} réparé : retour au dépôt")

    # ------------------------------------------------------------
    # Etat pour l'interface
    # ------------------------------------------------------------
    def _km_xy(self, lat, lon):
        d_lat, d_lon = self.world.depot
        y = (lat - d_lat) * 111.32
        x = (lon - d_lon) * 111.32 * math.cos(math.radians(d_lat))
        return round(x, 4), round(y, 4)

    def _bin_static(self):
        """Informations fixes des bacs, lues dans l'ontologie OWL."""
        kb = self.world.kb
        out = {}
        for b in self.world.bins.values():
            info = kb.get_bin_info(b.bin_id)
            out[b.bin_id] = {
                "district": b.district,
                "waste_type": (info.get("waste_type") or "General").lower(),
                "sensitive": bool(kb.is_in_sensitive_zone(b.bin_id)),
                "capacity": b.capacity,
            }
        return out

    def static_info(self):
        districts = []
        from experiments.world import offset_position
        for d, (dist_km, bearing) in cfg.DISTRICT_LAYOUT.items():
            lat, lon = offset_position(dist_km, bearing)
            open_, close = self.world.schedules.get(d, (0, 0))
            districts.append({
                "id": d, "xy": self._km_xy(lat, lon),
                "open": open_, "close": close,
            })
        return {
            "scenario": self.scenario,
            "label": LABELS[self.scenario],
            "seed": self.world.seed,
            "fill_rate": self.world.fill_rate_name,
            "grouped": self.grouped_threshold is not None,
            "n_days": self.n_days,
            "step_min": cfg.STEP_MIN,
            "districts": districts,
            "depot": self._km_xy(*self.world.depot),
            "request_threshold": cfg.REQUEST_THRESHOLD,
            "grouped_threshold": cfg.GROUPED_THRESHOLD,
            "trucks": [{"id": c, "capacity": cap} for c, cap in cfg.TRUCKS],
            "bins": self._bin_static(),
            "max_iterations": cfg.CBBA_MAX_ITERATIONS,
            "emergency_fill": cfg.EMERGENCY_FILL * 100.0,
            "distance_cost": self.world.distance_cost,
            "speed_kmh": cfg.SPEED_KMH,
            "tmax_min": cfg.TMAX_MIN,
            "suggested_failure": {"truck": FAILURE[0], "minute": FAILURE[1]},
        }

    def metrics_live(self):
        m = self.metrics()
        epochs = [e for e in self.epoch_log if e["n_trucks"] > 0]
        u_opt = sum(e["u_opt"] for e in epochs)
        u_plan = sum(e["u_plan"] for e in epochs)
        poa = None
        if epochs and u_plan > 1e-9:
            poa = u_opt / u_plan
        last_it = None
        if self.iterations:
            last_it = self.iterations[-1]
        working = [t for t in self.trucks.values() if not t.failed]
        m.update({
            "poa": poa,
            # U_plan <= 0 alors que l'optimum gagne : PoA infini.
            "poa_inf": bool(epochs) and u_opt > 1e-9 and u_plan <= 1e-9,
            "efficiency": (u_plan / u_opt) if u_opt > 1e-9 else None,
            "iterations_last": last_it,
            "jain_km": jain_index([t.km for t in working]) if working else None,
            "messages_total": sum(
                e["messages"] or 0 for e in self.epoch_log),
            "decision_ms_last": (
                self.epoch_log[-1]["decision_ms"] if self.epoch_log else None),
            "decision_ms_mean": (
                sum(e["decision_ms"] for e in self.epoch_log)
                / len(self.epoch_log) if self.epoch_log else None),
            "bins_collected": sum(
                1 for b in self.world.bins.values() if b.collected_levels),
            "jain_volume": (
                jain_index([t.collected_volume for t in working])
                if working else None
            ),
        })
        return m

    def state(self, since_event=0):
        minute = self.minute
        day = int(minute // DAY_MIN)
        m = int(minute % DAY_MIN)
        bins = []
        for b in self.world.bins.values():
            bins.append({
                "id": b.bin_id, "district": b.district,
                "xy": self._km_xy(b.lat, b.lon),
                "fill": round(b.fill, 1),
                "overflowing": b.overflowing,
                "overflows": b.overflow_count,
                "reserved": self.reserved.get(b.bin_id),
                "priority": round(self.world.priority(
                    b.bin_id, self.world.day_name(minute)), 2),
                "market": self.world.market_active(
                    b.bin_id, self.world.day_name(minute)),
                "collections": len(b.collected_levels),
            })
        trucks = []
        for c, t in self.trucks.items():
            pos = self.truck_position(t, minute)
            route = [s for s in t.stops]
            trucks.append({
                "id": c, "capacity": t.capacity,
                "xy": self._km_xy(*pos),
                "load": round(t.load, 1),
                "failed": t.failed,
                "idle": t.idle,
                "route": route,
                "route_xy": [self._km_xy(*self._point(s)) for s in route],
                "km": round(t.km, 2),
                "volume": round(t.collected_volume, 1),
                "tours": t.tours,
                "wasted": t.wasted_visits,
            })
        open_districts = []
        for d, (o, cl) in self.world.schedules.items():
            inside = (o <= m < cl) if o <= cl else (m >= o or m < cl)
            if inside:
                open_districts.append(d)
        last_epoch = self.epoch_log[-1] if self.epoch_log else None
        return {
            "minute": minute,
            "day": day,
            "day_name": JOURS[day % 7],
            "clock": f"{m // 60:02d}:{m % 60:02d}",
            "finished": self.finished,
            "bins": bins,
            "trucks": trucks,
            "open_districts": open_districts,
            "metrics": self.metrics_live(),
            "last_epoch": last_epoch and {
                k: last_epoch[k] for k in
                ("minute", "n_bins", "n_trucks", "iterations",
                 "converged", "u_plan", "u_opt", "routes",
                 "decision_ms", "messages")
            },
            "events": [e for e in self.events if e["id"] > since_event],
        }


def compare_all(seed=1, n_days=1, fill_rate="mqtt", grouped=True,
                with_failure=False):
    """Lance les 7 scenarios sur la meme ville (meme graine) et
    retourne un tableau de resultats, pour l'onglet Comparaison."""
    rows = []
    failure = FAILURE if with_failure and n_days >= 2 else None
    for name in STRATEGY_ORDER:
        sim = Simulator(
            make_strategy(name, seed), seed, n_days=n_days,
            fill_rate=fill_rate, failure=failure,
            grouped_threshold="config" if grouped else None,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            r = sim.run()
        rows.append({
            "scenario": name, "label": LABELS[name],
            "overflows": r["overflows"],
            "overflow_hours": round(r["overflow_hours"], 1),
            "km_total": round(r["km_total"], 1),
            "collections": r["collections"],
            "mean_fill": round(r["mean_fill_at_collection"], 1),
            "wasted": r["wasted_visits"],
            "utility": round(r["utility_total"], 2),
            "jain_km": round(r["jain_km"], 3),
            "iterations_mean": round(r["iterations_mean"], 2),
        })
    return {"rows": rows, "failure": bool(failure), "seed": seed,
            "n_days": n_days}

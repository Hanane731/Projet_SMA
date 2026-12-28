"""
Simulateur rapide (sans MQTT, sans attente reelle).

Boucle par pas de STEP_MIN minutes :
1. les bacs se remplissent (modele quartier/jour) ; debordements ;
2. les camions en tournee avancent : arrivee aux bacs, collecte,
   retour et vidage au depot ;
3. epoque de decision : s'il y a des camions libres au depot et des
   bacs qui demandent une collecte (>= 80 %), la Strategy choisit
   les tournees. Les bacs >= 60 % du meme quartier qu'un bac urgent
   sont aussi proposes (collecte groupee). Les tournees fixes
   partent, elles, a heure fixe.

Une panne (truck_id, minute) retire un camion : ses bacs non visites
redeviennent libres.
"""

from dataclasses import dataclass, field
from typing import List, Optional

from game.metrics import jain_index
from game.utility import haversine_km

from experiments import config as cfg
from experiments.world import World

DEPOT = "DEPOT"


@dataclass
class TruckState:
    truck_id: str
    capacity: float
    pos: tuple
    load: float = 0.0
    stops: List[str] = field(default_factory=list)
    t_next: Optional[float] = None        # arrivee au prochain arret
    planned_at: float = 0.0
    failed: bool = False
    km: float = 0.0
    collected_volume: float = 0.0
    reward: float = 0.0
    tours: int = 0
    wasted_visits: int = 0
    queued_fixed: List[float] = field(default_factory=list)

    @property
    def idle(self):
        return not self.stops and self.t_next is None and not self.failed


class Simulator:

    def __init__(self, strategy, seed, n_days=cfg.DEFAULT_N_DAYS,
                 fill_rate=cfg.DEFAULT_FILL_RATE, failure=None,
                 distance_cost=None, grouped_threshold="config"):
        self.strategy = strategy
        # Seuil de la collecte groupee (None = desactivee).
        self.grouped_threshold = (
            cfg.GROUPED_THRESHOLD if grouped_threshold == "config"
            else grouped_threshold
        )
        self.world = World(seed, fill_rate, distance_cost)
        self.n_days = n_days
        self.failure = failure                # (truck_id, minute)
        self.trucks = {
            c: TruckState(c, cap, self.world.depot)
            for c, cap in cfg.TRUCKS
        }
        self.reserved = {}                    # bin -> truck_id
        self.epochs = 0
        self.iterations = []
        self.not_converged = 0
        self.partial_collections = 0

    # ------------------------------------------------------------
    def _point(self, stop):
        if stop == DEPOT:
            return self.world.depot
        b = self.world.bins[stop]
        return (b.lat, b.lon)

    def _start_tour(self, truck, route, minute):
        truck.stops = list(route) + [DEPOT]
        truck.planned_at = minute
        truck.tours += 1
        d = haversine_km(*truck.pos, *self._point(truck.stops[0]))
        truck.t_next = minute + d / cfg.SPEED_KMH * 60.0
        truck._leg_km = d
        if self.strategy.coordinated:
            for b in route:
                self.reserved[b] = truck.truck_id

    def _advance_truck(self, truck, now):
        """Traite les arrivees du camion jusqu'a la minute now."""
        while truck.t_next is not None and truck.t_next <= now:
            arrival = truck.t_next
            stop = truck.stops.pop(0)
            truck.km += truck._leg_km
            truck.pos = self._point(stop)
            service = 0.0

            if stop == DEPOT:
                truck.load = 0.0
            else:
                b = self.world.bins[stop]
                self.reserved.pop(stop, None)
                fixed = self.strategy.fixed_schedule
                if (not fixed and b.last_collected > truck.planned_at) or b.fill <= 0:
                    # Un autre camion est passe depuis la decision.
                    truck.wasted_visits += 1
                else:
                    room = truck.capacity - truck.load
                    volume = b.volume
                    taken = min(volume, room)
                    if taken < volume - 1e-9:
                        self.partial_collections += 1
                        if fixed:
                            # Tournee fixe : vider au depot, revenir.
                            truck.stops[:0] = [DEPOT, stop]
                    if taken > 0:
                        level = b.fill
                        day = self.world.day_name(arrival)
                        frac = taken / volume
                        truck.reward += (
                            self.world.priority(stop, day) * level / 100.0 * frac
                        )
                        truck.load += taken
                        truck.collected_volume += taken
                        b.collected_levels.append(level)
                        b.fill = max(0.0, b.fill - taken / b.capacity * 100.0)
                        b.last_collected = arrival
                        b.overflowing = False
                    service = cfg.SERVICE_MIN

            if truck.stops:
                d = haversine_km(*truck.pos, *self._point(truck.stops[0]))
                truck._leg_km = d
                truck.t_next = arrival + service + d / cfg.SPEED_KMH * 60.0
            else:
                truck.t_next = None

    def _fail_truck(self, truck_id):
        truck = self.trucks[truck_id]
        truck.failed = True
        for b in truck.stops:
            if self.reserved.get(b) == truck_id:
                self.reserved.pop(b, None)
        truck.stops = []
        truck.t_next = None

    # ------------------------------------------------------------
    def _pending(self, truck_ids):
        def free(b):
            return not (
                self.strategy.coordinated and b.bin_id in self.reserved
            )

        bins = self.world.bins.values()
        urgent = [
            b.bin_id for b in bins
            if b.fill >= cfg.REQUEST_THRESHOLD and free(b)
        ]
        if self.grouped_threshold is None or not urgent:
            return urgent
        # Collecte groupee : bacs deja assez pleins dans un quartier
        # ou un camion doit de toute facon aller.
        districts = {self.world.bins[b].district for b in urgent}
        grouped = [
            b.bin_id for b in bins
            if self.grouped_threshold <= b.fill < cfg.REQUEST_THRESHOLD
            and b.district in districts and free(b)
        ]
        return urgent + grouped

    def _decide(self, minute):
        idle = [c for c, t in self.trucks.items() if t.idle]
        if not idle:
            return
        if self.strategy.fixed_schedule:
            m = minute % (24 * 60)
            for c in idle:
                t = self.trucks[c]
                starts = self.strategy.start_minutes(self.world, c)
                if any(m == s for s in starts) or t.queued_fixed:
                    t.queued_fixed = []
                    self._start_tour(t, self.strategy.route(self.world, c), minute)
            # Un camion occupe a l'heure fixe partira des qu'il est libre.
            for c, t in self.trucks.items():
                if not t.idle and not t.failed:
                    if any(m == s for s in self.strategy.start_minutes(self.world, c)):
                        t.queued_fixed.append(minute)
            return
        pending = self._pending(idle)
        if not pending:
            return
        plan = self.strategy.plan(self.world, minute, pending, idle)
        self.epochs += 1
        if plan.iterations is not None:
            self.iterations.append(plan.iterations)
        if not plan.converged:
            self.not_converged += 1
        for c, route in plan.routes.items():
            if route:
                self._start_tour(self.trucks[c], route, minute)

    # ------------------------------------------------------------
    def run(self):
        step = cfg.STEP_MIN
        end = self.n_days * 24 * 60
        minute = 0
        while minute < end:
            if self.failure and minute == self.failure[1]:
                self._fail_truck(self.failure[0])
            self.world.fill_step(minute, step)
            minute += step
            for t in self.trucks.values():
                if not t.failed:
                    self._advance_truck(t, minute)
            self._decide(minute)
        return self.metrics()

    # ------------------------------------------------------------
    def metrics(self):
        bins = self.world.bins.values()
        trucks = list(self.trucks.values())
        levels = [lv for b in bins for lv in b.collected_levels]
        km = [t.km for t in trucks]
        vol = [t.collected_volume for t in trucks]
        c = self.world.distance_cost
        utility = [t.reward - c * t.km for t in trucks]
        working = [t for t in trucks if not t.failed] or trucks
        return {
            "strategy": self.strategy.name,
            "seed": self.world.seed,
            "fill_rate": self.world.fill_rate_name,
            "distance_cost": c,
            "grouped_threshold": (
                "" if self.grouped_threshold is None
                else self.grouped_threshold
            ),
            "days": self.n_days,
            "failure": f"{self.failure[0]}@{self.failure[1]}" if self.failure else "",
            "overflows": sum(b.overflow_count for b in bins),
            "overflow_hours": sum(b.overflow_minutes for b in bins) / 60.0,
            "collections": len(levels),
            "mean_fill_at_collection": sum(levels) / len(levels) if levels else 0.0,
            "km_total": sum(km),
            "km_per_collection": sum(km) / len(levels) if levels else 0.0,
            "volume_total_l": sum(vol),
            "utility_total": sum(utility),
            "wasted_visits": sum(t.wasted_visits for t in trucks),
            "partial_collections": self.partial_collections,
            "tours": sum(t.tours for t in trucks),
            "epochs": self.epochs,
            "iterations_mean": (
                sum(self.iterations) / len(self.iterations)
                if self.iterations else 0.0
            ),
            "iterations_max": max(self.iterations) if self.iterations else 0,
            "not_converged": self.not_converged,
            "jain_km": jain_index([t.km for t in working]),
            "jain_volume": jain_index([t.collected_volume for t in working]),
            "jain_utility": jain_index(
                [max(0.0, t.reward - c * t.km) for t in working]
            ),
            **{f"km_{t.truck_id}": t.km for t in trucks},
            **{f"vol_{t.truck_id}": t.collected_volume for t in trucks},
        }

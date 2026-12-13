"""
Ville simulee pour les experiences : bacs, camions, base de
connaissances et modele de remplissage selon le quartier et le jour.
"""

import math
import random
from dataclasses import dataclass, field

from game.instance import Instance, Task, TruckSpec
from game.utility import haversine_km
from knowledge.knowledge_base import KnowledgeBase

from experiments import config as cfg

DAY_MIN = 24 * 60


def offset_position(distance_km, bearing_deg):
    """Point a distance_km du depot dans la direction bearing_deg."""
    north = distance_km * math.cos(math.radians(bearing_deg))
    east = distance_km * math.sin(math.radians(bearing_deg))
    lat = cfg.BASE_LATITUDE + north / 111.32
    lon = cfg.BASE_LONGITUDE + east / (
        111.32 * math.cos(math.radians(cfg.BASE_LATITUDE))
    )
    return lat, lon


@dataclass
class SimBin:
    bin_id: str
    district: str
    lat: float
    lon: float
    capacity: float
    fill: float = 0.0                       # en %
    overflowing: bool = False
    overflow_count: int = 0
    overflow_minutes: float = 0.0
    last_collected: float = -1.0            # minute absolue
    collected_levels: list = field(default_factory=list)

    @property
    def volume(self):
        return self.capacity * self.fill / 100.0


class World:
    """Ville + base de connaissances + modele de remplissage."""

    _kb = None

    def __init__(self, seed, fill_rate=cfg.DEFAULT_FILL_RATE,
                 distance_cost=None):
        self.seed = seed
        # c de l'utilite (analyse de sensibilite possible).
        self.distance_cost = (
            cfg.DISTANCE_COST if distance_cost is None else distance_cost
        )
        self.rng = random.Random(seed)
        self.base_rate = cfg.FILL_RATES[fill_rate]
        self.fill_rate_name = fill_rate
        self.kb = World.knowledge_base()
        self.depot = (cfg.BASE_LATITUDE, cfg.BASE_LONGITUDE)
        self.bins = {}
        index = 1
        for district, (dist_km, bearing) in cfg.DISTRICT_LAYOUT.items():
            c_lat, c_lon = offset_position(dist_km, bearing)
            for k in range(cfg.BINS_PER_DISTRICT):
                angle = math.radians(72 * k)
                lat = c_lat + cfg.DISTRICT_RADIUS_KM * math.cos(angle) / 111.32
                lon = c_lon + cfg.DISTRICT_RADIUS_KM * math.sin(angle) / (
                    111.32 * math.cos(math.radians(cfg.BASE_LATITUDE))
                )
                bin_id = f"B{index:03d}"
                self.bins[bin_id] = SimBin(
                    bin_id, district, lat, lon, cfg.BIN_CAPACITY_L,
                    fill=self.rng.uniform(*cfg.INITIAL_FILL_RANGE),
                )
                index += 1
        self.truck_capacity = dict(cfg.TRUCKS)
        self.schedules = self._read_schedules()
        self._priority_cache = {}
        self._market_cache = {}

    # ------------------------------------------------------------
    @classmethod
    def knowledge_base(cls):
        if cls._kb is None:
            cls._kb = KnowledgeBase()
        return cls._kb

    def _read_schedules(self):
        out = {}
        for item in self.kb.get_all_collection_schedules():
            sh, sm = map(int, item["start_hour"].split(":"))
            eh, em = map(int, item["end_hour"].split(":"))
            out[item["district_id"]] = (sh * 60 + sm, eh * 60 + em)
        return out

    @staticmethod
    def day_name(minute):
        return cfg.DAYS[int(minute // DAY_MIN) % 7]

    def priority(self, bin_id, day):
        key = (bin_id, day)
        if key not in self._priority_cache:
            info = self.kb.calculate_bin_priority(bin_id, day)
            self._priority_cache[key] = float(info["priority"])
        return self._priority_cache[key]

    def market_active(self, bin_id, day):
        key = (bin_id, day)
        if key not in self._market_cache:
            self._market_cache[key] = bool(
                self.kb.is_market_active(bin_id, day)
            )
        return self._market_cache[key]

    # ------------------------------------------------------------
    def hourly_rate(self, b, day):
        """Vitesse moyenne de remplissage (%/h) du bac ce jour-la."""
        rate = self.base_rate * cfg.DISTRICT_FACTOR[b.district]
        if day in ("Saturday", "Sunday"):
            rate *= cfg.WEEKEND_FACTOR
        if self.market_active(b.bin_id, day):
            rate *= cfg.MARKET_FACTOR
        return rate

    def fill_step(self, minute, step_min):
        """Remplit tous les bacs pendant un pas ; compte les
        debordements (passage a 100 %) et leur duree."""
        day = self.day_name(minute)
        for b in self.bins.values():
            noise = self.rng.uniform(*cfg.NOISE_RANGE)
            b.fill = min(
                cfg.OVERFLOW_LEVEL,
                b.fill + self.hourly_rate(b, day) * step_min / 60.0 * noise,
            )
            if b.fill >= cfg.OVERFLOW_LEVEL:
                if not b.overflowing:
                    b.overflow_count += 1
                b.overflowing = True
                b.overflow_minutes += step_min
            else:
                b.overflowing = False

    def predicted_fill(self, b, day):
        """Remplissage prevu (%) a l'arrivee d'un camion parti du depot,
        avec la vitesse moyenne du modele (celle que connait BinAgent)."""
        minutes = haversine_km(*self.depot, b.lat, b.lon) / cfg.SPEED_KMH * 60.0
        return min(100.0, b.fill + self.hourly_rate(b, day) * minutes / 60.0)

    # ------------------------------------------------------------
    def instance(self, minute, task_ids, truck_ids):
        """
        Instance du jeu a cette minute : bacs demandes, camions libres
        au depot, w_b de l'ontologie pour le jour courant.
        """
        day = self.day_name(minute)
        tasks = {}
        for t in task_ids:
            b = self.bins[t]
            tasks[t] = Task(
                t, b.lat, b.lon,
                weight=self.priority(t, day),
                # Prevision : remplissage a l'arrivee directe depuis
                # le depot (comme TruckAgent.predicted_fill_at_arrival).
                fill=self.predicted_fill(b, day) / 100.0,
                volume=b.volume,
                district=b.district,
            )
        trucks = {
            c: TruckSpec(c, self.truck_capacity[c], *self.depot)
            for c in truck_ids
        }
        return Instance(
            depot=self.depot,
            tasks=tasks,
            trucks=trucks,
            distance_cost=self.distance_cost,
            speed_kmh=cfg.SPEED_KMH,
            service_min=cfg.SERVICE_MIN,
            tmax_min=cfg.TMAX_MIN,
            start_minute=minute % DAY_MIN,
            schedules=dict(self.schedules),
            emergency_fill=cfg.EMERGENCY_FILL,
        )

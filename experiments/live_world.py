"""
Adaptateur entre la simulation en direct (main_cbba.py) et les
Strategy de experiments/strategies.py.

Une Strategy attend un objet « world » (experiments/world.py). Ici,
le même rôle est joué par les vrais agents : les BinAgent donnent
les niveaux, les TruckAgent donnent leur position et leur place
restante, la base de connaissances donne w_b et les horaires.
Ainsi, la démo en direct (--scenario) utilise exactement les mêmes
règles d'attribution que python -m experiments.run_all.
"""

from dataclasses import dataclass

from game.instance import Instance, Task, TruckSpec
from game.utility import haversine_km

DAY_MIN = 24 * 60


@dataclass
class LiveBin:
    """Vue d'un bac pour FixedRoutesStrategy (quartier, position)."""
    bin_id: str
    district: str
    lat: float
    lon: float


class LiveWorld:

    def __init__(self, bin_agents, truck_agents, knowledge_base,
                 depot, day, distance_cost):
        self.bin_agents = {a.bin.bin_id: a for a in bin_agents}
        self.truck_agents = {a.truck.truck_id: a for a in truck_agents}
        self.kb = knowledge_base
        self.depot = depot
        self.day = day
        self.distance_cost = distance_cost

        self.bins = {}
        for bin_id, agent in sorted(self.bin_agents.items()):
            district = knowledge_base.get_bin_info(bin_id)["district"]
            self.bins[bin_id] = LiveBin(
                bin_id, district, agent.bin.latitude, agent.bin.longitude
            )

        self.schedules = {}
        for item in knowledge_base.get_all_collection_schedules():
            sh, sm = map(int, item["start_hour"].split(":"))
            eh, em = map(int, item["end_hour"].split(":"))
            self.schedules[item["district_id"]] = (
                sh * 60 + sm, eh * 60 + em
            )

        self.truck_capacity = {
            c: a.truck.capacity for c, a in self.truck_agents.items()
        }

    def day_name(self, minute):
        # main_cbba.py simule un seul jour (option --day).
        return self.day

    def instance(self, minute, task_ids, truck_ids):
        """
        Même instance que World.instance, mais avec l'état réel
        des bacs (niveaux lus par les BinAgent).
        """
        any_agent = next(iter(self.truck_agents.values()))
        tasks = {}
        for t in task_ids:
            agent = self.bin_agents[t]
            fill = agent.bin.fill_level
            # Prevision a l'arrivee directe depuis le depot.
            minutes = haversine_km(
                *self.depot, agent.bin.latitude, agent.bin.longitude
            ) / any_agent.SPEED_KMH * 60.0
            tasks[t] = Task(
                t, agent.bin.latitude, agent.bin.longitude,
                weight=float(
                    self.kb.calculate_bin_priority(t, self.day)["priority"]
                ),
                fill=agent.predicted_fill(minutes) / 100.0,
                volume=agent.bin.capacity * fill / 100.0,
                district=self.bins[t].district,
            )

        # Comme dans experiments/, une tournee part du depot : seuls
        # les camions revenus au depot et vides sont planifies.
        trucks = {}
        for c in truck_ids:
            truck = self.truck_agents[c].truck
            trucks[c] = TruckSpec(
                c, truck.remaining_capacity(), *self.depot
            )

        return Instance(
            depot=self.depot,
            tasks=tasks,
            trucks=trucks,
            distance_cost=self.distance_cost,
            speed_kmh=any_agent.SPEED_KMH,
            service_min=any_agent.service_min,
            tmax_min=any_agent.tmax_min,
            start_minute=minute % DAY_MIN,
            schedules=dict(self.schedules),
            emergency_fill=any_agent.EMERGENCY_FILL,
        )

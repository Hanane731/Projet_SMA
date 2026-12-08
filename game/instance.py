"""
Description d'une instance du probleme de collecte.

Notations du cahier des charges :
    w_b : priorite du bac b (fournie par la base de connaissances)
    f_b : taux de remplissage dans [0, 1]
    v_b : volume a collecter (litres)
    c   : cout par kilometre (distance_cost)
"""

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class Task:
    task_id: str
    lat: float
    lon: float
    weight: float            # w_b
    fill: float              # f_b dans [0, 1]
    volume: float            # v_b (litres)
    district: Optional[str] = None


@dataclass(frozen=True)
class TruckSpec:
    truck_id: str
    capacity: float          # C_camion (litres)
    lat: float               # position de depart
    lon: float


@dataclass
class Instance:
    depot: Tuple[float, float]
    tasks: Dict[str, Task]
    trucks: Dict[str, TruckSpec]

    distance_cost: float = 0.1       # c (utilite par km)
    speed_kmh: float = 25.0
    service_min: float = 3.0         # temps de vidage d'un bac
    tmax_min: float = 240.0          # T_max (minutes)

    # Heure de depart (minutes depuis minuit) et horaires autorises
    # par quartier : {"D03": (17 * 60, 2 * 60)}. Un horaire peut
    # passer minuit (debut > fin). Quartier absent = toujours permis.
    start_minute: float = 8 * 60
    schedules: Dict[str, Tuple[int, int]] = field(default_factory=dict)

    # Derogation d'urgence : au-dela de ce taux, l'horaire est ignore.
    emergency_fill: float = 0.95

    def task_ids(self):
        return sorted(self.tasks)

    def truck_ids(self):
        return sorted(self.trucks)

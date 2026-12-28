"""
Test de base du TruckAgent : heritage, perception et decision.

Ancienne version : un script qui creait le camion et la poubelle
sans coordonnees GPS. Le calcul de distance exige des coordonnees
(ValueError). On donne maintenant des positions, et on verifie
le resultat au lieu de seulement l'afficher.
"""

from agents.base_agent import UtilityAgent
from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from knowledge.knowledge_base import KnowledgeBase
from models.bin import Bin
from models.truck import Truck

DEPOT = (33.5731, -7.5898)


def make_bin_agent(bin_id, fill, north_km):
    bin_object = Bin(
        bin_id=bin_id,
        location=bin_id,
        capacity=1000,
        waste_type="plastic",
        zone="D01",
        latitude=DEPOT[0] + north_km / 111.32,
        longitude=DEPOT[1]
    )
    bin_object.update_fill_level(fill)
    agent = BinAgent(bin_object)
    agent.decide()
    return agent


def make_truck_agent():
    truck = Truck(
        truck_id="T001",
        location="Depot",
        capacity=3000,
        latitude=DEPOT[0],
        longitude=DEPOT[1]
    )
    # Lundi 05:00 : D01 est dans son horaire (03:30 - 09:00).
    return TruckAgent(
        truck,
        knowledge_base=KnowledgeBase(),
        current_day="Monday",
        simulation_time="05:00"
    )


def test_truck_agent_perceives_and_ranks_requests():
    full_near = make_bin_agent("B001", 85, 1.0)
    full_far = make_bin_agent("B003", 85, 3.0)
    not_full = make_bin_agent("B004", 40, 0.5)

    agent = make_truck_agent()

    assert isinstance(agent, UtilityAgent)

    # Seules les poubelles >= 80 % demandent une collecte.
    perceived = agent.perceive([full_near, full_far, not_full])
    assert perceived == [full_near, full_far]

    # A remplissage et priorite egaux, la plus proche passe d'abord.
    assert agent.decide([full_far, full_near, not_full]) == [
        full_near, full_far
    ]

    status = agent.get_status()
    assert status["truck_id"] == "T001"
    assert status["remaining_capacity"] == 3000

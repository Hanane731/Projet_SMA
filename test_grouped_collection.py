"""
Collecte groupee (un bac >= 60 % part avec un bac urgent >= 80 %
du meme quartier) et prevision du remplissage a l'arrivee.
"""

from types import SimpleNamespace

from agents.bin_agent import BinAgent
from agents.city_agent import CityAgent
from experiments.simulator import Simulator
from experiments.strategies import OptimumStrategy
from knowledge.knowledge_base import KnowledgeBase
from models.bin import Bin


def make_bin(bin_id, fill):
    obj = Bin(bin_id=bin_id, location=bin_id, capacity=1000,
              waste_type="general", zone="z", latitude=33.6,
              longitude=-7.6)
    obj.update_fill_level(fill)
    agent = BinAgent(obj)
    agent.decide()
    return agent


def test_bin_grouped_only_between_60_and_80():
    assert make_bin("B001", 65).set_grouped(True)
    assert not make_bin("B001", 55).set_grouped(True)
    urgent = make_bin("B001", 85)
    assert not urgent.set_grouped(True)          # deja urgent
    assert urgent.collectable


def test_city_rule_groups_same_district_only():
    # B001-B005 : D01 ; B006-B010 : D02 (ontologie).
    bins = [make_bin("B001", 90), make_bin("B002", 70),
            make_bin("B003", 50), make_bin("B006", 75)]
    city = CityAgent(SimpleNamespace(name="test"), bins, [],
                     KnowledgeBase())
    assert city.apply_grouped_collection() == ["B002"]

    # Le bac urgent est vide : B002 reste groupe seulement s'il est
    # deja dans une tournee.
    bins[0].bin.update_fill_level(0)
    bins[0].decide()
    assert city.apply_grouped_collection({"B002"}) == ["B002"]
    assert city.apply_grouped_collection() == []


def test_grouped_bin_can_be_assigned_and_emptied():
    agent = make_bin("B002", 70)
    assert not agent.assign_to_truck("T001")
    agent.set_grouped(True)
    assert agent.assign_to_truck("T001")
    assert agent.start_collection("T001")
    assert agent.complete_collection("T001") == 700
    assert not agent.grouped


def test_simulator_pending_adds_grouped_bins():
    sim = Simulator(OptimumStrategy(), seed=1)
    for b in sim.world.bins.values():
        b.fill = 10.0
    sim.world.bins["B001"].fill = 85.0           # D01 urgent
    sim.world.bins["B002"].fill = 65.0           # D01 groupe
    sim.world.bins["B007"].fill = 70.0           # D02 : pas d'urgent
    assert sim._pending([]) == ["B001", "B002"]

    off = Simulator(OptimumStrategy(), seed=1, grouped_threshold=None)
    for b_id, b in sim.world.bins.items():
        off.world.bins[b_id].fill = b.fill
    assert off._pending([]) == ["B001"]


def test_fill_model_learns_rate_and_ignores_collection():
    agent = make_bin("B001", 40)
    agent.update_fill_model(10)                 # premiere mesure
    assert agent.fill_rate == 0.0
    for level in (41.0, 42.0, 43.0, 44.0, 45.0, 46.0, 47.0, 48.0):
        agent.bin.update_fill_level(level)
        agent.update_fill_model(10)              # +1 % / 10 min = 6 %/h
    assert 4.5 < agent.fill_rate <= 6.0
    rate = agent.fill_rate
    agent.bin.update_fill_level(0)               # collecte : pas une vitesse
    agent.update_fill_model(10)
    assert agent.fill_rate == rate
    assert agent.predicted_fill(60) == rate      # 0 % + 1 h
    agent.bin.update_fill_level(99)
    assert agent.predicted_fill(600) == 100.0


def test_truck_utility_uses_predicted_fill():
    from agents.truck_agent import TruckAgent
    from models.truck import Truck

    truck = Truck(truck_id="T001", location="Depot", capacity=3000,
                  latitude=33.57, longitude=-7.59)
    agent = TruckAgent(truck, knowledge_base=KnowledgeBase(),
                       current_day="Monday", simulation_time="05:00")
    bin_agent = make_bin("B003", 80)
    still = agent.calculate_request_utility(bin_agent)
    bin_agent.fill_rate = 12.0                   # se remplit vite
    assert agent.predicted_fill_at_arrival(bin_agent) > 80
    assert agent.calculate_request_utility(bin_agent) > still


def test_waste_type_and_school_change_priority():
    kb = KnowledgeBase()
    assert kb.calculate_bin_priority("B004", "Monday")["priority"] == 1.3
    assert kb.calculate_bin_priority("B012", "Monday")["priority"] == 1.7
    assert kb.calculate_bin_priority("B003", "Monday")["priority"] == 1.0

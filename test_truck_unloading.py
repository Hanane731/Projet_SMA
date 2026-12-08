from models.truck import Truck
from agents.truck_agent import TruckAgent

DEPOT = (33.5731, -7.5898)


class FakeKnowledgeBase:
    """Remplace la base de connaissances : inutile pour ce test."""


def make_agent(capacity=3000):
    truck = Truck(
        "T001", "Depot", capacity,
        latitude=DEPOT[0], longitude=DEPOT[1]
    )
    agent = TruckAgent(
        truck,
        knowledge_base=FakeKnowledgeBase(),
        current_day="Monday"
    )
    return agent


def test_empty_truck_does_not_return():
    agent = make_agent()
    assert not agent.needs_unloading()


def test_nearly_full_idle_truck_needs_unloading():
    agent = make_agent(capacity=3000)
    agent.truck.load_waste(2500)          # reste 500 L < 1000 L
    assert agent.needs_unloading()


def test_truck_with_room_does_not_return():
    agent = make_agent(capacity=3000)
    agent.truck.load_waste(1000)          # reste 2000 L
    assert not agent.needs_unloading()


def test_full_truck_returns_to_depot_and_unloads():
    agent = make_agent(capacity=3000)
    agent.truck.load_waste(2800)
    agent.truck.update_position(DEPOT[0] + 0.03, DEPOT[1])   # ~3,3 km

    # 5 minutes a 30 km/h = 2,5 km par appel : 2 appels suffisent.
    for _ in range(5):
        agent.advance_mission(delta_seconds=300)
        if agent.unload_count:
            break

    assert agent.unload_count == 1
    assert agent.truck.current_load == 0
    assert agent.mission_status == "idle"
    assert abs(agent.truck.latitude - DEPOT[0]) < 1e-9
    assert 3.0 < agent.total_distance_km < 3.7


def test_distance_counter_stays_zero_when_idle():
    agent = make_agent()
    agent.advance_mission(delta_seconds=300)
    assert agent.total_distance_km == 0.0

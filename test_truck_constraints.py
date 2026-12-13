"""
Tests de l'etape 2 : contraintes de tournee et debordements.

- horaire verifie a l'heure d'ARRIVEE au bac ;
- derogation d'urgence (>= 95 %) ;
- T_max (trajet + vidages + retour au depot) ;
- retour au depot compte dans la distance et dans l'offre ;
- comptage des debordements et du remplissage a la collecte.
"""

from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from models.bin import Bin
from models.truck import Truck

DEPOT = (33.5731, -7.5898)


class ScheduleKnowledgeBase:
    """Base de connaissances minimale avec horaires par quartier."""

    def __init__(self, schedules=None):
        # {district: ("HH:MM", "HH:MM")}
        self.schedules = schedules or {}

    def get_bin_info(self, bin_id):
        return {"district": "D01"}

    def get_all_collection_schedules(self):
        return [
            {"district_id": d, "start_hour": s, "end_hour": e}
            for d, (s, e) in self.schedules.items()
        ]

    def is_collection_time_allowed(
        self, district_id, current_time=None, fill_level=None
    ):
        if fill_level is not None and fill_level >= 95:
            return True

        if district_id not in self.schedules:
            return True

        start, end = self.schedules[district_id]
        return start <= current_time <= end

    def calculate_bin_priority(self, bin_id, current_day):
        return {"priority": 1.0}


def make_bin(bin_id, lat, lon, fill):
    bin_object = Bin(
        bin_id=bin_id,
        location="test",
        capacity=1000,
        waste_type="general",
        zone="test",
        latitude=lat,
        longitude=lon
    )
    bin_object.update_fill_level(fill)
    agent = BinAgent(bin_object)
    agent.decide()
    return agent


def make_truck(kb, time="08:00", tmax_min=None, lat=None, lon=None):
    truck = Truck(
        truck_id="T001",
        location="Depot",
        capacity=5000,
        latitude=DEPOT[0],
        longitude=DEPOT[1]
    )
    agent = TruckAgent(
        truck,
        knowledge_base=kb,
        current_day="Monday",
        simulation_time=time,
        tmax_min=tmax_min
    )
    # Le depot est la position de depart ; le camion peut
    # ensuite etre place ailleurs.
    if lat is not None:
        truck.update_position(lat, lon)
    return agent


# Environ 0,3 km et 5 km au nord du depot.
NEAR = (DEPOT[0] + 0.003, DEPOT[1])
FAR = (DEPOT[0] + 0.045, DEPOT[1])


def test_time_window_is_checked_at_arrival():
    kb = ScheduleKnowledgeBase({"D01": ("03:30", "09:00")})
    near = make_bin("B001", *NEAR, fill=85)
    agents = {"B001": near}

    # 09:00 est encore autorise, mais le camion arrive
    # vers 09:01 : la collecte est refusee.
    truck = make_truck(kb, time="09:00")
    ok, reason = truck.check_route_feasibility(["B001"], agents)
    assert not ok and "horaire" in reason
    assert truck.build_cbba_bundle([near]) == []

    # A 08:50, l'arrivee est avant 09:00.
    truck = make_truck(kb, time="08:50")
    ok, _ = truck.check_route_feasibility(["B001"], agents)
    assert ok
    assert truck.build_cbba_bundle([near]) == ["B001"]


def test_emergency_allows_late_arrival():
    kb = ScheduleKnowledgeBase({"D01": ("03:30", "09:00")})
    near = make_bin("B001", *NEAR, fill=96)
    truck = make_truck(kb, time="09:00")

    ok, _ = truck.check_route_feasibility(["B001"], {"B001": near})
    assert ok
    assert truck.build_cbba_bundle([near]) == ["B001"]


def test_tmax_includes_return_to_depot():
    kb = ScheduleKnowledgeBase()
    near = make_bin("B001", *NEAR, fill=85)
    agents = {"B001": near}

    # 0,33 km aller (0,8 min) + 3 min de vidage + 0,33 km retour
    # (0,8 min) = 4,6 min. Sans le retour : 3,8 min.
    truck = make_truck(kb, tmax_min=4.2)
    ok, reason = truck.check_route_feasibility(["B001"], agents)
    assert not ok and "T_max" in reason
    assert truck.build_cbba_bundle([near]) == []

    truck = make_truck(kb, tmax_min=5)
    ok, _ = truck.check_route_feasibility(["B001"], agents)
    assert ok
    assert truck.build_cbba_bundle([near]) == ["B001"]


def test_far_bin_with_negative_utility_is_not_taken():
    """U = w f - c delta : 5 km aller + 5 km retour coutent
    0,1 x 10 = 1,0 > 0,85. Le bac n'est pas rentable."""
    kb = ScheduleKnowledgeBase()
    far = make_bin("B002", *FAR, fill=85)
    truck = make_truck(kb)

    ok, _ = truck.check_route_feasibility(["B002"], {"B002": far})
    assert ok
    assert truck.build_cbba_bundle([far]) == []


def test_route_distance_includes_return_to_depot():
    kb = ScheduleKnowledgeBase()
    # Camion a 1 km au nord du depot.
    truck = make_truck(kb, lat=DEPOT[0] + 0.009, lon=DEPOT[1])

    toward_depot = make_bin("B001", DEPOT[0] + 0.0045, DEPOT[1], 85)
    away = make_bin("B002", DEPOT[0] + 0.0135, DEPOT[1], 85)
    agents = {"B001": toward_depot, "B002": away}

    # Les deux bacs sont a 0,5 km du camion, mais le retour
    # au depot est plus long depuis B002.
    d_toward = truck._calculate_route_distance(["B001"], agents)
    d_away = truck._calculate_route_distance(["B002"], agents)
    assert abs(d_toward - 1.0) < 0.01
    assert abs(d_away - 2.0) < 0.01

    bid_toward, _ = truck._calculate_insertion_bid(
        toward_depot, [], 0, agents
    )
    bid_away, _ = truck._calculate_insertion_bid(away, [], 0, agents)
    assert bid_toward > bid_away


def test_overflow_count_and_fill_at_collection():
    agent = make_bin("B001", *NEAR, fill=100)

    # make_bin a deja appele decide() une fois.
    agent.decide()
    agent.decide()
    assert agent.overflowing
    assert agent.overflow_count == 1
    assert agent.overflow_steps == 3

    assert agent.assign_to_truck("T001")
    assert agent.start_collection("T001")
    assert agent.complete_collection("T001") == 1000
    assert agent.collected_fill_levels == [100]
    assert not agent.overflowing

    agent.decide()
    assert agent.overflow_count == 1

    # Nouveau debordement apres la collecte.
    agent.bin.update_fill_level(100)
    agent.decide()
    assert agent.overflow_count == 2
    assert agent.overflow_steps == 4


def test_bid_on_bin_whose_window_opens_before_arrival():
    """
    Regression (etape 4) : a 16:50, un bac de D03 (horaire 17:00-02:00)
    doit recevoir une offre si le camion arrive apres 17:00. Avant,
    l'horaire etait aussi verifie a l'heure actuelle, ce qui refusait
    le bac.
    """
    from experiments.strategies import CBBAStrategy
    from experiments.world import World

    world = World(seed=1)
    for b in world.bins.values():
        b.fill = 20.0
    world.bins["B011"].fill = 90.0          # quartier D03

    minute = 16 * 60 + 50                   # lundi 16:50
    bin_agents, truck_agents = CBBAStrategy.build_agents(
        world, minute, ["B011"], ["T001"]
    )
    agent = truck_agents[0]
    agent.init_consensus(bin_agents, ["T001"])
    assert agent.cbba_path == ["B011"]

    # A 15:00, l'arrivee reste avant 17:00 : pas d'offre.
    bin_agents, truck_agents = CBBAStrategy.build_agents(
        world, 15 * 60, ["B011"], ["T001"]
    )
    agent = truck_agents[0]
    agent.init_consensus(bin_agents, ["T001"])
    assert agent.cbba_path == []


def test_visit_order_breaks_ties_by_urgency():
    """
    Etape 5 : depot -> A -> B -> depot et depot -> B -> A -> depot ont
    la meme distance ; le camion visite d'abord le bac le plus plein.
    """
    from experiments.strategies import CBBAStrategy
    from experiments.world import World

    world = World(seed=1)
    for b in world.bins.values():
        b.fill = 20.0
    for full, other in (("B006", "B008"), ("B008", "B006")):
        world.bins[full].fill = 99.0
        world.bins[other].fill = 85.0
        minute = 4 * 60 + 0                  # 04:00 : D02 ouvert
        bin_agents, truck_agents = CBBAStrategy.build_agents(
            world, minute, ["B006", "B008"], ["T003"]
        )
        agent = truck_agents[0]
        agent.init_consensus(bin_agents, ["T003"])
        assert len(agent.cbba_path) == 2
        assert agent.cbba_path[0] == full


def test_urgency_order_keeps_distance():
    from game.utility import route_distance, urgency_order
    from experiments.world import World

    world = World(seed=2)
    ids = ["B006", "B007", "B016"]
    for t, f in zip(ids, (80.0, 90.0, 99.0)):
        world.bins[t].fill = f
    inst = world.instance(4 * 60, ids, ["T003"])
    truck = inst.trucks["T003"]
    route = ["B006", "B007", "B016"]
    ordered = urgency_order(inst, truck, route)
    assert sorted(ordered) == sorted(route)
    assert abs(route_distance(inst, truck, ordered)
               - route_distance(inst, truck, route)) < 1e-9


def test_actuator_status_reports_real_state_changes():
    """
    Etape 5, point 3 : apres la commande de tournee, le camion
    renvoie son etat reel (parti, bac vide, retour, decharge).
    """
    agent = make_truck(ScheduleKnowledgeBase())

    first = agent.pop_actuator_status()
    assert first["events"] == ["idle"]
    assert agent.pop_actuator_status() is None      # rien n'a change

    # Ce que fait start_next_mission au depart vers un bac.
    agent.current_target_bin_id = "B001"
    agent.mission_status = "moving"
    agent._actuator_departures.append("B001")
    status = agent.pop_actuator_status()
    assert status["events"] == ["departed"]
    assert status["departed_to"] == ["B001"]

    # Bac proche : depart, arrivee et vidage dans le meme pas.
    agent._actuator_departures.append("B002")
    agent.mission_completed_count += 2
    agent.last_completed_bin_id = "B002"
    agent.current_target_bin_id = None
    agent.mission_status = "idle"
    status = agent.pop_actuator_status()
    assert status["events"] == ["departed", "collected"]
    assert status["departed_to"] == ["B002"]
    assert status["bin_id"] == "B002"

    agent.current_target_bin_id = None
    agent.mission_status = "returning"
    assert agent.pop_actuator_status()["events"] == ["returning"]

    agent.unload_count += 1
    agent.mission_status = "idle"
    assert agent.pop_actuator_status()["events"] == ["unloaded"]

    agent.truck.available = False
    assert agent.pop_actuator_status()["events"] == ["failed"]


def test_truck_status_message_is_validated_and_retained():
    from mqtt.mqtt_client import publish_truck_status, validate_truck_status

    good = {
        "events": ["collected", "departed"],
        "mission_status": "moving",
        "target": "B004",
        "departed_to": ["B004"],
        "bin_id": "B002",
        "load_l": 1840.0,
        "route": ["B004", "B007"]
    }
    assert validate_truck_status(good)
    assert not validate_truck_status({**good, "events": ["flying"]})
    assert not validate_truck_status({**good, "events": []})
    assert not validate_truck_status({**good, "route": "B004"})
    assert not validate_truck_status({**good, "departed_to": "B004"})

    class Info:
        rc = 0

        def wait_for_publish(self, timeout=None):
            pass

        def is_published(self):
            return True

    class FakeClient:
        def __init__(self):
            self.calls = []

        def publish(self, topic, payload, qos=0, retain=False):
            self.calls.append((topic, qos, retain))
            return Info()

    client = FakeClient()
    publish_truck_status(client, "T001", good)
    assert client.calls == [("fleet/truck/T001/status", 1, True)]


def test_actuator_follows_route_command():
    agent = make_truck(ScheduleKnowledgeBase())
    assert agent.pop_actuator_status()["actuator_active"] is False
    agent.current_target_bin_id = "B001"
    agent.mission_status = "moving"
    agent._actuator_departures.append("B001")
    status = agent.pop_actuator_status()
    assert status["actuator_active"] is True
    assert agent.actuator.get_status()
    agent.truck.available = False
    assert agent.pop_actuator_status()["actuator_active"] is False

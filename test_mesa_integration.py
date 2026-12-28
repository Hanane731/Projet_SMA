
from datetime import datetime

from models.city import City
from models.bin import Bin
from models.district import District
from models.truck import Truck
from models.depot import Depot

from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from agents.city_agent import CityAgent
from agents.depot_agent import DepotAgent

from knowledge.knowledge_base import KnowledgeBase

from simulation.waste_collection_model import WasteCollectionModel


# ==================================================
# 1. CONFIGURATION
# ==================================================

SIMULATION_TIME = "18:00"

BASE_LATITUDE = 33.5731
BASE_LONGITUDE = -7.5898

days_in_english = [
    "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday"
]

simulation_day = days_in_english[datetime.now().weekday()]


# ==================================================
# 2. CREATION DU DEPOT ET DE LA VILLE
# ==================================================

depot = Depot(
    depot_id="DEPOT_01",
    name="Depot principal",
    location="Depot central",
    latitude=BASE_LATITUDE,
    longitude=BASE_LONGITUDE
)

city = City("Smart City")
city.set_depot(depot)


# ==================================================
# 3. CREATION DES QUARTIERS
# ==================================================

districts = []

for i in range(1, 5):

    district = District(
        district_id=f"D{i:02d}",
        name=f"District {i}"
    )

    districts.append(district)
    city.add_district(district)


# ==================================================
# 4. CREATION DES 20 POUBELLES
# ==================================================

waste_types = [
    "plastic", "paper", "glass",
    "organic", "metal", "general"
]

for i in range(1, 21):

    bin_id = f"B{i:03d}"

    district_index = (i - 1) // 5
    position_in_district = (i - 1) % 5

    district = districts[district_index]

    location = (
        f"Wokwi_Sensor_{i}"
        if i <= 3
        else f"Location_{i}"
    )

    latitude = (
        BASE_LATITUDE
        + 0.001 * (district_index + 1)
        + 0.0002 * position_in_district
    )

    longitude = (
        BASE_LONGITUDE
        - 0.001 * (district_index + 1)
        + 0.0002 * position_in_district
    )

    bin_object = Bin(
        bin_id=bin_id,
        location=location,
        capacity=1000,
        waste_type=waste_types[(i - 1) % len(waste_types)],
        zone=district.name,
        latitude=latitude,
        longitude=longitude
    )

    city.add_bin(bin_object)
    district.add_bin(bin_object)


# ==================================================
# 5. CREATION DES 4 CAMIONS
# ==================================================

truck_configurations = [
    ("T001", 3000),
    ("T002", 4000),
    ("T003", 5000),
    ("T004", 3500)
]

for truck_id, capacity in truck_configurations:

    truck = Truck(
        truck_id=truck_id,
        location="Depot",
        capacity=capacity,
        latitude=depot.latitude,
        longitude=depot.longitude
    )

    city.add_truck(truck)


# ==================================================
# 6. CREATION DE LA BASE DE CONNAISSANCES
# ==================================================

knowledge_base = KnowledgeBase()


# ==================================================
# 7. CREATION DES BINAGENTS
# ==================================================

bin_agents = [
    BinAgent(bin_object)
    for bin_object in city.bins
]


# ==================================================
# 8. CONFIGURATION DES NIVEAUX DE REMPLISSAGE
# ==================================================

test_fill_levels = {
    "B001": 90,
    "B011": 85,
    "B012": 95,
    "B016": 90
}

for agent in bin_agents:

    if agent.bin.bin_id in test_fill_levels:

        agent.bin.fill_level = test_fill_levels[
            agent.bin.bin_id
        ]


# ==================================================
# 9. CREATION DES TRUCKAGENTS
# ==================================================

truck_agents = [
    TruckAgent(
        truck=truck,
        knowledge_base=knowledge_base,
        current_day=simulation_day,
        simulation_time=SIMULATION_TIME
    )
    for truck in city.trucks
]


# ==================================================
# 10. CREATION DES AGENTS DE SUPERVISION
# ==================================================

city_agent = CityAgent(
    city=city,
    bin_agents=bin_agents,
    truck_agents=truck_agents,
    knowledge_base=knowledge_base
)

depot_agent = DepotAgent(
    depot=depot,
    truck_agents=truck_agents
)


# ==================================================
# 11. CREATION DU MODELE MESA
# ==================================================

model = WasteCollectionModel(
    city=city,
    bin_agents=bin_agents,
    truck_agents=truck_agents,
    city_agent=city_agent,
    depot_agent=depot_agent
)


# ==================================================
# 12. VERIFICATION INITIALE
# ==================================================

print("\n==========================================")
print("       TEST D'INTEGRATION MESA")
print("==========================================")

print("\n--- Configuration ---")
print("Ville :", city.name)
print("Jour :", simulation_day)
print("Heure :", SIMULATION_TIME)
print("Quartiers :", len(city.districts))
print("Poubelles :", len(bin_agents))
print("Camions :", len(truck_agents))

print("\n--- Agents Mesa ---")
print("BinAgentAdapter :", len(model.bin_adapters))
print("TruckAgentAdapter :", len(model.truck_adapters))
print("CityAgentAdapter : 1")
print("DepotAgentAdapter : 1")
print("Total Mesa :", len(model.agents))

print("\n--- Niveaux de remplissage initiaux ---")

for bin_id, fill_level in test_fill_levels.items():
    print(f"{bin_id} : {fill_level}%")


# ==================================================
# 13. EXECUTION D'UNE ETAPE MESA
# ==================================================

print("\n--- Execution d'une etape Mesa ---")

model.step()


# ==================================================
# 14. RESULTATS DES BINAGENTS
# ==================================================

print("\n--- Decisions des BinAgents ---")

for agent in bin_agents:

    if agent.collection_requested:

        print(
            f"{agent.bin.bin_id} | "
            f"{agent.bin.zone} | "
            f"{agent.bin.fill_level}% | "
            "Collecte demandee"
        )


# ==================================================
# 15. RESULTATS DES TRUCKAGENTS
# ==================================================

print("\n--- Classement des TruckAgents ---")

for adapter in model.truck_adapters:

    truck_id = adapter.business_agent.truck.truck_id

    print(f"\nCamion : {truck_id}")

    if not adapter.ranked_requests:

        print("Aucune demande realisable.")
        continue

    for rank, bin_agent in enumerate(
        adapter.ranked_requests,
        start=1
    ):

        print(
            f"{rank}. {bin_agent.bin.bin_id} | "
            f"Remplissage : "
            f"{bin_agent.bin.fill_level}%"
        )


# ==================================================
# 16. SUPERVISION DU CITYAGENT
# ==================================================

print("\n--- Supervision du CityAgent ---")

city_status = city_agent.get_status()

print(city_status)


# ==================================================
# 17. SUPERVISION DU DEPOTAGENT
# ==================================================

print("\n--- Supervision du DepotAgent ---")

depot_status = depot_agent.get_status()

print(depot_status)


# ==================================================
# 18. STATUT FINAL DU MODELE
# ==================================================

print("\n--- Statut final du modele Mesa ---")

print(model.get_simulation_status())

print("\n==========================================")
print("       TEST MESA TERMINE")
print("==========================================")

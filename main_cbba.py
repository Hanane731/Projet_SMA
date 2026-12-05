
from datetime import datetime
import time

from models.city import City
from models.bin import Bin
from models.district import District
from models.truck import Truck
from models.depot import Depot

from mqtt.mqtt_client import (
    start_mqtt,
    publish_virtual_levels,
    publish_bin_alert,
    get_received_alerts,
    publish_cbba_state,
    get_received_cbba_states,
    publish_truck_route
)

from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from agents.city_agent import CityAgent
from agents.depot_agent import DepotAgent

from knowledge.knowledge_base import KnowledgeBase

from simulation.bin_simulator import (
    initialize_virtual_bins,
    update_virtual_bins
)

from simulation.waste_collection_model import WasteCollectionModel
from simulation.cbba_consensus import CBBAConsensus


# ==================================================
# 1. CONFIGURATION
# ==================================================

SIMULATION_TIME = "08:00"

BASE_LATITUDE = 33.5731
BASE_LONGITUDE = -7.5898

CBBA_MAX_ITERATIONS = 20

SIMULATION_INTERVAL = 5
MISSION_INTERVAL = 5.0


# ==================================================
# 2. CREATION DU DEPOT
# ==================================================

depot = Depot(
    depot_id="DEPOT_01",
    name="Depot principal",
    location="Depot central",
    latitude=BASE_LATITUDE,
    longitude=BASE_LONGITUDE
)


# ==================================================
# 3. CREATION DE LA VILLE
# ==================================================

city = City("Smart City")
city.set_depot(depot)


# ==================================================
# 4. CREATION DES QUARTIERS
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
# 5. TYPES DE DECHETS
# ==================================================

waste_types = [
    "plastic",
    "paper",
    "glass",
    "organic",
    "metal",
    "general"
]


# ==================================================
# 6. CREATION DES 20 POUBELLES
# ==================================================

for i in range(1, 21):

    bin_id = f"B{i:03d}"

    district_index = (i - 1) // 5
    position_in_district = (i - 1) % 5

    district = districts[district_index]

    if i <= 3:
        location = f"Wokwi_Sensor_{i}"
    else:
        location = f"Location_{i}"

    waste_type = waste_types[
        (i - 1) % len(waste_types)
    ]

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
        waste_type=waste_type,
        zone=district.name,
        latitude=latitude,
        longitude=longitude
    )

    city.add_bin(bin_object)
    district.add_bin(bin_object)


# ==================================================
# 7. CREATION DES BINAGENTS
# ==================================================

bin_agents = []

for bin_object in city.bins:

    agent = BinAgent(bin_object)
    bin_agents.append(agent)

print(f"\nNombre de BinAgents : {len(bin_agents)}")


# ==================================================
# 8. CREATION DES CAMIONS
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
# 9. BASE DE CONNAISSANCES
# ==================================================

knowledge_base = KnowledgeBase()

days_in_english = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday"
]

simulation_day = days_in_english[
    datetime.now().weekday()
]

print("\n--- Base de connaissances ---")
print("Base de connaissances chargee.")
print(f"Jour de simulation : {simulation_day}")
print(f"Heure de simulation : {SIMULATION_TIME}")


# ==================================================
# 10. CREATION DES TRUCKAGENTS
# ==================================================

truck_agents = []

for truck in city.trucks:

    agent = TruckAgent(
        truck,
        knowledge_base=knowledge_base,
        current_day=simulation_day,
        simulation_time=SIMULATION_TIME
    )

    truck_agents.append(agent)

print(f"Nombre de camions : {len(city.trucks)}")
print(f"Nombre de TruckAgents : {len(truck_agents)}")


# ==================================================
# 11. AGENTS DE SUPERVISION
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

print("\n--- Agents de supervision ---")
print(f"CityAgent : {city_agent.agent_id}")
print(f"DepotAgent : {depot_agent.agent_id}")


# ==================================================
# 12. MODELE MESA
# ==================================================

model = WasteCollectionModel(
    city=city,
    bin_agents=bin_agents,
    truck_agents=truck_agents,
    city_agent=city_agent,
    depot_agent=depot_agent
)

print("\n--- Modele Mesa ---")
print("Modele cree avec succes.")

print("BinAgentAdapter :", len(model.bin_adapters))
print("TruckAgentAdapter :", len(model.truck_adapters))
print("Total agents Mesa :", len(model.agents))


# ==================================================
# 13. INITIALISATION DU CONSENSUS CBBA
# ==================================================

cbba_consensus = CBBAConsensus(
    truck_agents=truck_agents,
    max_iterations=CBBA_MAX_ITERATIONS
)

# Initialisation une seule fois.
# Les nouvelles demandes seront ajoutees ensuite
# sans reinitialiser les missions existantes.

cbba_consensus.initialize(bin_agents)

print("\n--- Algorithme CBBA ---")
print("Nombre de TruckAgents :", len(truck_agents))
print("Nombre maximal d'iterations :", CBBA_MAX_ITERATIONS)
print("Mode : consensus asynchrone")


# ==================================================
# 14. PUBLICATION DES ETATS CBBA
# ==================================================

def publish_all_cbba_states(mqtt_connection):

    for agent in truck_agents:

        state = agent.get_cbba_state()

        publish_cbba_state(
            mqtt_connection,
            agent.truck.truck_id,
            state
        )
# ==================================================
# 15. TRAITEMENT DES MESSAGES CBBA
# ==================================================

def process_cbba_messages(mqtt_connection):

    received_messages = get_received_cbba_states(
        mqtt_connection
    )

    if not received_messages:
        return False

    result = cbba_consensus.process_received_states(
        received_messages
    )

    if result["changed"]:

        print("\n--- Mise a jour du consensus CBBA ---")

        print(
            "Camions connus :",
            sorted(result["received_trucks"])
        )

        print(
            "Iteration locale :",
            cbba_consensus.current_iteration
        )

        # Les camions doivent publier leurs nouveaux etats.
        return True

    return False


# ==================================================
# 16. PUBLICATION DES ROUTES
# ==================================================

last_published_routes = {}


def publish_updated_routes(mqtt_connection):

    assignments = cbba_consensus.get_final_assignments()

    for truck_id, bin_ids in assignments.items():

        current_route = tuple(bin_ids)

        previous_route = last_published_routes.get(
            truck_id
        )

        if current_route == previous_route:
            continue

        # Publier aussi une liste vide permet d'effacer
        # une ancienne route conservee par MQTT.
        publish_truck_route(
            mqtt_connection,
            truck_id,
            bin_ids
        )

        last_published_routes[truck_id] = current_route

        print(
            f"Route MQTT mise a jour : {truck_id} -> {bin_ids}"
        )


# ==================================================
# 17. DETECTION DES NOUVELLES DEMANDES
# ==================================================

known_active_bin_ids = set()


def add_new_collection_requests():

    global known_active_bin_ids

    active_bin_ids = {
        agent.bin.bin_id
        for agent in bin_agents
        if agent.collection_requested
    }

    # Les demandes qui viennent d'apparaitre.
    new_bin_ids = active_bin_ids - known_active_bin_ids

    # Retirer les demandes qui ne sont plus actives
    # pour permettre une future nouvelle demande.
    known_active_bin_ids.intersection_update(active_bin_ids)

    if not new_bin_ids:
        return False

    print("\n==========================================")
    print("       NOUVELLES DEMANDES DE COLLECTE")
    print("==========================================")

    print("Nouveaux bacs :", sorted(new_bin_ids))

    # Ajouter les demandes sans reinitialiser les missions.
    added_tasks = cbba_consensus.add_new_tasks(bin_agents)

    known_active_bin_ids.update(new_bin_ids)

    for truck_id, tasks in added_tasks.items():

        if tasks:
            print(f"{truck_id} : nouvelles propositions {tasks}")

    return True


# ==================================================
# 18. AVANCEMENT DES MISSIONS DES CAMIONS
# ==================================================

def advance_truck_missions():

    for agent in truck_agents:

        previous_completed_count = agent.mission_completed_count
        previous_target = agent.current_target_bin_id

        # Le camion continue sa mission actuelle.
        # Il peut egalement commencer une nouvelle mission
        # si son etat local le permet.
        agent.advance_mission(
            delta_seconds=MISSION_INTERVAL
        )

        # Detecter la fin d'une collecte.
        if (
            agent.mission_completed_count
            > previous_completed_count
            and previous_target is not None
        ):

            print("\n--- Collecte terminee ---")

            print(
                f"Camion : {agent.truck.truck_id}"
            )

            print(
                f"Bac collecte : {previous_target}"
            )

            # Supprimer cette ancienne tache des etats
            # de tous les camions.
            cbba_consensus.release_completed_task(
                previous_target
            )

            known_active_bin_ids.discard(
                previous_target
            )


# ==================================================
# 19. AFFICHAGE DES ETATS DES CAMIONS
# ==================================================

def display_truck_states():

    print("\n--- Etat des TruckAgents ---")

    for agent in truck_agents:

        summary = agent.get_cbba_summary()

        print(
            f"\n{summary['truck_id']} | "
            f"Bundle : {summary['bundle']} | "
            f"Path : {summary['path']} | "
            f"Charge planifiee : "
            f"{summary['planned_load_l']:.1f} L"
        )

        print(
            f"Mission : {agent.mission_status} | "
            f"Cible : {agent.current_target_bin_id} | "
            f"Collectes terminees : "
            f"{agent.mission_completed_count}"
        )


# ==================================================
# 20. DEMARRAGE MQTT
# ==================================================

mqtt_connection = start_mqtt(city)


# ==================================================
# 21. INITIALISATION DES NIVEAUX VIRTUELS
# ==================================================

initial_virtual_levels = initialize_virtual_bins(city)

publish_virtual_levels(
    mqtt_connection,
    city,
    initial_virtual_levels
)


# ==================================================
# 22. BOUCLE PRINCIPALE
# ==================================================

try:

    print("\n==========================================")
    print("       SIMULATION CBBA DEMARREE")
    print("==========================================")

    print(
        f"Cycle de simulation : {SIMULATION_INTERVAL} secondes."
    )

    while True:

        time.sleep(SIMULATION_INTERVAL)

        # ------------------------------------------
        # A. EVOLUTION DES POUBELLES VIRTUELLES
        # ------------------------------------------

        virtual_levels = update_virtual_bins(city)

        publish_virtual_levels(
            mqtt_connection,
            city,
            virtual_levels
        )

        # ------------------------------------------
        # B. RECEPTION DES ALERTES MQTT
        # ------------------------------------------

        received_alerts = get_received_alerts(
            mqtt_connection
        )

        if received_alerts:

            print("\n--- Alertes MQTT reçues ---")

            for alert in received_alerts:

                bin_id = alert["bin_id"]

                matching_agents = [
                    agent
                    for agent in bin_agents
                    if agent.bin.bin_id == bin_id
                ]

                if not matching_agents:
                    print(f"Poubelle inconnue : {bin_id}")
                    continue

                bin_agent = matching_agents[0]

                if not bin_agent.collection_requested:
                    print(
                        f"Demande inactive pour {bin_id}."
                    )
                    continue

                city_agent.receive_alert(alert)

                for truck_agent in truck_agents:
                    truck_agent.receive_alert(alert)

                print(
                    f"{bin_id} : alerte transmise aux agents."
                )

        # ------------------------------------------
        # C. CYCLE MESA
        # ------------------------------------------

        print("\n==========================================")
        print(
            f"       ETAPE MESA : {model.current_step + 1}"
        )
        print("==========================================")

        model.step()

        # ------------------------------------------
        # D. PUBLICATION DES ALERTES DES BINAGENTS
        # ------------------------------------------

        for bin_agent in bin_agents:

            if bin_agent.alert_pending:

                publish_bin_alert(
                    mqtt_connection,
                    city,
                    bin_agent
                )

        # ------------------------------------------
        # E. DEMANDES ACTIVES
        # ------------------------------------------

        active_bin_ids = sorted(
            agent.bin.bin_id
            for agent in bin_agents
            if agent.collection_requested
        )

        print("\n--- Demandes de collecte actives ---")

        if active_bin_ids:
            print(active_bin_ids)
        else:
            print("Aucune demande de collecte.")

        # ------------------------------------------
        # F. AJOUT DES NOUVELLES TACHES AU CBBA
        # ------------------------------------------

        new_tasks_added = add_new_collection_requests()

        # ------------------------------------------
        # G. RECEPTION ET TRAITEMENT DU CONSENSUS
        # ------------------------------------------

        consensus_changed = process_cbba_messages(
            mqtt_connection
        )

        # ------------------------------------------
        # H. PUBLICATION DES ETATS CBBA
        # ------------------------------------------

        # Publication reguliere pour permettre aux camions
        # de connaitre les derniers etats des autres.
        publish_all_cbba_states(mqtt_connection)

        # ------------------------------------------
        # I. AVANCEMENT DES MISSIONS
        # ------------------------------------------

        advance_truck_missions()

        # ------------------------------------------
        # J. PUBLICATION DES ROUTES MODIFIEES
        # ------------------------------------------

        publish_updated_routes(mqtt_connection)

        # ------------------------------------------
        # K. AFFICHAGE DES RESULTATS
        # ------------------------------------------

        display_truck_states()

        # ------------------------------------------
        # L. RESUME DU CONSENSUS
        # ------------------------------------------

        print("\n--- Resume CBBA ---")
        print(cbba_consensus.get_summary())

        # ------------------------------------------
        # M. ETAT DU MODELE MESA
        # ------------------------------------------

        print("\n--- Etat du modele Mesa ---")
        print(model.get_simulation_status())


except KeyboardInterrupt:

    print("\nArret de la simulation...")


finally:

    mqtt_connection.loop_stop()
    mqtt_connection.disconnect()

    print("Simulation CBBA arretee proprement.")


from datetime import datetime
import time

from models.city import City
from models.bin import Bin
from models.district import District
from models.truck import Truck
from models.depot import Depot

from mqtt.mqtt_client import (
    start_mqtt,
    stop_mqtt,
    publish_virtual_levels,
    publish_bin_alert,
    get_received_alerts,
    publish_truck_position,
    get_received_truck_positions,
    publish_truck_bid,
    get_received_truck_bids,
    publish_truck_route,
    get_received_truck_routes,
    get_received_agent_statuses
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


# ==================================================
# 1. CONFIGURATION DE LA SIMULATION
# ==================================================

SIMULATION_TIME = "08:00"

BASE_LATITUDE = 33.5731
BASE_LONGITUDE = -7.5898

depot = Depot(
    depot_id="DEPOT_01",
    name="Depot principal",
    location="Depot central",
    latitude=BASE_LATITUDE,
    longitude=BASE_LONGITUDE
)


# ==================================================
# 2. CREATION DE LA VILLE
# ==================================================

city = City("Smart City")
city.set_depot(depot)


# ==================================================
# 3. CREATION DES 4 QUARTIERS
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
# 4. CONFIGURATION DES TYPES DE DECHETS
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
# 5. CREATION DES 20 POUBELLES AVEC GPS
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

    zone = district.name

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
        zone=zone,
        latitude=latitude,
        longitude=longitude
    )

    city.add_bin(bin_object)
    district.add_bin(bin_object)


# ==================================================
# 6. CREATION DES BINAGENTS
# ==================================================

bin_agents = []

for bin_object in city.bins:

    agent = BinAgent(bin_object)
    bin_agents.append(agent)

print(f"\nNombre de BinAgents : {len(bin_agents)}")


# ==================================================
# 7. CREATION DES 4 CAMIONS AVEC GPS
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
# 8. CHARGEMENT DE LA BASE DE CONNAISSANCES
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
# 9. CREATION DES TRUCKAGENTS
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
# 10. CREATION DU CITYAGENT ET DU DEPOTAGENT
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
# 11. CREATION DU MODELE MESA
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
print("CityAgentAdapter : 1")
print("DepotAgentAdapter : 1")
print("Total agents Mesa :", len(model.agents))


# ==================================================
# 12. AFFICHAGE DES INFORMATIONS DE LA VILLE
# ==================================================

print(f"\nVille : {city.name}")
print(f"Nombre total de poubelles : {len(city.bins)}")
print(f"Nombre de quartiers : {len(city.districts)}")

print(
    f"Depot : {depot.name} | "
    f"GPS : ({depot.latitude}, {depot.longitude})"
)


# ==================================================
# 13. AFFICHAGE DES QUARTIERS
# ==================================================

print("\n--- Organisation des quartiers ---")

for district in city.districts:

    print(f"\n{district.district_id} - {district.name}")

    for bin_object in district.get_bins():
        print(f"  - {bin_object.bin_id}")


# ==================================================
# 14. AFFICHAGE DES POUBELLES
# ==================================================

print("\n--- Liste des poubelles ---")

for bin_object in city.bins:

    if bin_object.bin_id in ["B001", "B002", "B003"]:
        source = "Wokwi (MQTT)"
    else:
        source = "Simulation Python"

    print(
        f"{bin_object.bin_id} | "
        f"{bin_object.waste_type} | "
        f"{bin_object.zone} | "
        f"GPS : ({bin_object.latitude:.6f}, "
        f"{bin_object.longitude:.6f}) | "
        f"{source}"
    )


# ==================================================
# 15. AFFICHAGE DES CAMIONS
# ==================================================

print("\n--- Liste des camions ---")

for truck in city.trucks:

    print(
        f"{truck.truck_id} | "
        f"Capacite : {truck.capacity} L | "
        f"Charge : {truck.current_load} L | "
        f"GPS : ({truck.latitude:.6f}, "
        f"{truck.longitude:.6f})"
    )


# ==================================================
# 16. DEMARRAGE DE LA COMMUNICATION MQTT
# ==================================================

mqtt_connection = start_mqtt(city)


# ==================================================
# 17. INITIALISATION DES POUBELLES VIRTUELLES VIA MQTT
# ==================================================

initial_virtual_levels = initialize_virtual_bins(city)

publish_virtual_levels(
    mqtt_connection,
    city,
    initial_virtual_levels
)


# ==================================================
# 18. PUBLICATION INITIALE DES POSITIONS DES CAMIONS
# ==================================================

print("\n--- Publication initiale des positions des camions ---")

for truck in city.trucks:

    publish_truck_position(
        mqtt_connection,
        truck
    )

    print(
        f"{truck.truck_id} : position publiee "
        f"({truck.latitude:.6f}, {truck.longitude:.6f})"
    )


# ==================================================
# 19. DONNEES POUR L'ATTRIBUTION DES TACHES
# ==================================================

# Derniere offre recue pour chaque paire bac/camion.
pending_bids = {}

# Bac deja attribue : bin_id -> truck_id.
assigned_bin_to_truck = {}

# Charge planifiee par camion.
# Elle est distincte de current_load :
# une attribution ne signifie pas que le camion
# a deja collecte les dechets.
planned_load_by_truck = {
    agent.truck.truck_id: 0.0
    for agent in truck_agents
}

# Liste des bacs prevus dans chaque tournee.
assigned_routes = {
    agent.truck.truck_id: []
    for agent in truck_agents
}


# ==================================================
# 20. FONCTION D'ATTRIBUTION DES DEMANDES
# ==================================================

def allocate_collection_requests(
    received_bids,
    bin_agents,
    truck_agents,
    mqtt_connection
):
    """
    Compare les offres et attribue chaque bac
    a un seul camion.

    Cette premiere version utilise une attribution
    centralisee basee sur les offres MQTT.

    Elle ne constitue pas encore l'algorithme CBBA.
    """

    global pending_bids
    global assigned_bin_to_truck
    global planned_load_by_truck
    global assigned_routes

    # ----------------------------------------------
    # 1. ENREGISTRER LES NOUVELLES OFFRES
    # ----------------------------------------------

    active_bin_ids = {
        agent.bin.bin_id
        for agent in bin_agents
        if agent.collection_requested
    }

    for bid in received_bids:

        bin_id = bid.get("bin_id")
        truck_id = bid.get("truck_id")

        if bin_id not in active_bin_ids:
            continue

        if truck_id not in planned_load_by_truck:
            continue

        try:
            utility = float(bid["value"])
            volume = float(bid["estimated_volume_l"])
            distance = float(bid["distance_km"])
        except (KeyError, TypeError, ValueError):
            print(
                f"Offre ignoree : donnees invalides "
                f"pour {truck_id} / {bin_id}"
            )
            continue

        if volume <= 0:
            continue

        pending_bids[(bin_id, truck_id)] = {
            "bin_id": bin_id,
            "truck_id": truck_id,
            "utility": utility,
            "volume": volume,
            "distance": distance
        }

    # ----------------------------------------------
    # 2. IDENTIFIER LES BACS NON ENCORE ATTRIBUES
    # ----------------------------------------------

    pending_bin_ids = [
        bin_id
        for bin_id in active_bin_ids
        if bin_id not in assigned_bin_to_truck
    ]

    if not pending_bin_ids:
        return

    # ----------------------------------------------
    # 3. PREPARER LES CAMIONS DISPONIBLES
    # ----------------------------------------------

    trucks_by_id = {
        agent.truck.truck_id: agent.truck
        for agent in truck_agents
    }

    available_truck_ids = [
        truck_id
        for truck_id, truck in trucks_by_id.items()
        if truck.available
    ]

    if not available_truck_ids:
        print(
            "\nAttribution impossible : "
            "aucun camion disponible."
        )
        return

    new_assignments = []

    # ----------------------------------------------
    # 4. CLASSER LES BACS PAR MEILLEURE OFFRE
    # ----------------------------------------------

    def best_utility_for_bin(bin_id):

        utilities = [
            pending_bids[(bin_id, truck_id)]["utility"]
            for truck_id in available_truck_ids
            if (bin_id, truck_id) in pending_bids
        ]

        if not utilities:
            return float("-inf")

        return max(utilities)

    pending_bin_ids.sort(
        key=best_utility_for_bin,
        reverse=True
    )

    # ----------------------------------------------
    # 5. ATTRIBUER CHAQUE BAC
    # ----------------------------------------------

    for bin_id in pending_bin_ids:

        candidates = []

        for truck_id in available_truck_ids:

            bid_key = (bin_id, truck_id)

            if bid_key not in pending_bids:
                continue

            bid = pending_bids[bid_key]
            truck = trucks_by_id[truck_id]

            remaining_capacity = (
                truck.remaining_capacity()
                - planned_load_by_truck[truck_id]
            )

            if bid["volume"] > remaining_capacity:
                continue

            # Ratio d'utilisation prevu du camion
            projected_load = (
                truck.current_load
                + planned_load_by_truck[truck_id]
            )

            projected_ratio = (
                projected_load / truck.capacity
                if truck.capacity > 0
                else 1.0
            )

            candidates.append({
                "truck_id": truck_id,
                "utility": bid["utility"],
                "volume": bid["volume"],
                "distance": bid["distance"],
                "projected_ratio": projected_ratio
            })

        if not candidates:

            print(
                f"\nAucun camion ne peut prendre en charge "
                f"{bin_id} avec sa capacite restante."
            )

            continue

        # Priorite :
        # 1. Utilite la plus elevee.
        # 2. Taux de charge prevu le plus faible.
        # 3. Identifiant du camion pour departager.
        candidates.sort(
            key=lambda candidate: (
                -candidate["utility"],
                candidate["projected_ratio"],
                candidate["truck_id"]
            )
        )

        selected = candidates[0]

        truck_id = selected["truck_id"]
        volume = selected["volume"]

        assigned_bin_to_truck[bin_id] = truck_id

        planned_load_by_truck[truck_id] += volume

        assigned_routes[truck_id].append(bin_id)

        new_assignments.append({
            "bin_id": bin_id,
            "truck_id": truck_id,
            "utility": selected["utility"],
            "volume": volume,
            "distance": selected["distance"]
        })

    # ----------------------------------------------
    # 6. PUBLIER LES NOUVELLES TOURNEES VIA MQTT
    # ----------------------------------------------

    if not new_assignments:
        return

    print("\n==========================================")
    print("       ATTRIBUTION DES DEMANDES")
    print("==========================================")

    for assignment in new_assignments:

        print(
            f"{assignment['bin_id']} -> "
            f"{assignment['truck_id']} | "
            f"Utilite : {assignment['utility']:.3f} | "
            f"Volume : {assignment['volume']:.1f} L | "
            f"Distance : {assignment['distance']:.3f} km"
        )

    print("\n--- Publication des tournees MQTT ---")

    # Publier la tournee de chaque camion.
    # Les listes vides permettent aussi de signaler
    # qu'un camion n'a actuellement aucun bac attribue.

    for truck_id in assigned_routes:

        route = assigned_routes[truck_id]

        publish_truck_route(
            mqtt_connection,
            truck_id,
            route
        )

        if route:
            print(
                f"{truck_id} : "
                f"{' -> '.join(route)}"
            )
        else:
            print(f"{truck_id} : aucune collecte attribuee")

    print("\n--- Capacites planifiees ---")

    for truck_id, truck in trucks_by_id.items():

        planned_load = planned_load_by_truck[truck_id]

        remaining = (
            truck.remaining_capacity() - planned_load
        )

        print(
            f"{truck_id} | "
            f"Charge actuelle : {truck.current_load:.1f} L | "
            f"Charge planifiee : {planned_load:.1f} L | "
            f"Capacite restante apres attribution : "
            f"{remaining:.1f} L"
        )

    print(
        f"\nNombre de bacs attribues : "
        f"{len(assigned_bin_to_truck)}"
    )


# ==================================================
# 21. SIMULATION AVEC MESA
# ==================================================

try:

    print(
        "\nSimulation demarree avec Mesa : "
        "evolution toutes les 5 secondes."
    )

    while True:

        time.sleep(5)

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
        # B. RECUPERATION DES POSITIONS MQTT
        # ------------------------------------------

        received_positions = get_received_truck_positions(
            mqtt_connection
        )

        if received_positions:

            print("\n--- Positions des camions recues via MQTT ---")

            for position in received_positions:

                print(
                    f"{position['truck_id']} | "
                    f"Latitude : {position['latitude']:.6f} | "
                    f"Longitude : {position['longitude']:.6f}"
                )

        # ------------------------------------------
        # C. RECUPERATION DES STATUTS DES AGENTS MQTT
        # ------------------------------------------

        received_statuses = get_received_agent_statuses(
            mqtt_connection
        )

        if received_statuses:

            print("\n--- Statuts des agents recus via MQTT ---")

            for status in received_statuses:

                sender_id = status.get(
                    "sender_id",
                    status.get("agent_id", "Inconnu")
                )

                status_value = status.get(
                    "value",
                    status.get("status", "Inconnu")
                )

                retained = status.get("retained", False)

                print(
                    f"Agent : {sender_id} | "
                    f"Statut : {status_value} | "
                    f"Retained : {retained}"
                )

        # ------------------------------------------
        # D. RECUPERATION DES ROUTES MQTT
        # ------------------------------------------

        received_routes = get_received_truck_routes(
            mqtt_connection
        )

        if received_routes:

            print("\n--- Routes des camions recues via MQTT ---")

            for route in received_routes:

                truck_id = route.get(
                    "truck_id",
                    route.get("sender_id", "Inconnu")
                )

                bin_ids = route.get(
                    "bin_ids",
                    route.get("value", [])
                )

                retained = route.get("retained", False)

                if isinstance(bin_ids, list):
                    route_description = " -> ".join(
                        str(bin_id) for bin_id in bin_ids
                    )
                else:
                    route_description = str(bin_ids)

                print(
                    f"Camion : {truck_id} | "
                    f"Route : {route_description} | "
                    f"Retained : {retained}"
                )

        # ------------------------------------------
        # E. RECUPERATION DES OFFRES MQTT
        # ------------------------------------------

        received_bids = get_received_truck_bids(
            mqtt_connection
        )

        if received_bids:

            print("\n--- Offres des camions recues via MQTT ---")

            for bid in received_bids:

                print(
                    f"Camion : {bid['truck_id']} | "
                    f"Poubelle : {bid['bin_id']} | "
                    f"Utilite : {bid['value']:.3f} | "
                    f"Distance : {bid['distance_km']:.3f} km | "
                    f"Volume : {bid['estimated_volume_l']:.1f} L"
                )

            # Enregistrer les offres et lancer
            # l'attribution des demandes actives.

            allocate_collection_requests(
                received_bids=received_bids,
                bin_agents=bin_agents,
                truck_agents=truck_agents,
                mqtt_connection=mqtt_connection
            )

        # ------------------------------------------
        # F. RECUPERATION DES ALERTES MQTT
        # ------------------------------------------

        received_alerts = get_received_alerts(
            mqtt_connection
        )

        if received_alerts:

            print("\n--- Transmission des alertes MQTT aux agents ---")

            for alert in received_alerts:

                bin_id = alert["bin_id"]

                matching_bin_agents = [
                    agent for agent in bin_agents
                    if agent.bin.bin_id == bin_id
                ]

                if not matching_bin_agents:

                    print(
                        f"Alerte ignoree : bac inconnu {bin_id}"
                    )

                    continue

                bin_agent = matching_bin_agents[0]

                if not bin_agent.collection_requested:

                    print(
                        f"Alerte ignoree : aucune demande actuelle "
                        f"pour {bin_id}"
                    )

                    continue

                city_agent.receive_alert(alert)

                for truck_agent in truck_agents:
                    truck_agent.receive_alert(alert)

                print(
                    f"{bin_id} : alerte transmise au CityAgent "
                    f"et aux {len(truck_agents)} TruckAgents."
                )

        # ------------------------------------------
        # G. EXECUTION DU CYCLE COMPLET MESA
        # ------------------------------------------

        print("\n==========================================")
        print(
            f"       ETAPE MESA : {model.current_step + 1}"
        )
        print("==========================================")

        model.step()

        # ------------------------------------------
        # H. PUBLICATION DES ALERTES DES BINAGENTS
        # ------------------------------------------

        for bin_agent in bin_agents:

            if bin_agent.alert_pending:

                publish_bin_alert(
                    mqtt_connection,
                    city,
                    bin_agent
                )

        # ------------------------------------------
        # I. PUBLICATION DES POSITIONS DES CAMIONS
        # ------------------------------------------

        print("\n--- Publication des positions des camions ---")

        for truck in city.trucks:

            publish_truck_position(
                mqtt_connection,
                truck
            )

            print(
                f"{truck.truck_id} : position publiee "
                f"({truck.latitude:.6f}, {truck.longitude:.6f})"
            )

        # ------------------------------------------
        # J. DECISIONS DES BINAGENTS
        # ------------------------------------------

        print("\n--- Decisions des BinAgents ---")

        for agent in bin_agents:

            if agent.collection_requested:
                decision = "COLLECTE DEMANDEE"
            else:
                decision = "PAS DE COLLECTE"

            print(
                f"{agent.agent_id} | "
                f"Niveau : {agent.bin.fill_level:.1f}% | "
                f"Decision : {decision}"
            )

        # ------------------------------------------
        # K. SUPERVISION PAR LE CITYAGENT
        # ------------------------------------------

        print("\n--- Supervision par le CityAgent ---")

        city_status = city_agent.get_status()

        print(f"Ville : {city_status['city']}")

        print(
            f"Quartiers : "
            f"{city_status['number_of_districts']}"
        )

        print(
            f"Poubelles : "
            f"{city_status['number_of_bins']}"
        )

        print(
            f"Camions : "
            f"{city_status['number_of_trucks']}"
        )

        print(
            f"Demandes de collecte : "
            f"{city_status['pending_collections']}"
        )

        print(
            f"Camions disponibles : "
            f"{city_status['available_trucks']}"
        )

        print(
            f"Notifications MQTT recues : "
            f"{len(city_agent.received_alerts)}"
        )

        # ------------------------------------------
        # L. SUPERVISION PAR LE DEPOTAGENT
        # ------------------------------------------

        print("\n--- Supervision par le DepotAgent ---")

        depot_status = depot_agent.get_status()

        print(f"Depot : {depot_status['depot_name']}")

        print(
            f"Camions disponibles : "
            f"{depot_status['available_trucks']}"
        )

        print(
            f"Camions indisponibles : "
            f"{depot_status['unavailable_trucks']}"
        )

        # ------------------------------------------
        # M. EVALUATION ET PUBLICATION DES OFFRES
        # ------------------------------------------

        print(
            "\n--- Evaluation des demandes "
            "et publication des offres ---"
        )

        for adapter in model.truck_adapters:

            truck_agent = adapter.business_agent

            requests = truck_agent.perceive(bin_agents)

            print(
                f"\n{truck_agent.agent_id} | "
                f"Capacite restante : "
                f"{truck_agent.truck.remaining_capacity():.1f} L | "
                f"Heure : {truck_agent.simulation_time}"
            )

            print(
                f"  Notifications MQTT recues : "
                f"{len(truck_agent.received_alerts)}"
            )

            if not requests:

                print("Aucune demande de collecte.")
                continue

            # --------------------------------------
            # VERIFICATION DES HORAIRES ET CAPACITES
            # --------------------------------------

            for bin_agent in requests:

                volume = truck_agent.calculate_bin_volume(
                    bin_agent
                )

                possible, reason = (
                    truck_agent.get_request_feasibility(
                        bin_agent
                    )
                )

                print(
                    f"  {bin_agent.bin.bin_id} | "
                    f"Volume : {volume:.1f} L | "
                    f"{reason}"
                )

            # --------------------------------------
            # CLASSEMENT CALCULE PAR L'ADAPTATEUR MESA
            # --------------------------------------

            ranked_requests = adapter.ranked_requests

            print("\n  Classement selon l'utilite :")

            if not ranked_requests:

                print("  Aucune demande realisable.")
                continue

            for rank, bin_agent in enumerate(
                ranked_requests,
                start=1
            ):

                score = truck_agent.calculate_utility(
                    bin_agent
                )

                distance = (
                    truck_agent.calculate_request_distance(
                        bin_agent
                    )
                )

                volume = truck_agent.calculate_bin_volume(
                    bin_agent
                )

                priority_info = (
                    knowledge_base.calculate_bin_priority(
                        bin_id=bin_agent.bin.bin_id,
                        current_day=simulation_day
                    )
                )

                priority = priority_info["priority"]

                print(
                    f"  {rank}. {bin_agent.bin.bin_id} | "
                    f"Remplissage : "
                    f"{bin_agent.bin.fill_level:.1f}% | "
                    f"Priorite : {priority:.1f} | "
                    f"Distance : {distance:.3f} km | "
                    f"Utilite : {score:.3f}"
                )

                # ----------------------------------
                # PUBLICATION MQTT DE L'OFFRE
                # ----------------------------------

                publish_truck_bid(
                    client=mqtt_connection,
                    truck_id=truck_agent.truck.truck_id,
                    bin_id=bin_agent.bin.bin_id,
                    utility=score,
                    distance_km=distance,
                    estimated_volume_l=volume
                )

        # ------------------------------------------
        # N. INFORMATIONS SUR LE MODELE MESA
        # ------------------------------------------

        print("\n--- Etat du modele Mesa ---")
        print(model.get_simulation_status())


except KeyboardInterrupt:

    print("\nArret de la simulation...")

finally:

    # ----------------------------------------------
    # ARRET PROPRE DE LA COMMUNICATION MQTT
    # ----------------------------------------------

    print("\nFermeture de la connexion MQTT...")

    stop_mqtt(mqtt_connection)

    print("Simulation arretee proprement.")

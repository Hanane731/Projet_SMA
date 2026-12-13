
import argparse
import math
import random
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
    get_received_cbba_states,
    get_received_agent_statuses,
    get_received_truck_routes,
    get_received_truck_statuses,
    get_wokwi_last_seen,
    publish_truck_route
)

from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from agents.city_agent import CityAgent
from agents.depot_agent import DepotAgent
from agents.utility_function import UtilityFunction

from knowledge.knowledge_base import KnowledgeBase

from simulation.bin_simulator import (
    initialize_virtual_bins,
    silent_physical_bins,
    update_virtual_bins
)

from simulation.waste_collection_model import WasteCollectionModel
from simulation.cbba_consensus import CBBAConsensus
from mqtt.truck_presence import TruckPresence


# ==================================================
# 1. CONFIGURATION
# ==================================================

SIMULATION_TIME = "08:00"

BASE_LATITUDE = 33.5731
BASE_LONGITUDE = -7.5898

# --- Reproductibilite (point I) ---
# Graine du hasard (niveaux des bacs virtuels) et jour simule fixes.
# Modifiables ici ou en ligne de commande :
#   python main_cbba.py --seed 7 --day Monday --failure T002:30
#   python main_cbba.py --scenario nash   (cbba, egoiste, nash, optimum, fixe)
RANDOM_SEED = 42
# Samedi : jour de marche dans l'ontologie (priorite w_b plus haute).
SIMULATION_DAY = "Saturday"

# --- Echelle de la ville (point H) ---
# Chaque quartier est un groupe de 5 bacs, centre a une distance
# realiste du depot (en km) et dans une direction (degres, 0 = nord).
DISTRICT_LAYOUT = {
    "D01": (3.0, 0),
    "D02": (4.5, 90),
    "D03": (6.0, 180),
    "D04": (8.0, 270),
}
# Rayon du groupe de bacs d'un quartier (km).
DISTRICT_RADIUS_KM = 0.4

# Cout c par km dans U = sum(w f) - c * delta.
# Choix : l'aller-retour vers le quartier le plus loin (2 x 8 km)
# coute 80 % de la plus petite recompense d'un bac
# (w = 1, f = 0,8) : c = 0,8 x 0,8 / 16 = 0,04.
# Ainsi la distance compte (un bac a 80 % pres du depot vaut plus
# qu'un bac a 90 % au bout de la ville) sans rendre un bac seul
# non rentable.
DISTANCE_COST = 0.04


# Scenarios de la section 5.c, montres en direct avec MQTT. Seule la
# regle d'attribution change ; elle vient des Strategy de
# experiments/strategies.py (les memes que pour run_all).
SCENARIOS = ["cbba", "egoiste", "nash", "optimum", "fixe"]


def parse_arguments():
    """Options facultatives de la ligne de commande."""

    parser = argparse.ArgumentParser(
        description="Simulation CBBA de collecte des dechets."
    )
    parser.add_argument("--seed", type=int, default=RANDOM_SEED)
    parser.add_argument("--day", default=SIMULATION_DAY)
    parser.add_argument(
        "--failure",
        default=None,
        help="Panne simulee, par exemple T002:30"
    )
    parser.add_argument(
        "--scenario",
        default="cbba",
        choices=SCENARIOS,
        help="Regle d'attribution des bacs (defaut : cbba)"
    )

    args, _ = parser.parse_known_args()
    return args


ARGS = parse_arguments()
RANDOM_SEED = ARGS.seed
SIMULATION_DAY = ARGS.day
SCENARIO = ARGS.scenario

random.seed(RANDOM_SEED)


def offset_position(distance_km, bearing_deg):
    """Position a distance_km du depot dans la direction donnee."""

    bearing = math.radians(bearing_deg)
    north_km = distance_km * math.cos(bearing)
    east_km = distance_km * math.sin(bearing)

    latitude = BASE_LATITUDE + north_km / 111.32
    longitude = BASE_LONGITUDE + east_km / (
        111.32 * math.cos(math.radians(BASE_LATITUDE))
    )

    return latitude, longitude

CBBA_MAX_ITERATIONS = 20

# Les iterations CBBA tournent dans la meme etape Mesa, jusqu'a la
# convergence ou au delai maximal (fragment alt du diagramme de
# sequence). Chaque iteration passe par le broker MQTT.
# Chaque camion annonce sa convergence au tour suivant : on
# prevoit donc quelques tours de plus que la limite d'iterations.
CBBA_MAX_ROUNDS_PER_STEP = CBBA_MAX_ITERATIONS + 3
# Attente maximale des etats des camions pour une iteration.
CBBA_ROUND_TIMEOUT_S = 5.0

# Panne simulee (question 2). None = pas de panne.
# Exemple : ("T002", 30) : a partir de l'etape Mesa 30, des que
# T002 a une tournee confirmee, sa connexion MQTT est coupee
# (panne en cours de tournee). Le broker publie alors son LWT
# "offline", et les autres camions reprennent ses bacs.
SIMULATED_FAILURE = None

if ARGS.failure:
    _failed_truck, _failure_step = ARGS.failure.split(":")
    SIMULATED_FAILURE = (_failed_truck, int(_failure_step))
# Attente maximale du LWT apres la panne simulee.
LWT_WAIT_S = 5.0

SIMULATION_INTERVAL = 5
# Horloge simulee : minutes simulees ajoutees a chaque cycle.
SIM_MINUTES_PER_STEP = 10

# Le deplacement des camions utilise la meme duree simulee.
MISSION_INTERVAL = SIM_MINUTES_PER_STEP * 60.0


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

    # Centre du quartier, puis 5 bacs repartis en cercle autour.
    center_distance, center_bearing = DISTRICT_LAYOUT[
        district.district_id
    ]
    center_lat, center_lon = offset_position(
        center_distance,
        center_bearing
    )

    angle = math.radians(72 * position_in_district)
    north_km = DISTRICT_RADIUS_KM * math.cos(angle)
    east_km = DISTRICT_RADIUS_KM * math.sin(angle)

    latitude = center_lat + north_km / 111.32
    longitude = center_lon + east_km / (
        111.32 * math.cos(math.radians(BASE_LATITUDE))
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

if SIMULATION_DAY not in days_in_english:
    raise ValueError(f"Jour invalide : {SIMULATION_DAY}")

simulation_day = SIMULATION_DAY

print("\n--- Base de connaissances ---")
print("Base de connaissances chargee.")
print(f"Jour de simulation : {simulation_day}")
print(f"Heure de simulation : {SIMULATION_TIME}")
print(f"Graine aleatoire : {RANDOM_SEED}")
print(f"Cout par km (c) : {DISTANCE_COST}")


# ==================================================
# 10. CREATION DES TRUCKAGENTS
# ==================================================

truck_agents = []

for truck in city.trucks:

    agent = TruckAgent(
        truck,
        knowledge_base=knowledge_base,
        utility_function=UtilityFunction(
            distance_cost=DISTANCE_COST
        ),
        current_day=simulation_day,
        simulation_time=SIMULATION_TIME
    )

    truck_agents.append(agent)

print(f"Nombre de camions : {len(city.trucks)}")
print(f"Nombre de TruckAgents : {len(truck_agents)}")


# ==================================================
# 10b. HORLOGE SIMULEE
# ==================================================

_start_hour, _start_minute = map(int, SIMULATION_TIME.split(":"))
simulation_minutes = _start_hour * 60 + _start_minute


def format_sim_time(total_minutes):

    minutes_of_day = int(total_minutes) % (24 * 60)

    return (
        f"{minutes_of_day // 60:02d}:"
        f"{minutes_of_day % 60:02d}"
    )


def advance_simulation_clock():
    """Avance l'horloge et la communique aux TruckAgents."""

    global simulation_minutes

    simulation_minutes += SIM_MINUTES_PER_STEP

    current_time = format_sim_time(simulation_minutes)

    for agent in truck_agents:
        agent.simulation_time = current_time

    return current_time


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

# Consensus distribue (point D) : chaque camion prepare lui-meme
# son premier bundle et connait la liste de ses collegues. Ensuite,
# il echange son etat avec eux sur MQTT, fusionne les etats recus
# et decide seul de la convergence. Il n'y a pas de planificateur
# central.

truck_ids = [agent.truck.truck_id for agent in truck_agents]

if SCENARIO == "cbba":

    print("\n========== INITIALISATION CBBA ==========")

    for agent in truck_agents:

        bundle = agent.init_consensus(
            bin_agents,
            truck_ids,
            max_iterations_per_episode=CBBA_MAX_ITERATIONS
        )

        print(f"{agent.truck.truck_id} propose : {bundle}")

else:

    # Pas d'encheres : les tournees viendront de la Strategy.
    for agent in truck_agents:
        agent.apply_assigned_route([], bin_agents)

# Observateur passif : il lit seulement les messages MQTT publies
# par les camions (metriques et log). Il ne commande rien.
cbba_consensus = CBBAConsensus(
    truck_ids,
    max_iterations_per_episode=CBBA_MAX_ITERATIONS
)

print("\n--- Algorithme CBBA ---")
print("Nombre de TruckAgents :", len(truck_agents))
print("Nombre maximal d'iterations par episode :", CBBA_MAX_ITERATIONS)
print("Mode : consensus distribue (un client MQTT par camion)")


# ==================================================
# 14. CAMIONS EN SERVICE ET BOITES DE RECEPTION
# ==================================================

truck_agents_by_id = {
    agent.truck.truck_id: agent for agent in truck_agents
}


def active_trucks():
    """Camions en service (un camion en panne ne fait plus rien)."""

    return [agent for agent in truck_agents if agent.truck.available]


def deliver_truck_messages():
    """
    Chaque camion lit SA boite de reception MQTT (sa propre
    connexion) : etats CBBA des collegues et LWT.
    Retourne {truck_id: collegues dont un etat a ete recu}.
    """

    senders = {}

    for agent in active_trucks():

        truck_id = agent.truck.truck_id
        received = set()

        for message in truck_presences[truck_id].poll():

            if message["kind"] == "state":

                if agent.receive_peer_state(
                    message["sender_id"],
                    message["value"]
                ):
                    received.add(message["sender_id"])

            elif (
                message["kind"] == "status"
                and message["value"] == "offline"
                and not message["retained"]
                and message["agent_id"] in agent.active_peers
            ):
                released = agent.remove_peer(message["agent_id"])

                print(
                    f"{truck_id} : LWT de {message['agent_id']} "
                    f"recu, collegue retire. Bacs liberes : "
                    f"{released}"
                )

        senders[truck_id] = received

    return senders


# ==================================================
# 15. ITERATIONS CBBA DISTRIBUEES
# ==================================================

def run_cbba_until_convergence(mqtt_connection):
    """
    Iterations CBBA dans la meme etape. A chaque tour :
    1. chaque camion publie son etat avec sa propre connexion ;
    2. chaque camion recoit les etats de ses collegues ;
       l'observateur ecoute les memes messages ;
    3. chaque camion fusionne et decide seul s'il a converge.
    On s'arrete quand l'observateur voit que tous les camions
    ont annonce la convergence avec les memes gagnants, ou au
    delai maximal. Ensuite, chaque camion publie sa route.
    """

    rounds = 0

    for rounds in range(1, CBBA_MAX_ROUNDS_PER_STEP + 1):

        trucks = active_trucks()

        # 1. Publication par chaque camion.
        for agent in trucks:
            truck_presences[agent.truck.truck_id].publish_state(
                agent.get_cbba_state()
            )

        # 2. Reception (chaque camion attend un etat de chacun
        #    de ses collegues, au plus CBBA_ROUND_TIMEOUT_S).
        received = {agent.truck.truck_id: set() for agent in trucks}
        observed = []
        complete = False
        deadline = time.time() + CBBA_ROUND_TIMEOUT_S

        while time.time() < deadline:

            for truck_id, senders in deliver_truck_messages().items():
                received.setdefault(truck_id, set()).update(senders)

            observed.extend(get_received_cbba_states(mqtt_connection))

            observed_senders = {
                message.get("sender_id") for message in observed
            }

            if (
                all(
                    agent.active_peers <= received.get(
                        agent.truck.truck_id, set()
                    )
                    for agent in active_trucks()
                )
                and cbba_consensus.expected_trucks <= observed_senders
            ):
                complete = True
                break

            time.sleep(0.05)

        # L'observateur lit les etats publies a ce tour.
        cbba_consensus.observe(observed)

        if (
            cbba_consensus.converged
            or cbba_consensus.max_iterations_reached
        ):
            break

        # 3. Iteration locale de chaque camion.
        for agent in active_trucks():
            agent.consensus_step()

        if not complete:
            print(
                "\nCBBA : etats MQTT incomplets "
                "(delai depasse). Reprise a l'etape suivante."
            )
            break

    print(
        f"\nCBBA : {rounds} echange(s) MQTT dans cette etape | "
        f"converge : {cbba_consensus.converged} | "
        f"iterations de l'episode : "
        f"{cbba_consensus.get_episode_iterations()}"
    )

    # Route confirmee publiee juste apres la convergence,
    # avant le depart des camions (point L).
    publish_confirmed_routes()


# ==================================================
# 15b. AUTRES SCENARIOS (--scenario)
# ==================================================

# Meme ville, memes bacs, memes camions et meme MQTT : seule la
# regle d'attribution change. Elle vient des Strategy de
# experiments/strategies.py, comme dans run_all :
#   egoiste -> SelfishStrategy   (1) chacun pour soi
#   nash    -> NashStrategy      (2) meilleures reponses
#   optimum -> OptimumStrategy   (4) planificateur central exact
#   fixe    -> FixedRoutesStrategy(1) tournee fixe par quartier
# Le planificateur ne fait que calculer les routes : chaque camion
# publie ensuite sa route (topic route) et son etat reel (status).

def make_scenario_strategy():

    from experiments.strategies import (
        FixedRoutesStrategy,
        NashStrategy,
        OptimumStrategy,
        SelfishStrategy
    )

    if SCENARIO == "egoiste":
        return SelfishStrategy()
    if SCENARIO == "nash":
        return NashStrategy(seed=RANDOM_SEED)
    if SCENARIO == "optimum":
        return OptimumStrategy()
    if SCENARIO == "fixe":
        return FixedRoutesStrategy(1)

    return None


scenario_strategy = make_scenario_strategy()
live_world = None
last_planning_minute = None


def _start_crossed(previous, now, start):
    """Vrai si l'heure start (minute du jour) est passee entre
    previous (exclu) et now (inclus), en minutes absolues."""

    day = 24 * 60
    first = start + day * ((previous - start) // day + 1)
    return first <= now


def plan_with_strategy():
    """
    Planification des scenarios autres que CBBA. Les camions libres
    (sans tournee) recoivent une route de la Strategy, puis chaque
    camion publie sa route avec sa propre connexion MQTT.
    """

    global live_world, last_planning_minute

    if live_world is None:
        from experiments.live_world import LiveWorld

        live_world = LiveWorld(
            bin_agents, truck_agents, knowledge_base,
            (depot.latitude, depot.longitude),
            simulation_day, DISTANCE_COST
        )

    now = simulation_minutes
    previous = (
        now - SIM_MINUTES_PER_STEP
        if last_planning_minute is None else last_planning_minute
    )
    last_planning_minute = now

    # Une tournee finit au depot : un camion qui a fini la sienne
    # y retourne et se vide avant d'en recevoir une nouvelle.
    for agent in active_trucks():
        if agent.return_to_depot():
            print(f"{agent.truck.truck_id} : tournee finie, retour au depot.")

    free = [
        agent for agent in active_trucks()
        if agent.mission_status == "idle"
        and not agent.cbba_path
        and agent.is_at_depot()
    ]

    if free and scenario_strategy.fixed_schedule:

        # Tournee fixe : a l'ouverture de l'horaire de son quartier,
        # le camion passe par tous ses bacs, pleins ou non.
        for agent in free:
            truck_id = agent.truck.truck_id

            if any(
                _start_crossed(previous, now, start)
                for start in scenario_strategy.start_minutes(
                    live_world, truck_id
                )
            ):
                route = agent.apply_assigned_route(
                    scenario_strategy.route(live_world, truck_id),
                    bin_agents,
                    collect_unrequested=True
                )
                print(f"Tournee fixe : {truck_id} -> {route}")

    elif free:

        # Bacs demandes et libres. Les egoistes ne savent pas ce que
        # les autres ont deja prevu : ils peuvent viser le meme bac.
        planned = set()

        if scenario_strategy.coordinated:
            for agent in active_trucks():
                planned.update(agent.cbba_path)

        free_bins = [
            agent for agent in bin_agents
            if agent.collectable
            and agent.assigned_truck_id is None
            and agent.bin.bin_id not in planned
        ]
        # Comme dans experiments/ : les bacs groupes (>= 60 %) ne
        # partent qu'avec un bac urgent libre de leur quartier.
        urgent_districts = {
            live_world.bins[agent.bin.bin_id].district
            for agent in free_bins if agent.collection_requested
        }
        task_ids = sorted(
            agent.bin.bin_id for agent in free_bins
            if agent.collection_requested
            or live_world.bins[agent.bin.bin_id].district
            in urgent_districts
        )

        if task_ids:
            plan = scenario_strategy.plan(
                live_world, now, task_ids,
                [agent.truck.truck_id for agent in free]
            )

            print(
                f"\nScenario {SCENARIO} : {len(task_ids)} bac(s) "
                f"demande(s), {len(free)} camion(s) au depot."
            )

            for agent in free:
                route = plan.routes.get(agent.truck.truck_id, [])

                if route:
                    route = agent.apply_assigned_route(route, bin_agents)
                    print(f"{agent.truck.truck_id} -> {route}")

            if not any(plan.routes.values()):
                print(
                    "Aucune tournee rentable ou permise "
                    "(horaires, T_max) pour l'instant."
                )

            records = getattr(scenario_strategy, "poa_records", [])

            if (
                records
                and records[-1]["minute"] == now
                and records[-1]["opt"] > 0
            ):
                record = records[-1]
                worst = record["nash_worst"]
                poa = record["opt"] / worst if worst > 0 else float("nan")
                print(
                    f"Nash : {record['br_rounds']} tour(s) de meilleure "
                    f"reponse | optimum {record['opt']:.3f} | "
                    f"pire Nash {worst:.3f} | PoA {poa:.3f}"
                )

    publish_confirmed_routes()


# ==================================================
# 16. PUBLICATION DES ROUTES CONFIRMEES (point L)
# ==================================================

last_published_routes = {}


def publish_confirmed_routes():
    """
    Chaque camion publie, avec sa propre connexion, sa route
    confirmee sur fleet/truck/{id}/route (QoS 1, retenue). C'est la
    commande de tournee : elle est envoyee apres la convergence et
    avant le depart. Elle n'est republiee que si elle change.
    """

    for agent in active_trucks():

        truck_id = agent.truck.truck_id
        route = agent.get_confirmed_route()

        if last_published_routes.get(truck_id) == tuple(route):
            continue

        # Une liste vide efface aussi une ancienne route retenue.
        truck_presences[truck_id].publish_route(route)
        last_published_routes[truck_id] = tuple(route)

        print(f"Route confirmee publiee : {truck_id} -> {route}")


# ==================================================
# 17. DETECTION DES NOUVELLES DEMANDES
# ==================================================

known_active_bin_ids = set()


def add_new_collection_requests():

    global known_active_bin_ids

    # Demandes urgentes et bacs groupes (regle de la ville).
    active_bin_ids = {
        agent.bin.bin_id
        for agent in bin_agents
        if agent.collectable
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

    # Chaque camion apprend les nouvelles demandes (alertes MQTT
    # des bacs), fait ses offres et ouvre un nouvel episode.
    added_tasks = {}

    for agent in active_trucks():
        added_tasks[agent.truck.truck_id] = agent.add_new_tasks(
            bin_agents
        )
        agent.start_consensus_episode()

    known_active_bin_ids.update(new_bin_ids)

    for truck_id, tasks in added_tasks.items():

        if tasks:
            print(f"{truck_id} : nouvelles propositions {tasks}")

    return True


def retry_deferred_requests():
    """
    Re-propose les demandes actives qu'aucun camion n'a encore
    prises (par exemple un bac hors horaire a l'instant de sa
    demande, devenu collectable quand l'horloge avance).
    L'ajout est idempotent : un bac deja planifie est ignore.
    """

    any_added = False

    # Chaque camion verifie lui-meme s'il peut maintenant
    # prendre un bac en attente.
    for agent in active_trucks():

        tasks = agent.add_new_tasks(bin_agents)

        if tasks:
            agent.start_consensus_episode()
            any_added = True
            print(
                f"{agent.truck.truck_id} : demandes differees "
                f"reprises {tasks}"
            )

    return any_added


# ==================================================
# 18. AVANCEMENT DES MISSIONS DES CAMIONS
# ==================================================

def advance_truck_missions():
    """Fait avancer les camions. Retourne le nombre de collectes."""

    collections_done = 0

    for agent in truck_agents:

        # Un camion en panne ne bouge plus.
        if not agent.truck.available:
            continue

        agent.last_completed_bin_id = None

        # Le camion ne demarre que les taches confirmees par
        # le consensus (convergence atteinte ou delai maximal
        # depasse). Une mission deja commencee continue.
        agent.advance_mission(
            delta_seconds=MISSION_INTERVAL,
            confirmed_tasks=agent.get_confirmed_tasks()
        )

        # Detecter la fin d'une collecte. Le camion peut demarrer
        # ET terminer une mission dans le meme cycle : on lit donc
        # le bac collecte dans l'agent, pas la cible d'avant.
        collected_bin_id = agent.last_completed_bin_id

        if collected_bin_id is not None:

            print("\n--- Collecte terminee ---")

            print(
                f"Camion : {agent.truck.truck_id}"
            )

            print(
                f"Bac collecte : {collected_bin_id}"
            )

            # Le bac annonce qu'il est vide : chaque camion
            # l'oublie et ouvre un nouvel episode.
            for other in active_trucks():
                other.notice_completed_task(collected_bin_id)

            known_active_bin_ids.discard(
                collected_bin_id
            )

            collections_done += 1

    return collections_done


# ==================================================
# 18b. RETOUR D'ETAT REEL DES CAMIONS (ACTIONNEURS)
# ==================================================

def publish_actuator_feedback():
    """
    Section 6.2, point 7 : apres la commande de tournee (topic route),
    chaque camion publie son etat reel sur fleet/truck/{id}/status
    (QoS 1, retenu) quand il change : parti, bac vide, retour, vidage.
    """

    published = 0

    for agent in active_trucks():

        status = agent.pop_actuator_status()

        if status is not None:
            if truck_presences[agent.truck.truck_id].publish_status(status):
                published += 1

    return published


received_routes = {}


def check_actuator_feedback(mqtt_connection, expected=0, timeout=2.0):
    """
    Supervision par le broker : la connexion de supervision recoit
    les commandes (fleet/truck/+/route) et les etats reels
    (fleet/truck/+/status), puis compare les deux. Un camion publie
    sa route avant son etat sur la meme connexion, en QoS 1 : la
    commande arrive donc avant l'etat qui la suit.
    On attend (au plus timeout s) les etats publies dans ce pas.
    """

    received = []
    deadline = time.time() + timeout

    while True:
        for route in get_received_truck_routes(mqtt_connection):
            received_routes[route["truck_id"]] = list(route["bin_ids"])

        received.extend(
            item for item in get_received_truck_statuses(mqtt_connection)
            if not item["retained"]
        )

        if len(received) >= expected or time.time() >= deadline:
            break

        time.sleep(0.05)

    for item in received:

        value = item["value"]
        truck_id = item["truck_id"]
        command = received_routes.get(truck_id, [])

        for target in value.get("departed_to", []):
            conform = target in command
            print(
                f"Retour actionneur : {truck_id} parti vers "
                f"{target} | commande {command} | "
                f"{'conforme' if conform else 'NON conforme'}"
            )

        if "collected" in value["events"]:
            print(
                f"Retour actionneur : {truck_id} a vide "
                f"{value['bin_id']} | charge {value['load_l']:.0f} L"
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

        print(
            f"Chargement : {agent.truck.current_load:.0f}"
            f"/{agent.truck.capacity} L | "
            f"Vidages : {agent.unload_count} | "
            f"Distance totale : "
            f"{agent.total_distance_km:.2f} km"
        )


def display_collection_metrics():
    """Debordements et remplissage au moment de la collecte."""

    overflow_count = sum(
        agent.overflow_count for agent in bin_agents
    )
    overflow_steps = sum(
        agent.overflow_steps for agent in bin_agents
    )
    overflowing_now = sorted(
        agent.bin.bin_id
        for agent in bin_agents
        if agent.overflowing
    )
    collected_levels = [
        level
        for agent in bin_agents
        for level in agent.collected_fill_levels
    ]
    total_distance = sum(
        agent.total_distance_km for agent in truck_agents
    )

    print("\n--- Metriques de collecte ---")
    print(
        f"Debordements : {overflow_count} | "
        f"Cycles en debordement : {overflow_steps} | "
        f"Bacs en debordement : {overflowing_now}"
    )

    if collected_levels:
        mean_level = sum(collected_levels) / len(collected_levels)
        print(
            f"Collectes : {len(collected_levels)} | "
            f"Remplissage moyen a la collecte : {mean_level:.1f} %"
        )
    else:
        print("Collectes : 0")

    print(f"Distance totale des camions : {total_distance:.2f} km")


# ==================================================
# 20. DEMARRAGE MQTT
# ==================================================

mqtt_connection = start_mqtt(city)


# ==================================================
# 20b. PRESENCE MQTT DES CAMIONS (LWT)
# ==================================================

# Une connexion MQTT par camion, avec son testament (LWT).
truck_presences = {}

for agent in truck_agents:

    presence = TruckPresence(agent.truck.truck_id)
    presence.connect()
    truck_presences[agent.truck.truck_id] = presence


def check_truck_failures(mqtt_connection, wait_for=None):
    """
    Pannes annoncees par LWT (sma/agent/+/statut = offline).

    - Chaque camion lit le LWT dans sa propre boite de reception
      et retire lui-meme le collegue en panne (deliver_truck_messages).
    - L'observateur lit les memes statuts sur sa connexion et note
      la panne pour les metriques.

    Les messages retenus sont ignores : ce sont d'anciens statuts
    (par exemple d'une execution precedente). Un LWT publie pendant
    la simulation arrive sans le drapeau retain.

    wait_for : identifiant d'un camion dont on attend le LWT
    (panne simulee), au plus LWT_WAIT_S secondes.
    """

    deadline = time.time() + (LWT_WAIT_S if wait_for else 0)
    detected = []

    while True:

        deliver_truck_messages()

        for status in get_received_agent_statuses(mqtt_connection):

            truck_id = status["agent_id"]

            if status["retained"] or status["value"] != "offline":
                continue

            if truck_id not in cbba_consensus.expected_trucks:
                continue

            print(f"\nLWT recu par l'observateur : {truck_id} hors ligne.")

            cbba_consensus.record_failure(
                truck_id,
                reason="LWT offline"
            )

            # Le depot efface la route retenue du camion en panne.
            depot_agent.handle_truck_offline(
                truck_id,
                lambda failed_id, bin_ids: publish_truck_route(
                    mqtt_connection, failed_id, bin_ids
                )
            )
            detected.append(truck_id)

        if wait_for is None:
            break

        if wait_for in detected and all(
            wait_for not in agent.active_peers
            for agent in active_trucks()
        ):
            break

        if time.time() >= deadline:
            print(
                f"\nLWT de {wait_for} pas encore recu par tous "
                f"apres {LWT_WAIT_S:.0f} s. Nouvelle verification "
                f"a l'etape suivante."
            )
            break

        time.sleep(0.1)

    return detected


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
    print(f"       SCENARIO : {SCENARIO}")
    print("==========================================")

    print(
        f"Cycle de simulation : {SIMULATION_INTERVAL} secondes."
    )

    while True:

        time.sleep(SIMULATION_INTERVAL)

        current_sim_time = advance_simulation_clock()

        # ------------------------------------------
        # 0. DETECTION DES PANNES PAR LWT
        # ------------------------------------------

        check_truck_failures(mqtt_connection)

        # ------------------------------------------
        # A. EVOLUTION DES POUBELLES VIRTUELLES
        # ------------------------------------------

        # Modele quartier / jour / marche de run_all ;
        # B001-B003 simules seulement si Wokwi est silencieux.
        virtual_levels = update_virtual_bins(
            city,
            simulation_day,
            knowledge_base,
            SIM_MINUTES_PER_STEP,
            silent_physical_bins(
                get_wokwi_last_seen(mqtt_connection),
                time.monotonic()
            )
        )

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
            f" | HEURE SIMULEE : {current_sim_time}"
        )
        print("==========================================")

        model.step()

        # Modele interne des bacs : vitesse de remplissage estimee
        # a partir des mesures MQTT (prevision a l'arrivee).
        for bin_agent in bin_agents:
            bin_agent.update_fill_model(SIM_MINUTES_PER_STEP)

        # Regle de la ville : collecte groupee (bacs >= 60 % du meme
        # quartier qu'un bac urgent).
        planned_bins = set()
        for agent in active_trucks():
            planned_bins.update(agent.cbba_path)
        grouped_bins = city_agent.apply_grouped_collection(planned_bins)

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

        if grouped_bins:
            print(f"Collecte groupee (>= 60 %) : {grouped_bins}")

        # ------------------------------------------
        # F. AJOUT DES NOUVELLES TACHES AU CBBA
        # ------------------------------------------

        # Les plans sont reverifies avec les volumes et l'heure
        # actuels : un bac devenu trop gros pour son camion est
        # libere pour les autres.
        for agent in active_trucks():

            # Tournee fixe : pas de reverification, le camion
            # passe par tous les bacs de son quartier.
            if SCENARIO == "fixe":
                break

            dropped = agent.revalidate_plan()

            if dropped:
                agent.start_consensus_episode()
                print(
                    f"\n{agent.truck.truck_id} : plan devenu "
                    f"infaisable, bacs liberes : {dropped}"
                )

        if SCENARIO != "cbba":

            # G-H. Autres scenarios : la Strategy attribue les bacs.
            plan_with_strategy()

        else:

            add_new_collection_requests()

            retry_deferred_requests()

        # ------------------------------------------
        # G-H. ITERATIONS CBBA JUSQU'A CONVERGENCE
        # ------------------------------------------

        # Chaque iteration : publication des etats (MQTT),
        # reception des etats des autres, fusion. On repete
        # dans la meme etape jusqu'a la convergence ou au
        # delai maximal, avant de faire partir les camions.
        if SCENARIO == "cbba":
            run_cbba_until_convergence(mqtt_connection)

        # ------------------------------------------
        # PANNE SIMULEE EN COURS DE TOURNEE
        # ------------------------------------------

        # La panne survient apres l'attribution des bacs et avant
        # le depart : le camion en panne a des bacs a liberer.
        # Detection par le LWT, puis nouveau consensus entre les
        # camions restants, dans la meme etape.
        if (
            SIMULATED_FAILURE is not None
            and model.current_step >= SIMULATED_FAILURE[1]
            and SIMULATED_FAILURE[0] in cbba_consensus.expected_trucks
            and truck_agents_by_id[
                SIMULATED_FAILURE[0]
            ].get_confirmed_tasks()
        ):
            failing_truck = SIMULATED_FAILURE[0]
            truck_presences[failing_truck].simulate_crash()
            # Le camion en panne s'arrete et libere ses reservations.
            truck_agents_by_id[failing_truck].fail()

            if check_truck_failures(
                mqtt_connection,
                wait_for=failing_truck
            ):
                if SCENARIO == "cbba":
                    run_cbba_until_convergence(mqtt_connection)
                else:
                    # Les bacs liberes repassent au planificateur.
                    plan_with_strategy()

        # ------------------------------------------
        # I. AVANCEMENT DES MISSIONS
        # ------------------------------------------

        collections_done = advance_truck_missions()

        # Etat reel des camions apres la commande (actionneurs).
        statuses_sent = publish_actuator_feedback()
        check_actuator_feedback(mqtt_connection, expected=statuses_sent)

        # Une collecte ouvre un nouvel episode (converged repasse a
        # False). On refait un echange d'etats pour que le resume
        # affiche un etat de convergence a jour.
        if collections_done and SCENARIO != "cbba":

            # Les routes raccourcies sont republiees.
            publish_confirmed_routes()

        elif collections_done:

            print(
                f"\nCBBA : {collections_done} collecte(s) terminee(s), "
                f"nouvel episode ouvert. Mise a jour du consensus."
            )

            run_cbba_until_convergence(mqtt_connection)

        # (J. La route confirmee est publiee par chaque camion
        #  juste apres la convergence : voir
        #  run_cbba_until_convergence.)

        # ------------------------------------------
        # K. AFFICHAGE DES RESULTATS
        # ------------------------------------------

        display_truck_states()

        display_collection_metrics()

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

    for presence in truck_presences.values():
        presence.disconnect()

    if cbba_consensus.failure_events:
        print("\n--- Pannes ---")
        for event in cbba_consensus.failure_events:
            print(event)

    # offline publie proprement (le LWT reste pour les pannes).
    stop_mqtt(mqtt_connection)
    mqtt_connection.disconnect()

    print("Simulation CBBA arretee proprement.")

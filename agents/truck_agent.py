
from datetime import datetime
import hashlib
import itertools
import math

from agents.base_agent import UtilityAgent
from agents.utility_function import UtilityFunction
from simulation.distance_calculator import DistanceCalculator
from knowledge.knowledge_base import KnowledgeBase
from game.instance import Instance, Task, TruckSpec
from game.utility import is_feasible, route_distance
from models.actuator import Actuator


class TruckAgent(UtilityAgent):

    DAYS_IN_ENGLISH = [
        "Monday", "Tuesday", "Wednesday", "Thursday",
        "Friday", "Saturday", "Sunday"
    ]

    SPEED_KMH = 30.0

    # Un camion qui ne peut plus prendre un bac plein retourne
    # au depot pour se vider.
    RETURN_CAPACITY_THRESHOLD_L = 1000.0

    # Contraintes de tournee (cahier des charges, section 2).
    # T_max : duree maximale d'une tournee, retour au depot compris.
    DEFAULT_TMAX_MIN = 240.0
    # Temps de vidage d'un bac.
    DEFAULT_SERVICE_MIN = 3.0
    # Derogation d'urgence (meme seuil que la base de connaissances).
    EMERGENCY_FILL = 0.95
    # Nombre maximal d'iterations CBBA d'un episode (par camion).
    DEFAULT_MAX_ITERATIONS_PER_EPISODE = 20

    def __init__(
        self,
        truck,
        knowledge_base=None,
        utility_function=None,
        current_day=None,
        simulation_time="08:00",
        tmax_min=None,
        service_min=None
    ):
        self.truck = truck

        self.tmax_min = float(
            self.DEFAULT_TMAX_MIN if tmax_min is None else tmax_min
        )
        self.service_min = float(
            self.DEFAULT_SERVICE_MIN
            if service_min is None else service_min
        )

        if self.tmax_min <= 0 or self.service_min < 0:
            raise ValueError(
                "T_max doit etre positif et le temps de "
                "service ne peut pas etre negatif."
            )

        # Caches de la base de connaissances (donnees fixes).
        self._district_cache = {}
        self._schedules_cache = None

        if knowledge_base is None:
            knowledge_base = KnowledgeBase()

        self.knowledge_base = knowledge_base
        self.utility_model = utility_function or UtilityFunction()

        if current_day is None:
            current_day = self.DAYS_IN_ENGLISH[
                datetime.now().weekday()
            ]

        if current_day not in self.DAYS_IN_ENGLISH:
            raise ValueError(f"Jour invalide : {current_day}")

        self.current_day = current_day

        try:
            datetime.strptime(simulation_time, "%H:%M")
        except ValueError:
            raise ValueError(
                "L'heure simulée doit respecter le format HH:MM."
            )

        self.simulation_time = simulation_time

        # Notifications MQTT.
        self.received_alerts = []
        self._received_alert_keys = set()

        # Etat CBBA local.
        self.cbba_bundle = []
        self.cbba_path = []
        self.cbba_winners = {}
        self.cbba_winning_bids = {}
        self.cbba_iteration = 0
        self.cbba_planned_load = 0.0
        self.cbba_task_volumes = {}
        self._cbba_bin_agents = {}

        # Consensus distribue (point D) : chaque camion garde les
        # derniers etats recus de ses collegues, les fusionne lui-meme
        # et decide seul de la convergence. Aucun objet central ne
        # lit ni ne modifie cet etat.
        self.max_iterations_per_episode = (
            self.DEFAULT_MAX_ITERATIONS_PER_EPISODE
        )
        self.active_peers = set()
        self.peer_states = {}
        # Collegues dont un etat a ete recu depuis le dernier
        # changement de l'etat local.
        self.fresh_peers = set()
        self.local_converged = False
        self.episode_iterations = 0
        self.max_iterations_reached = False
        # Taches que ce camion a le droit de demarrer.
        self.confirmed_tasks = set()

        # Etat de la mission.
        self.mission_status = "idle"
        self.current_target_bin_id = None
        self.mission_distance_km = 0.0
        self.mission_completed_count = 0
        # Dernier bac collecte (lu par la boucle principale pour
        # liberer la tache chez tous les camions).
        self.last_completed_bin_id = None

        # Dernier etat reel publie (retour de l'actionneur).
        self._last_actuator_snapshot = None
        # Scenario fixe (--scenario fixe) : le camion vide aussi
        # les bacs qui n'ont pas demande de collecte.
        self.collect_unrequested = False
        # Actionneur commande par la route (section 6.2, point 7).
        self.actuator = Actuator(f"Actuator_{truck.truck_id}")
        # Departs reels depuis le dernier retour d'etat : un bac proche
        # peut etre atteint et vide dans le meme pas de simulation.
        self._actuator_departures = []

        # Retour au depot, vidage et kilometrage total.
        self.depot_position = None
        if (
            truck.latitude is not None
            and truck.longitude is not None
        ):
            self.depot_position = (
                truck.latitude,
                truck.longitude
            )
        self.total_distance_km = 0.0
        self.unload_count = 0

        super().__init__(
            agent_id=f"Agent_{truck.truck_id}",
            utility_function=self._calculate_action_utility
        )

    # ==================================================
    # METHODES EXISTANTES
    # ==================================================

    def receive_alert(self, alert):
        alert_key = (
            alert["bin_id"],
            alert["timestamp"],
            alert["sender_id"]
        )

        if alert_key in self._received_alert_keys:
            return False

        self._received_alert_keys.add(alert_key)
        self.received_alerts.append(alert)

        return True

    def perceive(self, bin_agents):
        return [
            agent for agent in bin_agents
            if agent.collectable
        ]

    def calculate_bin_volume(self, bin_agent):
        bin_object = bin_agent.bin

        return (
            bin_object.capacity
            * bin_object.fill_level
            / 100
        )

    def is_collection_time_allowed(self, bin_agent):
        bin_id = bin_agent.bin.bin_id
        bin_info = self.knowledge_base.get_bin_info(bin_id)
        district_id = bin_info["district"]

        if district_id is None:
            raise ValueError(
                f"Quartier inconnu pour la poubelle {bin_id}."
            )

        return self.knowledge_base.is_collection_time_allowed(
            district_id=district_id,
            current_time=self.simulation_time,
            fill_level=bin_agent.bin.fill_level
        )

    def get_request_feasibility(self, bin_agent, check_time_now=True):
        """
        check_time_now : verifier l'horaire a l'heure ACTUELLE.
        Pour les offres CBBA, l'horaire est verifie a l'heure
        d'ARRIVEE au bac (check_route_feasibility) des que les
        horaires des quartiers sont connus : la verification a
        l'heure actuelle est alors inutile, et elle refusait a tort
        un bac dont l'horaire ouvre avant l'arrivee du camion.
        """
        if not self.truck.available:
            return False, "Camion indisponible"

        if not bin_agent.collectable:
            return False, "Aucune demande de collecte"

        assigned_truck = getattr(
            bin_agent,
            "assigned_truck_id",
            None
        )

        if (
            assigned_truck is not None
            and assigned_truck != self.truck.truck_id
        ):
            return False, "Bac déjà attribué à un autre camion"

        if getattr(bin_agent, "collection_in_progress", False):
            return False, "Collecte déjà en cours"

        if check_time_now and not self.is_collection_time_allowed(bin_agent):
            return False, "Horaire de collecte non autorisé"

        required_volume = self.calculate_bin_volume(bin_agent)

        if required_volume > self.truck.remaining_capacity():
            return False, "Capacité du camion insuffisante"

        return True, "Collecte réalisable"

    def evaluate_request(self, bin_agent):
        possible, _ = self.get_request_feasibility(bin_agent)
        return possible

    def calculate_request_distance(self, bin_agent):
        bin_object = bin_agent.bin

        if (
            self.truck.latitude is None
            or self.truck.longitude is None
            or bin_object.latitude is None
            or bin_object.longitude is None
        ):
            raise ValueError(
                "Les coordonnées du camion et de la poubelle "
                "sont nécessaires pour calculer la distance."
            )

        return DistanceCalculator.calculate_distance(
            self.truck.latitude,
            self.truck.longitude,
            bin_object.latitude,
            bin_object.longitude
        )

    def predicted_fill_at_arrival(self, bin_agent):
        """
        Prevision du modele (section 3 du cahier des charges) :
        remplissage (%) du bac a l'arrivee du camion, s'il y va
        directement depuis sa position actuelle.
        """
        predict = getattr(bin_agent, "predicted_fill", None)

        if predict is None:
            return bin_agent.bin.fill_level

        minutes = (
            self._distance_between(
                self._get_truck_position(),
                self._get_bin_position(bin_agent)
            ) / self.SPEED_KMH * 60.0
        )
        return predict(minutes)

    def calculate_request_utility(self, bin_agent):
        bin_object = bin_agent.bin

        priority_info = self.knowledge_base.calculate_bin_priority(
            bin_id=bin_object.bin_id,
            current_day=self.current_day
        )

        return self.utility_model.calculate(
            priority_weight=priority_info["priority"],
            fill_level=self.predicted_fill_at_arrival(bin_agent),
            distance=self.calculate_request_distance(bin_agent)
        )

    def _calculate_action_utility(self, bin_agent):
        return self.calculate_request_utility(bin_agent)

    def decide(self, bin_agents):
        requests = self.perceive(bin_agents)

        feasible_requests = [
            agent for agent in requests
            if self.evaluate_request(agent)
        ]

        return sorted(
            feasible_requests,
            key=self.calculate_utility,
            reverse=True
        )

    # ==================================================
    # OUTILS INTERNES CBBA
    # ==================================================

    def _remember_bin_agents(self, bin_agents):
        self._cbba_bin_agents = {
            agent.bin.bin_id: agent
            for agent in bin_agents
        }

    def _unique_list(self, values):
        """Supprime les doublons en conservant l'ordre."""
        return list(dict.fromkeys(values))

    def _normalize_cbba_lists(self):
        self.cbba_bundle = self._unique_list(self.cbba_bundle)
        self.cbba_path = self._unique_list(self.cbba_path)

        active_target = self.current_target_bin_id

        if active_target is not None:
            self.cbba_bundle = [
                active_target
            ] + [
                bin_id for bin_id in self.cbba_bundle
                if bin_id != active_target
            ]

            self.cbba_path = [
                active_target
            ] + [
                bin_id for bin_id in self.cbba_path
                if bin_id != active_target
            ]

    def _recalculate_cbba_planned_load(self):
        self.cbba_planned_load = sum(
            self.cbba_task_volumes.get(bin_id, 0.0)
            for bin_id in self.cbba_bundle
        )

    def _remember_active_task_volume(self):
        """Conserve le volume de la mission déjà commencée."""
        active_target = self.current_target_bin_id

        if active_target is None:
            return

        bin_agent = self._cbba_bin_agents.get(active_target)

        if bin_agent is not None:
            self.cbba_task_volumes[active_target] = (
                self.calculate_bin_volume(bin_agent)
            )

    # ==================================================
    # CBBA - INITIALISATION
    # ==================================================

    def reset_cbba_state(self):
        active_target = self.current_target_bin_id

        self.cbba_bundle = []
        self.cbba_path = []
        self.cbba_winners = {}
        self.cbba_winning_bids = {}
        self.cbba_iteration = 0
        self.cbba_planned_load = 0.0
        self.cbba_task_volumes = {}

        # On conserve les références des bacs connus.
        if active_target is not None:
            self._remember_active_task_volume()

            self.cbba_bundle = [active_target]
            self.cbba_path = [active_target]
            self.cbba_winners[active_target] = self.truck.truck_id
            self.cbba_winning_bids[active_target] = 0.0

            self._recalculate_cbba_planned_load()

    # ==================================================
    # CBBA - DISTANCES
    # ==================================================

    def _distance_between(self, point_a, point_b):
        return DistanceCalculator.calculate_distance(
            point_a[0],
            point_a[1],
            point_b[0],
            point_b[1]
        )

    def _get_truck_position(self):
        if (
            self.truck.latitude is None
            or self.truck.longitude is None
        ):
            raise ValueError(
                "Les coordonnées du camion sont nécessaires."
            )

        return (
            self.truck.latitude,
            self.truck.longitude
        )

    def _get_bin_position(self, bin_agent):
        bin_object = bin_agent.bin

        if (
            bin_object.latitude is None
            or bin_object.longitude is None
        ):
            raise ValueError(
                f"Coordonnées manquantes pour {bin_object.bin_id}."
            )

        return (
            bin_object.latitude,
            bin_object.longitude
        )

    def _calculate_route_distance(self, route, bin_agents_by_id):
        """
        Distance delta(B_c) de la tournee, en km :
        position actuelle -> bacs -> depot (cahier des charges).
        Une tournee vide ne bouge pas : distance 0.
        """
        if not route:
            return 0.0

        instance = self._build_route_instance(route, bin_agents_by_id)

        return route_distance(
            instance,
            instance.trucks[self.truck.truck_id],
            list(route)
        )

    def _calculate_insertion_distance(
        self,
        bin_agent,
        route,
        insertion_index,
        bin_agents_by_id
    ):
        """Distance ajoutee par l'insertion, retour au depot compris."""
        bin_agents = dict(bin_agents_by_id)
        bin_agents[bin_agent.bin.bin_id] = bin_agent

        candidate = (
            list(route[:insertion_index])
            + [bin_agent.bin.bin_id]
            + list(route[insertion_index:])
        )

        return (
            self._calculate_route_distance(candidate, bin_agents)
            - self._calculate_route_distance(route, bin_agents)
        )

    # ==================================================
    # CONTRAINTES DE TOURNEE (game/utility.is_feasible)
    # ==================================================

    def _get_simulation_minutes(self):
        hours, minutes = map(int, self.simulation_time.split(":"))
        return hours * 60 + minutes

    def _get_bin_district(self, bin_id):
        if bin_id not in self._district_cache:
            info = self.knowledge_base.get_bin_info(bin_id)
            self._district_cache[bin_id] = info.get("district")

        return self._district_cache[bin_id]

    def _get_schedules(self):
        """
        Horaires autorises par quartier, lus dans la base de
        connaissances : {district: (debut_min, fin_min)}.
        """
        if self._schedules_cache is None:
            schedules = {}
            reader = getattr(
                self.knowledge_base,
                "get_all_collection_schedules",
                None
            )

            if reader is not None:
                for item in reader():
                    start_h, start_m = map(
                        int, item["start_hour"].split(":")
                    )
                    end_h, end_m = map(
                        int, item["end_hour"].split(":")
                    )
                    schedules[item["district_id"]] = (
                        start_h * 60 + start_m,
                        end_h * 60 + end_m
                    )

            self._schedules_cache = schedules

        return self._schedules_cache

    def _get_task_volume(self, bin_id, bin_agent):
        if bin_id in self.cbba_task_volumes:
            return self.cbba_task_volumes[bin_id]

        return self.calculate_bin_volume(bin_agent)

    def _build_route_instance(self, route, bin_agents_by_id):
        """
        Traduit la tournee du camion en instance du jeu
        (game/instance.py) pour reutiliser les memes regles
        que les scenarios de reference.
        """
        tasks = {}

        for bin_id in route:
            bin_agent = bin_agents_by_id[bin_id]
            latitude, longitude = self._get_bin_position(bin_agent)

            tasks[bin_id] = Task(
                task_id=bin_id,
                lat=latitude,
                lon=longitude,
                # w_b n'intervient pas dans la faisabilite.
                weight=1.0,
                # Remplissage prevu a l'arrivee (meme regle que
                # experiments/world.py).
                fill=self.predicted_fill_at_arrival(bin_agent) / 100,
                volume=self._get_task_volume(bin_id, bin_agent),
                district=self._get_bin_district(bin_id)
            )

        latitude, longitude = self._get_truck_position()
        depot = self.depot_position or (latitude, longitude)

        return Instance(
            depot=depot,
            tasks=tasks,
            trucks={
                self.truck.truck_id: TruckSpec(
                    truck_id=self.truck.truck_id,
                    capacity=self.truck.remaining_capacity(),
                    lat=latitude,
                    lon=longitude
                )
            },
            distance_cost=self.utility_model.distance_cost,
            speed_kmh=self.SPEED_KMH,
            service_min=self.service_min,
            tmax_min=self.tmax_min,
            start_minute=self._get_simulation_minutes(),
            schedules=self._get_schedules(),
            emergency_fill=self.EMERGENCY_FILL
        )

    def check_route_feasibility(self, route, bin_agents_by_id=None):
        """
        Verifie une tournee complete avec game/utility.is_feasible :
        - capacite restante du camion ;
        - T_max (trajet + vidages + retour au depot) ;
        - horaire autorise a l'heure d'ARRIVEE a chaque bac.
        Retourne (ok, raison).
        """
        if not route:
            return True, "ok"

        if bin_agents_by_id is None:
            bin_agents_by_id = self._cbba_bin_agents

        instance = self._build_route_instance(route, bin_agents_by_id)

        return is_feasible(
            instance,
            instance.trucks[self.truck.truck_id],
            list(route)
        )

    # ==================================================
    # CBBA - CALCUL DES OFFRES
    # ==================================================

    def _calculate_insertion_bid(
        self,
        bin_agent,
        route,
        insertion_index,
        bin_agents_by_id
    ):
        bin_object = bin_agent.bin

        priority_info = self.knowledge_base.calculate_bin_priority(
            bin_id=bin_object.bin_id,
            current_day=self.current_day
        )

        task_reward = self.utility_model.calculate(
            priority_weight=priority_info["priority"],
            fill_level=self.predicted_fill_at_arrival(bin_agent),
            distance=0
        )

        additional_distance = self._calculate_insertion_distance(
            bin_agent,
            route,
            insertion_index,
            bin_agents_by_id
        )

        marginal_bid = (
            task_reward
            - self.utility_model.distance_cost * additional_distance
        )

        return float(marginal_bid), float(additional_distance)

    def _find_best_insertion(
        self,
        bin_agent,
        route,
        bin_agents_by_id,
        minimum_position=0
    ):
        best_bid = float("-inf")
        best_position = None
        best_additional_distance = None

        for insertion_index in range(
            minimum_position,
            len(route) + 1
        ):
            candidate_route = (
                list(route[:insertion_index])
                + [bin_agent.bin.bin_id]
                + list(route[insertion_index:])
            )
            candidate_agents = dict(bin_agents_by_id)
            candidate_agents[bin_agent.bin.bin_id] = bin_agent

            # Position refusee si la tournee viole une contrainte.
            feasible, _ = self.check_route_feasibility(
                candidate_route,
                candidate_agents
            )

            if not feasible:
                continue

            bid, additional_distance = self._calculate_insertion_bid(
                bin_agent,
                route,
                insertion_index,
                bin_agents_by_id
            )

            if bid > best_bid:
                best_bid = bid
                best_position = insertion_index
                best_additional_distance = additional_distance

        return (
            best_bid,
            best_position,
            best_additional_distance
        )

    # ==================================================
    # CBBA - COMPARAISON DES OFFRES ET REGLE DMG
    # ==================================================

    @staticmethod
    def _tie_rank(bin_id, truck_id, salt=""):
        """
        Rang de departage d'une egalite : empreinte SHA-256 de
        "sel|bac|camion".
        Le sel est l'horloge simulee commune (jour et heure) :
        tous les camions calculent le meme rang au meme moment
        (regle commune, donc le consensus reste coherent), mais
        l'ordre change d'une etape a l'autre. Sans sel, l'ordre
        etait fixe pour toute la simulation : avec nos 20 bacs,
        T003 etait premier pour 7 bacs et T004 pour 3 seulement.
        """
        key = f"{salt}|{bin_id}|{truck_id}".encode("utf-8")
        return hashlib.sha256(key).hexdigest()

    def _tie_salt(self):
        """Sel commun : l'horloge simulee partagee par les camions."""
        return f"{self.current_day}|{self.simulation_time}"

    @classmethod
    def _bid_beats(
        cls, bid_a, truck_a, bid_b, truck_b, bin_id=None, salt=""
    ):
        """
        Regle unique de comparaison de deux offres, utilisee
        a la fois pour surencherir et pour fusionner les etats.
        A egalite (a 1e-9 pres), le rang de departage du couple
        (bac, camion) decide. Avant, le plus petit identifiant
        gagnait toujours, ce qui favorisait T001 : les camions
        partent tous du depot et font souvent la meme offre.
        """
        if math.isclose(bid_a, bid_b, rel_tol=1e-9, abs_tol=1e-12):
            if bin_id is None:
                return truck_a < truck_b

            rank_a = cls._tie_rank(bin_id, truck_a, salt)
            rank_b = cls._tie_rank(bin_id, truck_b, salt)

            if rank_a != rank_b:
                return rank_a < rank_b

            return truck_a < truck_b

        return bid_a > bid_b

    @staticmethod
    def _is_committed_bid(bid):
        """Une offre a 0.0 signale une mission deja demarree."""
        return math.isclose(bid, 0.0, abs_tol=1e-12)

    def _dmg_bid_cap(self):
        """
        Plafond DMG (gains marginaux decroissants) :
        une nouvelle offre ne peut pas depasser la plus petite
        offre deja placee dans le bundle. Les offres du bundle
        sont ainsi decroissantes, ce qui est la condition de
        convergence de CBBA (Choi, Brunet, How, 2009).
        La mission engagee (offre 0.0) n'est pas prise en compte.
        """
        own_bids = [
            self.cbba_winning_bids[bin_id]
            for bin_id in self.cbba_bundle
            if (
                bin_id != self.current_target_bin_id
                and self.cbba_winners.get(bin_id) == self.truck.truck_id
                and bin_id in self.cbba_winning_bids
            )
        ]

        if not own_bids:
            return float("inf")

        return min(own_bids)

    # ==================================================
    # CBBA - AJOUT DES TACHES
    # ==================================================

    def _add_available_tasks(self, excluded_bin_ids=None):
        if excluded_bin_ids is None:
            excluded_bin_ids = set()
        else:
            excluded_bin_ids = set(excluded_bin_ids)

        if not self.truck.available or not self._cbba_bin_agents:
            return []

        candidates = []

        for bin_id, bin_agent in self._cbba_bin_agents.items():

            if bin_id in excluded_bin_ids:
                continue

            if bin_id in self.cbba_bundle or bin_id in self.cbba_path:
                continue

            # Un bac deja gagne par un autre camion reste
            # disponible : on peut surencherir (regle CBBA),
            # sauf si la mission de l'autre camion a demarre.
            to_beat = None
            current_winner = self.cbba_winners.get(bin_id)

            if (
                current_winner is not None
                and current_winner != self.truck.truck_id
            ):
                try:
                    current_bid = float(
                        self.cbba_winning_bids.get(bin_id)
                    )
                except (TypeError, ValueError):
                    continue

                if self._is_committed_bid(current_bid):
                    continue

                to_beat = (current_bid, current_winner)

            # Avec les horaires de l'ontologie, l'horaire est
            # verifie a l'heure d'arrivee dans _find_best_insertion.
            possible, _ = self.get_request_feasibility(
                bin_agent,
                check_time_now=not self._get_schedules()
            )

            if not possible:
                continue

            candidates.append({
                "bin_id": bin_id,
                "agent": bin_agent,
                "volume": float(
                    self.calculate_bin_volume(bin_agent)
                ),
                "to_beat": to_beat
            })

        available_capacity = self.truck.remaining_capacity()
        added_tasks = []

        minimum_position = (
            1 if self.current_target_bin_id is not None else 0
        )

        while candidates:

            best_candidate = None
            best_bid = float("-inf")
            best_position = None
            bid_cap = self._dmg_bid_cap()

            for candidate in candidates:
                bin_id = candidate["bin_id"]
                volume = candidate["volume"]

                if (
                    self.cbba_planned_load + volume
                    > available_capacity
                ):
                    continue

                bid, position, _ = self._find_best_insertion(
                    bin_agent=candidate["agent"],
                    route=self.cbba_path,
                    bin_agents_by_id=self._cbba_bin_agents,
                    minimum_position=minimum_position
                )

                if position is None or bid <= 0:
                    continue

                # Regle DMG : l'offre est plafonnee.
                bid = min(bid, bid_cap)

                to_beat = candidate["to_beat"]

                if to_beat is not None and not self._bid_beats(
                    bid,
                    self.truck.truck_id,
                    to_beat[0],
                    to_beat[1],
                    bin_id,
                    self._tie_salt()
                ):
                    continue

                is_better = (
                    best_candidate is None
                    or bid > best_bid
                    or (
                        math.isclose(bid, best_bid)
                        and bin_id < best_candidate["bin_id"]
                    )
                )

                if is_better:
                    best_candidate = candidate
                    best_bid = bid
                    best_position = position

            if best_candidate is None:
                break

            bin_id = best_candidate["bin_id"]
            volume = best_candidate["volume"]

            self.cbba_bundle.append(bin_id)
            self.cbba_path.insert(best_position, bin_id)

            self.cbba_winners[bin_id] = self.truck.truck_id
            self.cbba_winning_bids[bin_id] = float(best_bid)
            self.cbba_task_volumes[bin_id] = volume

            self.cbba_planned_load += volume
            added_tasks.append(bin_id)

            candidates = [
                candidate for candidate in candidates
                if candidate["bin_id"] != bin_id
            ]

        self._normalize_cbba_lists()
        self._order_path_by_urgency()
        return added_tasks

    # Au-dela, seule la tournee inversee est essayee (cout de calcul).
    URGENCY_PERMUTATION_LIMIT = 6

    def _urgency_key(self, route):
        """
        Plus petit = plus urgent d'abord : somme des rangs ponderes
        par le remplissage. Les bacs les plus pleins (risque de
        debordement) passent en tete.
        """
        fills = []
        for bin_id in route:
            bin_agent = self._cbba_bin_agents.get(bin_id)
            fills.append(
                bin_agent.bin.fill_level if bin_agent is not None else 0.0
            )
        return (
            sum(rank * fill for rank, fill in enumerate(fills)),
            tuple(route)
        )

    def _order_path_by_urgency(self):
        """
        Departage de l'ordre de visite par l'urgence (etape 5).

        L'utilite U_c ne depend que de la DISTANCE de la tournee :
        plusieurs ordres ont souvent exactement la meme distance (par
        exemple une tournee et son inverse, depot -> A -> B -> depot
        et depot -> B -> A -> depot). Parmi ces ordres de meme
        distance et faisables, on choisit celui qui visite d'abord les
        bacs les plus pleins. L'utilite, les offres et le consensus
        ne changent pas : seul l'ordre du chemin change.
        Une mission deja commencee reste en tete.
        """
        path = list(self.cbba_path)
        head = []

        if path and path[0] == self.current_target_bin_id:
            head, path = path[:1], path[1:]

        if len(path) < 2:
            return False

        bin_agents = self._cbba_bin_agents
        current = head + path
        reference = self._calculate_route_distance(current, bin_agents)

        if len(path) <= self.URGENCY_PERMUTATION_LIMIT:
            orders = itertools.permutations(path)
        else:
            orders = [tuple(path), tuple(reversed(path))]

        best = current
        best_key = self._urgency_key(current)

        for order in orders:
            candidate = head + list(order)

            if candidate == current:
                continue

            key = self._urgency_key(candidate)

            if key >= best_key:
                continue

            distance = self._calculate_route_distance(candidate, bin_agents)

            if not math.isclose(
                distance, reference, rel_tol=1e-9, abs_tol=1e-9
            ):
                continue

            if not self.check_route_feasibility(candidate)[0]:
                continue

            best, best_key = candidate, key

        if best == current:
            return False

        self.cbba_path = best
        return True

    def build_cbba_bundle(self, bin_agents, excluded_bin_ids=None):
        active_target = self.current_target_bin_id

        self._remember_bin_agents(bin_agents)

        self.cbba_bundle = []
        self.cbba_path = []
        self.cbba_winners = {}
        self.cbba_winning_bids = {}
        self.cbba_planned_load = 0.0
        self.cbba_task_volumes = {}

        if active_target is not None:
            self.cbba_bundle.append(active_target)
            self.cbba_path.append(active_target)
            self.cbba_winners[active_target] = self.truck.truck_id
            self.cbba_winning_bids[active_target] = 0.0
            self._remember_active_task_volume()

        self._recalculate_cbba_planned_load()

        self._add_available_tasks(
            excluded_bin_ids=excluded_bin_ids
        )

        return self.cbba_bundle.copy()

    def add_new_tasks(self, bin_agents):
        self._remember_bin_agents(bin_agents)
        return self._add_available_tasks()

    def rebuild_cbba_bundle(self):
        self._remember_active_task_volume()
        self._recalculate_cbba_planned_load()
        return self._add_available_tasks()

    # ==================================================
    # CBBA - ETAT MQTT
    # ==================================================

    def get_cbba_state(self):
        return {
            "iteration": self.cbba_iteration,
            "bundle": self.cbba_bundle.copy(),
            "path": self.cbba_path.copy(),
            "winners": self.cbba_winners.copy(),
            "winning_bids": self.cbba_winning_bids.copy(),
            # Decision locale du camion, lue par les observateurs.
            "converged": self.local_converged,
            "episode_iterations": self.episode_iterations,
            "max_iterations_reached": self.max_iterations_reached,
            "confirmed": self.get_confirmed_route()
        }

    # ==================================================
    # CBBA - CONSENSUS DISTRIBUE (point D)
    # ==================================================

    def init_consensus(
        self,
        bin_agents,
        peer_ids,
        max_iterations_per_episode=None
    ):
        """
        Premier bundle du camion et liste de ses collegues.
        Appele une seule fois, par le camion lui-meme.
        """
        if max_iterations_per_episode is not None:
            if max_iterations_per_episode <= 0:
                raise ValueError(
                    "max_iterations_per_episode doit etre positif."
                )
            self.max_iterations_per_episode = (
                max_iterations_per_episode
            )

        self.active_peers = {
            peer_id for peer_id in peer_ids
            if peer_id != self.truck.truck_id
        }
        self.peer_states = {}
        self.confirmed_tasks = set()
        self.reset_cbba_state()
        bundle = self.build_cbba_bundle(bin_agents)
        self.start_consensus_episode()

        return bundle

    def start_consensus_episode(self):
        """
        Nouvel episode (nouvelle demande, fin de collecte, panne
        d'un collegue, plan revalide) : le compteur local repart
        de 0 et il faut de nouveaux etats de tous les collegues.
        """
        self.local_converged = False
        self.episode_iterations = 0
        self.max_iterations_reached = False
        self.fresh_peers = set()

    def receive_peer_state(self, sender_id, state):
        """
        Enregistre l'etat CBBA recu d'un collegue (via MQTT).
        Un etat plus ancien que le dernier connu est ignore.
        Retourne True si l'etat est garde.
        """
        if (
            sender_id == self.truck.truck_id
            or sender_id not in self.active_peers
            or not isinstance(state, dict)
        ):
            return False

        iteration = state.get("iteration")

        if not isinstance(iteration, int) or isinstance(iteration, bool):
            return False

        previous = self.peer_states.get(sender_id)

        if previous is not None and iteration < previous["iteration"]:
            return False

        self.peer_states[sender_id] = {
            "iteration": iteration,
            "bundle": list(state.get("bundle", [])),
            "path": list(state.get("path", [])),
            "winners": dict(state.get("winners", {})),
            "winning_bids": dict(state.get("winning_bids", {}))
        }
        self.fresh_peers.add(sender_id)

        return True

    def remove_peer(self, peer_id):
        """
        Un collegue est en panne (LWT recu par ce camion) : on
        oublie ses revendications et on refait des offres sur
        les bacs liberes. Retourne les bacs liberes.
        """
        if peer_id not in self.active_peers:
            return []

        self.active_peers.discard(peer_id)
        self.peer_states.pop(peer_id, None)

        released = sorted(
            bin_id
            for bin_id, winner in self.cbba_winners.items()
            if winner == peer_id
        )

        for bin_id in released:
            self.cbba_winners.pop(bin_id, None)
            self.cbba_winning_bids.pop(bin_id, None)

        self.start_consensus_episode()

        if self.truck.available:
            self.rebuild_cbba_bundle()

        return released

    def notice_completed_task(self, bin_id):
        """
        Un bac vient d'etre vide (information diffusee par le bac) :
        le camion l'oublie et ouvre un nouvel episode.
        """
        if bin_id != self.current_target_bin_id:
            self._remove_completed_task(bin_id)

        self.confirmed_tasks.discard(bin_id)
        self.start_consensus_episode()

    def _is_active_task(self, bin_id):
        bin_agent = self._cbba_bin_agents.get(bin_id)

        return (
            bin_agent is not None
            and bool(getattr(bin_agent, "collectable", False))
        )

    def _forget_inactive_tasks(self):
        """Retire de l'etat local les bacs deja collectes."""
        for bin_id in set(self.cbba_winners) | set(self.cbba_path):
            if bin_id == self.current_target_bin_id:
                continue

            if not self._is_active_task(bin_id):
                self._remove_completed_task(bin_id)

    def _active_view(self, state):
        """Etat d'un collegue limite aux bacs encore actifs."""
        return {
            "iteration": state["iteration"],
            "bundle": [
                b for b in state["bundle"] if self._is_active_task(b)
            ],
            "path": [
                b for b in state["path"] if self._is_active_task(b)
            ],
            "winners": {
                b: w for b, w in state["winners"].items()
                if self._is_active_task(b)
            },
            "winning_bids": {
                b: v for b, v in state["winning_bids"].items()
                if self._is_active_task(b)
            }
        }

    @staticmethod
    def _same_bid(bid_a, bid_b):
        try:
            return math.isclose(
                float(bid_a), float(bid_b),
                rel_tol=1e-9, abs_tol=1e-9
            )
        except (TypeError, ValueError):
            return False

    def _state_agrees(self, owner_id, state):
        """
        Vrai si l'etat de owner_id a les memes gagnants et les memes
        offres que cet etat local, et si son bundle et son chemin
        contiennent exactement les bacs qu'il gagne.
        """
        my_winners = {
            b: w for b, w in self.cbba_winners.items()
            if self._is_active_task(b)
        }
        winners = state["winners"]

        if winners.keys() != my_winners.keys():
            return False

        for bin_id, winner in my_winners.items():
            if winners[bin_id] != winner:
                return False

            if not self._same_bid(
                state["winning_bids"].get(bin_id),
                self.cbba_winning_bids.get(bin_id)
            ):
                return False

        owned = {b for b, w in my_winners.items() if w == owner_id}

        return set(state["bundle"]) == owned and set(state["path"]) == owned

    def has_local_consensus(self):
        """
        Decision locale de convergence : un etat recent de chaque
        collegue (recu apres le dernier changement local), et tous
        sont d'accord avec cet etat.
        """
        if not self.active_peers <= self.fresh_peers:
            return False

        if not self._state_agrees(
            self.truck.truck_id, self._active_view(self.get_cbba_state())
        ):
            return False

        return all(
            self._state_agrees(
                peer_id, self._active_view(self.peer_states[peer_id])
            )
            for peer_id in self.active_peers
        )

    def _agreed_own_tasks(self):
        """Bacs de mon chemin que tous les collegues m'attribuent."""
        own_id = self.truck.truck_id

        return {
            bin_id for bin_id in self.cbba_path
            if self.cbba_winners.get(bin_id) == own_id
            and all(
                self.peer_states.get(peer_id, {}).get(
                    "winners", {}
                ).get(bin_id) == own_id
                for peer_id in self.active_peers
            )
        }

    def consensus_step(self):
        """
        Une iteration CBBA locale : fusion des etats recus, puis
        decision de convergence. Retourne un petit resume.
        """
        result = {
            "changed": False,
            "converged": self.local_converged,
            "confirmed_changed": False
        }

        if not self.truck.available:
            return result

        before_confirmed = set(self.confirmed_tasks)

        self._forget_inactive_tasks()

        other_states = [
            dict(self._active_view(self.peer_states[peer_id]),
                 sender_id=peer_id)
            for peer_id in sorted(self.active_peers)
            if peer_id in self.peer_states
        ]

        changed = self.merge_cbba_states(other_states)

        if changed:
            result["changed"] = True
            self.local_converged = False
            # Les etats recus avant ce changement ne comptent plus.
            self.fresh_peers = set()

            if self.episode_iterations < self.max_iterations_per_episode:
                self.episode_iterations += 1
                self.next_cbba_iteration()
            else:
                # Delai maximal : seules les taches que tous les
                # collegues m'attribuent deja sont confirmees.
                self.max_iterations_reached = True
                self.confirmed_tasks = self._agreed_own_tasks()

        elif self.has_local_consensus():
            self.local_converged = True
            self.confirmed_tasks = {
                bin_id for bin_id in self.cbba_path
                if self.cbba_winners.get(bin_id) == self.truck.truck_id
            }

        result["converged"] = self.local_converged
        result["confirmed_changed"] = (
            self.confirmed_tasks != before_confirmed
        )

        return result

    def apply_assigned_route(
        self,
        route,
        bin_agents,
        collect_unrequested=False
    ):
        """
        Scenarios autres que CBBA (main_cbba.py --scenario) : la
        tournee vient d'une Strategy (experiments/strategies.py) au
        lieu des encheres. Le camion la prend comme une route deja
        confirmee ; une mission commencee reste en tete.
        """
        self._remember_bin_agents(bin_agents)
        self.collect_unrequested = collect_unrequested
        own_id = self.truck.truck_id
        target = self.current_target_bin_id

        route = [
            bin_id for bin_id in route
            if bin_id in self._cbba_bin_agents and bin_id != target
        ]
        if target is not None:
            route = [target] + route

        self.cbba_bundle = list(route)
        self.cbba_path = list(route)
        self.cbba_winners = {bin_id: own_id for bin_id in route}
        self.cbba_winning_bids = {
            bin_id: 0.0 if bin_id == target else 1.0
            for bin_id in route
        }
        self.cbba_task_volumes = {
            bin_id: self.calculate_bin_volume(
                self._cbba_bin_agents[bin_id]
            )
            for bin_id in route
        }
        self.confirmed_tasks = set(route)
        self.local_converged = True
        self._normalize_cbba_lists()
        self._recalculate_cbba_planned_load()

        return list(self.cbba_path)

    def get_confirmed_tasks(self):
        """Taches confirmees encore dans le chemin de ce camion."""
        return {
            bin_id for bin_id in self.cbba_path
            if bin_id in self.confirmed_tasks
            or bin_id == self.current_target_bin_id
        }

    def get_confirmed_route(self):
        """Route confirmee, dans l'ordre du chemin (topic route)."""
        confirmed = self.get_confirmed_tasks()

        return [
            bin_id for bin_id in self.cbba_path
            if bin_id in confirmed
        ]

    # ==================================================
    # CBBA - FUSION DES ETATS
    # ==================================================

    def merge_cbba_states(self, received_states):
        """Fusionne les états en donnant la priorité aux missions démarrées.

        received_states : etats CBBA des autres camions. Chaque etat
        peut contenir "sender_id" ; sinon le proprietaire d'un bac est
        lu dans winners pour les bacs du bundle.

        Une mission déjà démarrée est signalée par une offre nulle (0.0)
        dans winning_bids et par la présence de la tâche dans path.
        Les offres ordinaires sont toujours comparées par leur valeur.
        """
        previous_winners = self.cbba_winners.copy()
        previous_bids = self.cbba_winning_bids.copy()
        previous_bundle = self.cbba_bundle.copy()
        previous_path = self.cbba_path.copy()
        previous_load = self.cbba_planned_load

        active_target = self.current_target_bin_id

        # Une mission en cours doit être annoncée comme engagée.
        if active_target is not None:
            self.cbba_winners[active_target] = self.truck.truck_id
            self.cbba_winning_bids[active_target] = 0.0
            if active_target not in self.cbba_bundle:
                self.cbba_bundle.insert(0, active_target)
            if active_target not in self.cbba_path:
                self.cbba_path.insert(0, active_target)
            self._remember_active_task_volume()

        # --------------------------------------------------
        # Autorite du proprietaire (correction des orphelins)
        # --------------------------------------------------
        # Une revendication "le camion k gagne le bac b" n'est
        # retenue que si elle vient du camion k lui-meme, c'est-a-dire
        # si b figure dans le bundle de son dernier etat publie.
        # Une information relayee par un tiers (ancienne copie de
        # winners) n'est plus utilisee : quand un camion libere un bac,
        # le bac redevient libre pour tous au tour suivant.
        # Comme le broker MQTT relie tous les camions (diametre 1),
        # le relais d'informations n'est pas necessaire.
        own_id = self.truck.truck_id
        claims_by_bin = {}

        def add_claim(bin_id, truck_id, bid, committed):
            claims_by_bin.setdefault(bin_id, []).append({
                "truck_id": truck_id,
                "bid": bid,
                "committed": committed
            })

        # 1. Revendications locales : le bundle de ce camion.
        for bin_id in self.cbba_bundle:
            if self.cbba_winners.get(bin_id) != own_id:
                continue

            try:
                bid = float(self.cbba_winning_bids.get(bin_id))
            except (TypeError, ValueError):
                continue

            if not math.isfinite(bid):
                continue

            add_claim(
                bin_id,
                own_id,
                bid,
                bin_id == active_target
            )

        # 2. Revendications des autres camions (leur propre bundle).
        if not isinstance(received_states, list):
            received_states = []

        for state in received_states:
            if not isinstance(state, dict):
                continue

            winners = state.get("winners", {})
            winning_bids = state.get("winning_bids", {})
            bundle = state.get("bundle", [])
            path = state.get("path", [])
            sender_id = state.get("sender_id")

            if (
                not isinstance(winners, dict)
                or not isinstance(winning_bids, dict)
                or not isinstance(bundle, list)
                or not isinstance(path, list)
            ):
                continue

            for bin_id in bundle:
                owner = winners.get(bin_id)

                if not isinstance(owner, str) or not owner:
                    continue

                # Le message doit parler de son propre emetteur.
                if sender_id is not None and owner != sender_id:
                    continue

                # Ce camion fait autorite sur ses propres bacs.
                if owner == own_id:
                    continue

                try:
                    bid = float(winning_bids.get(bin_id))
                except (TypeError, ValueError):
                    continue

                if not math.isfinite(bid):
                    continue

                add_claim(
                    bin_id,
                    owner,
                    bid,
                    bin_id in path and self._is_committed_bid(bid)
                )

        merged_winners = {}
        merged_bids = {}

        for bin_id, claims in claims_by_bin.items():
            committed_owners = sorted({
                claim["truck_id"]
                for claim in claims
                if claim["committed"]
            })

            # Si le bac possede deja une reservation, elle fait autorite.
            bin_agent = self._cbba_bin_agents.get(bin_id)
            reserved_owner = getattr(
                bin_agent, "assigned_truck_id", None
            ) if bin_agent is not None else None

            if committed_owners:
                if reserved_owner in committed_owners:
                    winner = reserved_owner
                else:
                    winner = committed_owners[0]

                merged_winners[bin_id] = winner
                merged_bids[bin_id] = 0.0
                continue

            best_claim = claims[0]
            for claim in claims[1:]:
                if self._bid_beats(
                    claim["bid"],
                    claim["truck_id"],
                    best_claim["bid"],
                    best_claim["truck_id"],
                    bin_id,
                    self._tie_salt()
                ):
                    best_claim = claim

            merged_winners[bin_id] = best_claim["truck_id"]
            merged_bids[bin_id] = best_claim["bid"]

        self.cbba_winners = merged_winners
        self.cbba_winning_bids = merged_bids

        # La mission locale déjà commencée reste dans le chemin.
        # Son propriétaire est choisi par la réservation / l'annonce engagée.
        if active_target is not None:
            bin_agent = self._cbba_bin_agents.get(active_target)
            reserved_owner = getattr(
                bin_agent, "assigned_truck_id", None
            ) if bin_agent is not None else None
            committed_owner = self.cbba_winners.get(active_target)

            if (
                committed_owner == self.truck.truck_id
                or reserved_owner == self.truck.truck_id
            ):
                self.cbba_winners[active_target] = self.truck.truck_id
                self.cbba_winning_bids[active_target] = 0.0
                if active_target not in self.cbba_bundle:
                    self.cbba_bundle.insert(0, active_target)
                if active_target not in self.cbba_path:
                    self.cbba_path.insert(0, active_target)

        # Si une tâche du bundle est perdue, les suivantes sont retirées
        # du bundle selon la règle CBBA. Une mission engagée est préservée.
        first_lost_index = None
        for index, bin_id in enumerate(self.cbba_bundle):
            if bin_id == active_target:
                continue
            if self.cbba_winners.get(bin_id) != self.truck.truck_id:
                first_lost_index = index
                break

        if first_lost_index is not None:
            removed_tasks = self.cbba_bundle[first_lost_index:]
            self.cbba_bundle = self.cbba_bundle[:first_lost_index]

            for bin_id in removed_tasks:
                if bin_id == active_target:
                    continue

                if self.cbba_winners.get(bin_id) == self.truck.truck_id:
                    self.cbba_winners.pop(bin_id, None)
                    self.cbba_winning_bids.pop(bin_id, None)

                self.cbba_task_volumes.pop(bin_id, None)

        # Le chemin contient uniquement les tâches dont ce camion est gagnant,
        # plus sa mission déjà engagée.
        self.cbba_path = [
            bin_id for bin_id in self.cbba_path
            if (
                bin_id == active_target
                or self.cbba_winners.get(bin_id) == self.truck.truck_id
            )
        ]

        self._normalize_cbba_lists()
        self._remember_active_task_volume()
        self._recalculate_cbba_planned_load()
        self.rebuild_cbba_bundle()

        return (
            previous_winners != self.cbba_winners
            or previous_bids != self.cbba_winning_bids
            or previous_bundle != self.cbba_bundle
            or previous_path != self.cbba_path
            or not math.isclose(
                previous_load,
                self.cbba_planned_load
            )
        )

    def next_cbba_iteration(self):
        self.cbba_iteration += 1

    # ==================================================
    # MISSION - DEMARRAGE
    # ==================================================

    def start_next_mission(self, confirmed_tasks=None):
        """
        Demarre la premiere tache du chemin.

        confirmed_tasks : si ce n'est pas None, seules les taches
        confirmees par le consensus (convergence atteinte ou delai
        maximal depasse) peuvent etre demarrees. Les autres restent
        dans le chemin en attente de confirmation.
        """
        if self.mission_status != "idle":
            return False

        for bin_id in list(self.cbba_path):
            if bin_id not in self.cbba_path:
                continue

            bin_agent = self._cbba_bin_agents.get(bin_id)

            if bin_agent is None:
                self._remove_completed_task(bin_id)
                continue

            # Ne pas démarrer une tâche si ce camion
            # n'est pas le gagnant connu du consensus.
            winner = self.cbba_winners.get(bin_id)

            if winner != self.truck.truck_id:
                if winner is None:
                    return False

                self._remove_completed_task(bin_id)
                continue

            if (
                not bin_agent.collectable
                and not self.collect_unrequested
            ):
                self._remove_completed_task(bin_id)
                continue

            if (
                confirmed_tasks is not None
                and bin_id not in confirmed_tasks
            ):
                continue

            assigned_truck = getattr(
                bin_agent,
                "assigned_truck_id",
                None
            )

            if assigned_truck is None:
                if not bin_agent.assign_to_truck(
                    self.truck.truck_id,
                    force=self.collect_unrequested
                ):
                    return False

            elif assigned_truck != self.truck.truck_id:
                self._remove_completed_task(bin_id)
                continue

            self.current_target_bin_id = bin_id
            self.mission_status = "moving"
            self.mission_distance_km = 0.0
            self._actuator_departures.append(bin_id)

            # 0.0 + présence dans path = mission déjà engagée.
            # Cette information est diffusée dans l'état MQTT CBBA.
            self.cbba_winners[bin_id] = self.truck.truck_id
            self.cbba_winning_bids[bin_id] = 0.0

            # La mission engagee passe en tete du chemin.
            self._normalize_cbba_lists()
            self._remember_active_task_volume()
            self._recalculate_cbba_planned_load()

            return True

        return False

    # ==================================================
    # MISSION - DEPLACEMENT
    # ==================================================

    def move_towards_target(self, delta_seconds=5.0):
        if self.mission_status != "moving":
            return False

        if delta_seconds <= 0:
            raise ValueError(
                "delta_seconds doit être strictement positif."
            )

        bin_agent = self._cbba_bin_agents.get(
            self.current_target_bin_id
        )

        if bin_agent is None:
            self._cancel_current_mission()
            return False

        target_position = self._get_bin_position(bin_agent)
        current_position = self._get_truck_position()

        remaining_distance = self._distance_between(
            current_position,
            target_position
        )

        if remaining_distance <= 0.001:
            self.truck.update_position(
                target_position[0],
                target_position[1]
            )
            return self._complete_current_collection()

        distance_to_move = (
            self.SPEED_KMH * delta_seconds / 3600
        )

        if distance_to_move >= remaining_distance:
            self.truck.update_position(
                target_position[0],
                target_position[1]
            )

            self.mission_distance_km += remaining_distance
            return self._complete_current_collection()

        ratio = distance_to_move / remaining_distance

        new_latitude = (
            current_position[0]
            + ratio * (target_position[0] - current_position[0])
        )

        new_longitude = (
            current_position[1]
            + ratio * (target_position[1] - current_position[1])
        )

        self.truck.update_position(
            new_latitude,
            new_longitude
        )

        self.mission_distance_km += distance_to_move
        return False

    # ==================================================
    # MISSION - COLLECTE
    # ==================================================

    def _complete_current_collection(self):
        bin_id = self.current_target_bin_id
        bin_agent = self._cbba_bin_agents.get(bin_id)

        if bin_agent is None:
            self._cancel_current_mission()
            return False

        volume = self.calculate_bin_volume(bin_agent)

        if volume <= 0:
            self._cancel_current_mission()
            # Tournee fixe : bac vide, rien a prendre, on passe.
            if self.collect_unrequested:
                self._remove_completed_task(bin_id)
            return False

        if volume > self.truck.remaining_capacity():
            self._cancel_current_mission()
            # Tournee fixe : le camion va se vider au depot puis
            # revient a ce bac (comme dans experiments/).
            if self.collect_unrequested and self.depot_position:
                self.mission_status = "returning"
            return False

        if not bin_agent.start_collection(self.truck.truck_id):
            self._cancel_current_mission()
            return False

        collected_volume = bin_agent.complete_collection(
            self.truck.truck_id
        )

        if collected_volume <= 0:
            self._cancel_current_mission()
            return False

        self.truck.load_waste(collected_volume)

        # La cible doit etre effacee AVANT le nettoyage : sinon
        # _normalize_cbba_lists remet le bac collecte en tete
        # du bundle et du chemin.
        self.current_target_bin_id = None
        self.mission_status = "idle"
        self.mission_completed_count += 1
        self.last_completed_bin_id = bin_id

        self._remove_completed_task(bin_id)

        return True

    def _cancel_current_mission(self):
        bin_id = self.current_target_bin_id

        if bin_id is not None:
            bin_agent = self._cbba_bin_agents.get(bin_id)

            if bin_agent is not None:
                bin_agent.release_assignment(self.truck.truck_id)

        self.current_target_bin_id = None
        self.mission_status = "idle"

        return True

    def revalidate_plan(self):
        """
        Reverifie le plan avec les donnees actuelles.

        Un bac planifie continue a se remplir : son volume peut
        depasser la place restante du camion. L'heure d'arrivee
        avance aussi avec l'horloge (horaires, T_max). On met donc
        a jour les volumes, puis on retire les dernieres taches
        tant que la tournee n'est plus faisable. Les bacs retires
        redeviennent libres pour les autres camions.
        Retourne la liste des bacs retires.
        """
        if not self.cbba_path or not self.truck.available:
            return []

        for bin_id in self.cbba_path:
            bin_agent = self._cbba_bin_agents.get(bin_id)

            if bin_agent is not None:
                self.cbba_task_volumes[bin_id] = (
                    self.calculate_bin_volume(bin_agent)
                )

        dropped = []

        while self.cbba_path:
            feasible, _ = self.check_route_feasibility(self.cbba_path)

            if feasible:
                break

            removable = [
                bin_id for bin_id in reversed(self.cbba_path)
                if bin_id != self.current_target_bin_id
            ]

            if not removable:
                break

            self._remove_completed_task(removable[0])
            dropped.append(removable[0])

        self._recalculate_cbba_planned_load()
        return dropped

    def fail(self):
        """
        Panne du camion : il devient indisponible, abandonne sa
        mission en cours et tous ses bacs planifies.
        Retourne la liste des bacs liberes.
        """
        released = list(self.cbba_path)

        if (
            self.current_target_bin_id is not None
            and self.current_target_bin_id not in released
        ):
            released.insert(0, self.current_target_bin_id)

        # Libere la reservation du bac vise (si la collecte
        # n'a pas commence).
        self._cancel_current_mission()

        for bin_id in released:
            bin_agent = self._cbba_bin_agents.get(bin_id)

            if bin_agent is not None:
                bin_agent.release_assignment(self.truck.truck_id)

        self.truck.available = False
        self.mission_status = "failed"
        self.local_converged = False
        self.confirmed_tasks = set()
        self.peer_states = {}

        self.cbba_bundle = []
        self.cbba_path = []
        self.cbba_winners = {}
        self.cbba_winning_bids = {}
        self.cbba_task_volumes = {}
        self.cbba_planned_load = 0.0

        return released

    def _remove_completed_task(self, bin_id):
        self.cbba_bundle = [
            task_id for task_id in self.cbba_bundle
            if task_id != bin_id
        ]

        self.cbba_path = [
            task_id for task_id in self.cbba_path
            if task_id != bin_id
        ]

        self.cbba_winners.pop(bin_id, None)
        self.cbba_winning_bids.pop(bin_id, None)
        self.cbba_task_volumes.pop(bin_id, None)

        self._normalize_cbba_lists()
        self._recalculate_cbba_planned_load()

    # ==================================================
    # MISSION - RETOUR AU DEPOT ET VIDAGE
    # ==================================================

    def needs_unloading(self):
        """
        Vrai si le camion, sans tournee en cours, transporte des
        dechets et ne peut plus prendre un bac plein.
        """

        if self.depot_position is None:
            return False

        if self.truck.current_load <= 0:
            return False

        if self.cbba_path or self.current_target_bin_id is not None:
            return False

        return (
            self.truck.remaining_capacity()
            < self.RETURN_CAPACITY_THRESHOLD_L
        )

    def is_at_depot(self):
        if self.depot_position is None:
            return False
        return self._distance_between(
            self._get_truck_position(), self.depot_position
        ) <= 0.001

    def return_to_depot(self):
        """
        Scenarios autres que CBBA : une tournee finit au depot (comme
        dans experiments/). Un camion libre, hors du depot ou charge,
        y retourne et se vide. Retourne True si le retour commence.
        """
        if (
            self.mission_status != "idle"
            or self.cbba_path
            or self.depot_position is None
            or not self.truck.available
        ):
            return False

        if self.is_at_depot() and self.truck.current_load <= 0:
            return False

        self.mission_status = "returning"
        return True

    def move_towards_depot(self, delta_seconds=5.0):
        """Rejoint le depot puis vide le camion."""

        if self.mission_status != "returning":
            return False

        current_position = self._get_truck_position()

        remaining_distance = self._distance_between(
            current_position,
            self.depot_position
        )

        distance_to_move = (
            self.SPEED_KMH * delta_seconds / 3600
        )

        if (
            remaining_distance <= 0.001
            or distance_to_move >= remaining_distance
        ):
            self.truck.update_position(
                self.depot_position[0],
                self.depot_position[1]
            )

            self.truck.unload_waste()
            self.unload_count += 1
            self.mission_status = "idle"

            return True

        ratio = distance_to_move / remaining_distance

        self.truck.update_position(
            current_position[0]
            + ratio * (
                self.depot_position[0] - current_position[0]
            ),
            current_position[1]
            + ratio * (
                self.depot_position[1] - current_position[1]
            )
        )

        return False

    def _advance_mission_core(self, delta_seconds, confirmed_tasks=None):
        if self.mission_status == "idle":
            self.start_next_mission(confirmed_tasks)

            if (
                self.mission_status == "idle"
                and self.needs_unloading()
            ):
                self.mission_status = "returning"

        if self.mission_status == "moving":
            return self.move_towards_target(delta_seconds)

        if self.mission_status == "returning":
            self.move_towards_depot(delta_seconds)
            return False

        return False

    def advance_mission(self, delta_seconds=5.0, confirmed_tasks=None):
        try:
            position_before = self._get_truck_position()
        except ValueError:
            position_before = None

        result = self._advance_mission_core(
            delta_seconds,
            confirmed_tasks
        )

        if position_before is not None:
            self.total_distance_km += self._distance_between(
                position_before,
                self._get_truck_position()
            )

        self._sync_actuator()
        return result

    def _sync_actuator(self):
        """L'actionneur est actif tant que le camion execute sa route."""
        if (
            self.truck.available
            and self.mission_status in ("moving", "returning")
        ):
            self.actuator.activate()
        else:
            self.actuator.deactivate()

    # ==================================================
    # RESUMES
    # ==================================================

    def pop_actuator_status(self):
        """
        Etat reel du camion apres la commande de tournee (section 6.2,
        point 7). Retourne None si rien n'a change depuis le dernier
        appel, sinon un dict avec les evenements :
        departed (parti vers un bac), collected (bac vide), returning
        (retour au depot), unloaded (camion vide), idle, failed.
        """
        self._sync_actuator()
        snapshot = (
            self.truck.available,
            self.mission_status,
            self.current_target_bin_id,
            self.mission_completed_count,
            self.unload_count
        )
        previous = self._last_actuator_snapshot
        departures = list(self._actuator_departures)
        self._actuator_departures = []

        if snapshot == previous and not departures:
            return None

        self._last_actuator_snapshot = snapshot
        events = []

        if not self.truck.available:
            events.append("failed")
        else:
            if departures:
                events.append("departed")
            if previous is not None:
                if self.mission_completed_count > previous[3]:
                    events.append("collected")
                if self.unload_count > previous[4]:
                    events.append("unloaded")
                if (
                    self.mission_status == "returning"
                    and previous[1] != "returning"
                ):
                    events.append("returning")

        if not events:
            events.append("idle" if self.mission_status == "idle"
                          else "departed" if self.mission_status == "moving"
                          else "returning")

        return {
            "events": events,
            "mission_status": self.mission_status,
            "target": self.current_target_bin_id,
            "departed_to": departures,
            "bin_id": (
                self.last_completed_bin_id
                if "collected" in events else None
            ),
            "load_l": float(self.truck.current_load),
            "route": self.get_confirmed_route(),
            "actuator_active": self.actuator.get_status()
        }

    def get_cbba_summary(self):
        return {
            "truck_id": self.truck.truck_id,
            "iteration": self.cbba_iteration,
            "bundle": self.cbba_bundle.copy(),
            "path": self.cbba_path.copy(),
            "winners": self.cbba_winners.copy(),
            "winning_bids": self.cbba_winning_bids.copy(),
            "planned_load_l": self.cbba_planned_load,
            "mission_status": self.mission_status,
            "current_target_bin_id": self.current_target_bin_id
        }

    def get_status(self):
        return {
            "agent_id": self.agent_id,
            "truck_id": self.truck.truck_id,
            "capacity": self.truck.capacity,
            "current_load": self.truck.current_load,
            "remaining_capacity": self.truck.remaining_capacity(),
            "available": self.truck.available,
            "latitude": self.truck.latitude,
            "longitude": self.truck.longitude,
            "current_day": self.current_day,
            "simulation_time": self.simulation_time,
            "cbba_bundle": self.cbba_bundle.copy(),
            "cbba_path": self.cbba_path.copy(),
            "cbba_iteration": self.cbba_iteration,
            "cbba_planned_load": self.cbba_planned_load,
            "mission_status": self.mission_status,
            "current_target_bin_id": self.current_target_bin_id,
            "mission_distance_km": self.mission_distance_km,
            "mission_completed_count": self.mission_completed_count,
            "total_distance_km": self.total_distance_km,
            "unload_count": self.unload_count
        }

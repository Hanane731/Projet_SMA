
from datetime import datetime
import math

from agents.base_agent import UtilityAgent
from agents.utility_function import UtilityFunction
from simulation.distance_calculator import DistanceCalculator
from knowledge.knowledge_base import KnowledgeBase


class TruckAgent(UtilityAgent):

    DAYS_IN_ENGLISH = [
        "Monday", "Tuesday", "Wednesday", "Thursday",
        "Friday", "Saturday", "Sunday"
    ]

    SPEED_KMH = 30.0

    def __init__(
        self,
        truck,
        knowledge_base=None,
        utility_function=None,
        current_day=None,
        simulation_time="08:00"
    ):
        self.truck = truck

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

        # Etat de la mission.
        self.mission_status = "idle"
        self.current_target_bin_id = None
        self.mission_distance_km = 0.0
        self.mission_completed_count = 0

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
            if agent.collection_requested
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
            current_time=self.simulation_time
        )

    def get_request_feasibility(self, bin_agent):
        if not self.truck.available:
            return False, "Camion indisponible"

        if not bin_agent.collection_requested:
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

        if not self.is_collection_time_allowed(bin_agent):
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

    def calculate_request_utility(self, bin_agent):
        bin_object = bin_agent.bin

        priority_info = self.knowledge_base.calculate_bin_priority(
            bin_id=bin_object.bin_id,
            current_day=self.current_day
        )

        return self.utility_model.calculate(
            priority_weight=priority_info["priority"],
            fill_level=bin_object.fill_level,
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
        if not route:
            return 0.0

        total_distance = 0.0
        previous_position = self._get_truck_position()

        for bin_id in route:
            bin_agent = bin_agents_by_id[bin_id]
            current_position = self._get_bin_position(bin_agent)

            total_distance += self._distance_between(
                previous_position,
                current_position
            )

            previous_position = current_position

        return total_distance

    def _calculate_insertion_distance(
        self,
        bin_agent,
        route,
        insertion_index,
        bin_agents_by_id
    ):
        new_position = self._get_bin_position(bin_agent)

        if insertion_index == 0:
            previous_position = self._get_truck_position()
        else:
            previous_bin = bin_agents_by_id[
                route[insertion_index - 1]
            ]
            previous_position = self._get_bin_position(previous_bin)

        distance_added = self._distance_between(
            previous_position,
            new_position
        )

        if insertion_index < len(route):
            next_bin = bin_agents_by_id[route[insertion_index]]
            next_position = self._get_bin_position(next_bin)

            distance_added += self._distance_between(
                new_position,
                next_position
            )

            distance_added -= self._distance_between(
                previous_position,
                next_position
            )

        return distance_added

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
            fill_level=bin_object.fill_level,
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

            if bin_id in self.cbba_winners:
                continue

            possible, _ = self.get_request_feasibility(bin_agent)

            if not possible:
                continue

            candidates.append({
                "bin_id": bin_id,
                "agent": bin_agent,
                "volume": float(
                    self.calculate_bin_volume(bin_agent)
                )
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
        return added_tasks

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
            "winning_bids": self.cbba_winning_bids.copy()
        }

    # ==================================================
    # CBBA - FUSION DES ETATS
    # ==================================================

    def merge_cbba_states(self, received_states):
        previous_winners = self.cbba_winners.copy()
        previous_bids = self.cbba_winning_bids.copy()
        previous_bundle = self.cbba_bundle.copy()
        previous_path = self.cbba_path.copy()
        previous_load = self.cbba_planned_load

        merged_winners = self.cbba_winners.copy()
        merged_bids = self.cbba_winning_bids.copy()

        for state in received_states:
            if not isinstance(state, dict):
                continue

            winners = state.get("winners", {})
            winning_bids = state.get("winning_bids", {})

            if (
                not isinstance(winners, dict)
                or not isinstance(winning_bids, dict)
            ):
                continue

            for bin_id, candidate_truck_id in winners.items():
                if (
                    not isinstance(bin_id, str)
                    or not isinstance(candidate_truck_id, str)
                ):
                    continue

                try:
                    candidate_bid = float(
                        winning_bids.get(bin_id)
                    )
                except (TypeError, ValueError):
                    continue

                if not math.isfinite(candidate_bid):
                    continue

                current_winner = merged_winners.get(bin_id)

                if current_winner is None:
                    merged_winners[bin_id] = candidate_truck_id
                    merged_bids[bin_id] = candidate_bid
                    continue

                try:
                    current_bid = float(merged_bids.get(bin_id))
                except (TypeError, ValueError):
                    current_bid = float("-inf")

                candidate_is_better = (
                    candidate_bid > current_bid
                    and not math.isclose(candidate_bid, current_bid)
                )

                candidate_wins_tie = (
                    math.isclose(candidate_bid, current_bid)
                    and candidate_truck_id < current_winner
                )

                if candidate_is_better or candidate_wins_tie:
                    merged_winners[bin_id] = candidate_truck_id
                    merged_bids[bin_id] = candidate_bid

        self.cbba_winners = merged_winners
        self.cbba_winning_bids = merged_bids

        # Une mission déjà commencée reste prioritaire localement.
        active_target = self.current_target_bin_id

        if active_target is not None:
            self.cbba_winners[active_target] = self.truck.truck_id

            if active_target not in self.cbba_winning_bids:
                self.cbba_winning_bids[active_target] = 0.0

            if active_target not in self.cbba_bundle:
                self.cbba_bundle.insert(0, active_target)

            if active_target not in self.cbba_path:
                self.cbba_path.insert(0, active_target)

            self._remember_active_task_volume()

        # Dès qu'une tâche du bundle est perdue,
        # les tâches suivantes du bundle sont libérées.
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

        # Le chemin ne conserve que les tâches gagnées par ce camion.
        self.cbba_path = [
            bin_id
            for bin_id in self.cbba_path
            if (
                bin_id == active_target
                or self.cbba_winners.get(bin_id) == self.truck.truck_id
            )
        ]

        self._normalize_cbba_lists()
        self._remember_active_task_volume()
        self._recalculate_cbba_planned_load()

        # Ajouter les tâches encore disponibles après la fusion.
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

    def start_next_mission(self):
        if self.mission_status != "idle":
            return False

        while self.cbba_path:
            bin_id = self.cbba_path[0]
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

            if not bin_agent.collection_requested:
                self._remove_completed_task(bin_id)
                continue

            assigned_truck = getattr(
                bin_agent,
                "assigned_truck_id",
                None
            )

            if assigned_truck is None:
                if not bin_agent.assign_to_truck(
                    self.truck.truck_id
                ):
                    return False

            elif assigned_truck != self.truck.truck_id:
                self._remove_completed_task(bin_id)
                continue

            self.current_target_bin_id = bin_id
            self.mission_status = "moving"
            self.mission_distance_km = 0.0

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
            return False

        if volume > self.truck.remaining_capacity():
            self._cancel_current_mission()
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

        self._remove_completed_task(bin_id)

        self.current_target_bin_id = None
        self.mission_status = "idle"
        self.mission_completed_count += 1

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

    def advance_mission(self, delta_seconds=5.0):
        if self.mission_status == "idle":
            self.start_next_mission()

        if self.mission_status == "moving":
            return self.move_towards_target(delta_seconds)

        return False

    # ==================================================
    # RESUMES
    # ==================================================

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
            "mission_completed_count": self.mission_completed_count
        }

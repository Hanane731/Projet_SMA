
import math


class CBBAConsensus:
    """
    Gestion du consensus CBBA asynchrone.

    - Ne bloque pas en attendant tous les camions.
    - Conserve les derniers etats recus.
    - Accepte les nouvelles demandes sans reinitialiser
      les affectations existantes.
    - Ignore les anciennes informations concernant
      les taches deja collectees.
    - Verifie les affectations avant de declarer
      la convergence.
    """

    def __init__(self, truck_agents, max_iterations=20):

        if not truck_agents:
            raise ValueError(
                "Au moins un TruckAgent est necessaire."
            )

        if max_iterations <= 0:
            raise ValueError(
                "max_iterations doit etre positif."
            )

        self.truck_agents = truck_agents
        self.max_iterations = max_iterations

        self.current_iteration = 0
        self.converged = False
        self.max_iterations_reached = False

        self.expected_trucks = {
            agent.truck.truck_id
            for agent in truck_agents
        }

        if len(self.expected_trucks) != len(truck_agents):
            raise ValueError(
                "Chaque camion doit avoir un identifiant unique."
            )

        # Dernier etat connu de chaque camion.
        self.latest_states = {}

        # Bacs connus par le systeme.
        self.bin_agents_by_id = {}

        # Bacs dont la collecte est terminee.
        self.completed_task_ids = set()

        self.processed_messages = 0

    # =============================================
    # COPIE D'UN ETAT CBBA
    # =============================================

    def _copy_state(self, state):

        return {
            "iteration": state["iteration"],
            "bundle": list(state["bundle"]),
            "path": list(state["path"]),
            "winners": dict(state["winners"]),
            "winning_bids": dict(state["winning_bids"])
        }

    # =============================================
    # SIGNATURE D'UN ETAT
    # =============================================

    def _get_state_signature(self, state):

        return (
            state["iteration"],
            tuple(state["bundle"]),
            tuple(state["path"]),
            tuple(sorted(state["winners"].items())),
            tuple(sorted(state["winning_bids"].items()))
        )

    # =============================================
    # INITIALISATION
    # =============================================

    def initialize(self, bin_agents):

        print("\n========== INITIALISATION CBBA ==========")

        self.latest_states = {}
        self.processed_messages = 0
        self.completed_task_ids = set()

        self.bin_agents_by_id = {
            agent.bin.bin_id: agent
            for agent in bin_agents
        }

        self.current_iteration = 0
        self.converged = False
        self.max_iterations_reached = False

        for agent in self.truck_agents:

            agent.reset_cbba_state()

            bundle = agent.build_cbba_bundle(bin_agents)

            print(
                f"{agent.truck.truck_id} propose : {bundle}"
            )

    # =============================================
    # AJOUT DE NOUVELLES DEMANDES
    # =============================================

    def add_new_tasks(self, bin_agents):
        """
        Ajoute de nouvelles demandes sans supprimer
        les derniers etats connus des autres camions.

        Les camions peuvent proposer de nouvelles taches
        meme lorsqu'ils sont en deplacement.
        """

        self.bin_agents_by_id = {
            agent.bin.bin_id: agent
            for agent in bin_agents
        }

        active_bin_ids = {
            agent.bin.bin_id
            for agent in bin_agents
            if agent.collection_requested
        }

        # Un bac peut faire une nouvelle demande
        # apres une collecte precedente.
        self.completed_task_ids.difference_update(
            active_bin_ids
        )

        added_by_truck = {}
        any_new_task = False

        for agent in self.truck_agents:

            added_tasks = agent.add_new_tasks(bin_agents)

            added_by_truck[agent.truck.truck_id] = added_tasks

            if added_tasks:
                any_new_task = True

        if any_new_task:

            self.converged = False
            self.max_iterations_reached = False

            print(
                "\n========== NOUVELLES DEMANDES CBBA =========="
            )

            for truck_id, tasks in added_by_truck.items():

                if tasks:
                    print(f"{truck_id} propose : {tasks}")

        return added_by_truck

    # =============================================
    # LIBERATION D'UNE TACHE TERMINEE
    # =============================================

    def release_completed_task(self, bin_id):
        """
        Supprime une tache terminee des camions
        et des derniers etats memorises.
        """

        self.completed_task_ids.add(bin_id)

        for agent in self.truck_agents:

            agent._remove_completed_task(bin_id)

        # Nettoyer les etats MQTT memorises.
        for message in self.latest_states.values():

            state = message["value"]

            state["bundle"] = [
                task_id
                for task_id in state["bundle"]
                if task_id != bin_id
            ]

            state["path"] = [
                task_id
                for task_id in state["path"]
                if task_id != bin_id
            ]

            state["winners"].pop(bin_id, None)
            state["winning_bids"].pop(bin_id, None)

        self.converged = False

    # =============================================
    # VALIDATION D'UN MESSAGE
    # =============================================

    def _is_valid_message(self, message):

        if not isinstance(message, dict):
            return False

        sender_id = message.get("sender_id")
        state = message.get("value")

        if sender_id not in self.expected_trucks:
            return False

        if not isinstance(state, dict):
            return False

        iteration = state.get("iteration")

        if not isinstance(iteration, int):
            return False

        if isinstance(iteration, bool) or iteration < 0:
            return False

        if not isinstance(state.get("bundle"), list):
            return False

        if not isinstance(state.get("path"), list):
            return False

        if not isinstance(state.get("winners"), dict):
            return False

        if not isinstance(state.get("winning_bids"), dict):
            return False

        for bin_id in state["bundle"] + state["path"]:

            if not isinstance(bin_id, str):
                return False

        for bin_id, winner_id in state["winners"].items():

            if not isinstance(bin_id, str):
                return False

            if winner_id not in self.expected_trucks:
                return False

            if bin_id not in state["winning_bids"]:
                return False

            try:
                bid = float(
                    state["winning_bids"][bin_id]
                )
            except (TypeError, ValueError):
                return False

            if not math.isfinite(bid):
                return False

        for bid in state["winning_bids"].values():

            try:
                numeric_bid = float(bid)
            except (TypeError, ValueError):
                return False

            if not math.isfinite(numeric_bid):
                return False

        return True

    # =============================================
    # NETTOYAGE DES TACHES TERMINEES D'UN ETAT
    # =============================================

    def _remove_completed_tasks_from_state(self, state):

        completed = self.completed_task_ids

        state["bundle"] = [
            bin_id
            for bin_id in state["bundle"]
            if bin_id not in completed
        ]

        state["path"] = [
            bin_id
            for bin_id in state["path"]
            if bin_id not in completed
        ]

        for bin_id in completed:

            state["winners"].pop(bin_id, None)
            state["winning_bids"].pop(bin_id, None)

    # =============================================
    # ENREGISTREMENT DES NOUVEAUX ETATS
    # =============================================

    def update_received_states(self, received_messages):
        """
        Enregistre les derniers etats disponibles.

        Un ancien message est ignore.
        Un changement de contenu est accepte meme
        si le numero d'iteration est identique.
        """

        updated_senders = set()

        for message in received_messages:

            if not self._is_valid_message(message):
                continue

            sender_id = message["sender_id"]

            state = self._copy_state(
                message["value"]
            )

            self._remove_completed_tasks_from_state(
                state
            )

            previous_message = self.latest_states.get(
                sender_id
            )

            if previous_message is not None:

                previous_state = previous_message["value"]

                if (
                    state["iteration"]
                    < previous_state["iteration"]
                ):
                    continue

                previous_signature = (
                    self._get_state_signature(previous_state)
                )

                new_signature = (
                    self._get_state_signature(state)
                )

                if previous_signature == new_signature:
                    continue

            self.latest_states[sender_id] = {
                "sender_id": sender_id,
                "value": state
            }

            updated_senders.add(sender_id)
            self.processed_messages += 1

        return updated_senders

    # =============================================
    # VERIFICATION DES AFFECTATIONS
    # =============================================

    def _has_valid_active_assignments(self):
        """
        Verifie que chaque demande active possede :
        - un seul camion gagnant ;
        - une tache presente dans son chemin ;
        - aucune duplication dans les chemins.
        """

        active_bin_ids = {
            bin_id
            for bin_id, bin_agent
            in self.bin_agents_by_id.items()
            if (
                bin_agent.collection_requested
                and bin_id not in self.completed_task_ids
            )
        }

        if not active_bin_ids:
            return True

        agents_by_id = {
            agent.truck.truck_id: agent
            for agent in self.truck_agents
        }

        for bin_id in active_bin_ids:

            declared_winners = set()

            for agent in self.truck_agents:

                winner_id = agent.cbba_winners.get(bin_id)

                if winner_id is not None:
                    declared_winners.add(winner_id)

            if len(declared_winners) != 1:
                return False

            winner_id = next(iter(declared_winners))

            winner_agent = agents_by_id.get(winner_id)

            if winner_agent is None:
                return False

            if bin_id not in winner_agent.cbba_path:
                return False

            path_owners = [
                agent.truck.truck_id
                for agent in self.truck_agents
                if bin_id in agent.cbba_path
            ]

            if path_owners != [winner_id]:
                return False

            bin_agent = self.bin_agents_by_id[bin_id]

            assigned_truck_id = bin_agent.assigned_truck_id

            if (
                assigned_truck_id is not None
                and assigned_truck_id != winner_id
            ):
                return False

        return True

    # =============================================
    # VERIFICATION DE LA CONVERGENCE
    # =============================================

    def _check_convergence(self):
        """
        La convergence exige :
        - les etats des quatre camions ;
        - des etats suffisamment recents ;
        - des affectations actives coherentes.
        """

        all_trucks_known = (
            set(self.latest_states.keys())
            == self.expected_trucks
        )

        if not all_trucks_known:
            return False

        for message in self.latest_states.values():

            if (
                message["value"]["iteration"]
                < self.current_iteration
            ):
                return False

        if not self._has_valid_active_assignments():
            return False

        return True

    # =============================================
    # TRAITEMENT ASYNCHRONE DES ETATS
    # =============================================

    def process_received_states(self, received_messages):
        """
        Traite les messages disponibles sans attendre
        les reponses de tous les camions.
        """

        updated_senders = self.update_received_states(
            received_messages
        )

        # CORRECTION :
        # Meme sans nouveau message MQTT, on verifie
        # si les derniers etats connus permettent
        # maintenant de confirmer la convergence.
        if not updated_senders:

            self.converged = self._check_convergence()

            if self.converged:

                print(
                    "\nCBBA : consensus stable et affectations "
                    "coherentes."
                )

            return {
                "updated": False,
                "changed": False,
                "converged": self.converged,
                "received_trucks": set(
                    self.latest_states.keys()
                ),
                "max_iterations_reached":
                    self.max_iterations_reached
            }

        any_change = False

        known_states = list(
            self.latest_states.values()
        )

        for agent in self.truck_agents:

            own_id = agent.truck.truck_id

            other_states = [
                message["value"]
                for message in known_states
                if message["sender_id"] != own_id
            ]

            if not other_states:
                continue

            changed = agent.merge_cbba_states(
                other_states
            )

            if changed:
                any_change = True

        if any_change:

            self.converged = False

            if self.current_iteration < self.max_iterations:

                self.current_iteration += 1

                for agent in self.truck_agents:
                    agent.next_cbba_iteration()

                print(
                    "\nCBBA : les affectations ont evolue. "
                    "Les nouveaux etats doivent etre publies."
                )

            else:

                self.max_iterations_reached = True

                print(
                    "\nCBBA : nombre maximal d'iterations atteint. "
                    "Le consensus n'est pas encore confirme."
                )

        else:

            self.converged = self._check_convergence()

            if self.converged:

                print(
                    "\nCBBA : consensus stable et affectations "
                    "coherentes."
                )

        return {
            "updated": True,
            "changed": any_change,
            "converged": self.converged,
            "received_trucks": set(
                self.latest_states.keys()
            ),
            "max_iterations_reached":
                self.max_iterations_reached
        }

    # =============================================
    # COMPATIBILITE AVEC L'ANCIENNE METHODE
    # =============================================

    def execute_round(self, received_messages):

        result = self.process_received_states(
            received_messages
        )

        return result["converged"]

    # =============================================
    # AFFECTATIONS FINALES
    # =============================================

    def get_final_assignments(self):

        assignments = {}

        for agent in self.truck_agents:

            truck_id = agent.truck.truck_id
            winning_bins = []

            for bin_id in agent.cbba_path:

                if bin_id in self.completed_task_ids:
                    continue

                if agent.cbba_winners.get(bin_id) != truck_id:
                    continue

                if bin_id in winning_bins:
                    continue

                winning_bins.append(bin_id)

            assignments[truck_id] = winning_bins

        return assignments

    # =============================================
    # RESUME DU CONSENSUS
    # =============================================

    def get_summary(self):

        return {
            "converged": self.converged,
            "iterations": self.current_iteration,
            "max_iterations": self.max_iterations,
            "max_iterations_reached":
                self.max_iterations_reached,
            "known_trucks": sorted(
                self.latest_states.keys()
            ),
            "expected_trucks": sorted(
                self.expected_trucks
            ),
            "processed_messages": self.processed_messages,
            "completed_tasks": sorted(
                self.completed_task_ids
            ),
            "assignments": self.get_final_assignments()
        }

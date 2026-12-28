import math


class CBBAConsensus:
    """
    Observateur PASSIF du consensus CBBA (point D).

    Le consensus est distribue : chaque TruckAgent publie son etat
    sur MQTT avec son propre client, recoit l'etat des autres, les
    fusionne lui-meme et decide seul de la convergence (voir
    TruckAgent.consensus_step). Il n'y a pas de planificateur central.

    Cet objet ne lit pas la memoire des camions et ne les commande
    pas. Il ecoute seulement les messages MQTT publies sur
    fleet/consensus/state/+ et sma/agent/+/statut pour :
    - detecter que tous les camions ont converge vers les memes
      gagnants (metrique et log) ;
    - compter les iterations de chaque episode ;
    - suivre les pannes et la reattribution des bacs.
    """

    def __init__(self, truck_ids, max_iterations_per_episode=20):

        truck_ids = list(truck_ids)

        if not truck_ids:
            raise ValueError("Au moins un camion est necessaire.")

        if len(set(truck_ids)) != len(truck_ids):
            raise ValueError(
                "Chaque camion doit avoir un identifiant unique."
            )

        if max_iterations_per_episode <= 0:
            raise ValueError(
                "max_iterations_per_episode doit etre positif."
            )

        # Limite appliquee par chaque camion a chaque episode.
        # Elle est rappelee ici pour le resume.
        self.max_iterations_per_episode = max_iterations_per_episode

        self.expected_trucks = set(truck_ids)

        # Dernier etat publie par chaque camion (lu sur MQTT).
        self.latest_states = {}
        self.processed_messages = 0

        self.converged = False
        self.max_iterations_reached = False

        # Un episode est ouvert des qu'un camion annonce qu'il
        # n'a pas (ou plus) converge.
        self._episode_open = True

        # Iterations de chaque episode qui a converge (au moins
        # une iteration). Les episodes sans negociation sont
        # comptes a part.
        self.convergence_history = []
        self.trivial_episodes = 0

        # Pannes vues par LWT.
        self.failed_trucks = set()
        self.failure_events = []
        self._pending_failure_event = None

        # Routes confirmees annoncees par les camions.
        self.confirmed_assignments = {
            truck_id: [] for truck_id in self.expected_trucks
        }

    # =============================================
    # LECTURE DES MESSAGES MQTT
    # =============================================

    @staticmethod
    def _is_valid_state(state):

        if not isinstance(state, dict):
            return False

        iteration = state.get("iteration")

        if (
            not isinstance(iteration, int)
            or isinstance(iteration, bool)
            or iteration < 0
        ):
            return False

        return (
            isinstance(state.get("bundle"), list)
            and isinstance(state.get("path"), list)
            and isinstance(state.get("winners"), dict)
            and isinstance(state.get("winning_bids"), dict)
        )

    def observe(self, messages):
        """
        Enregistre les etats CBBA recus sur MQTT, puis verifie
        la convergence globale. Retourne converged.
        """

        for message in messages:

            if not isinstance(message, dict):
                continue

            sender_id = message.get("sender_id")
            state = message.get("value")

            if sender_id not in self.expected_trucks:
                continue

            if not self._is_valid_state(state):
                continue

            previous = self.latest_states.get(sender_id)

            if (
                previous is not None
                and state["iteration"] < previous["iteration"]
            ):
                continue

            self.latest_states[sender_id] = state
            self.processed_messages += 1

            if not state.get("converged", False):
                self._episode_open = True
                self.converged = False

        self._check_convergence()

        return self.converged

    # =============================================
    # CONVERGENCE GLOBALE (VUE DE L'OBSERVATEUR)
    # =============================================

    @staticmethod
    def _same_bid(bid_a, bid_b):

        try:
            return math.isclose(
                float(bid_a), float(bid_b),
                rel_tol=1e-9, abs_tol=1e-9
            )
        except (TypeError, ValueError):
            return False

    def _states_agree(self):
        """
        Tous les camions publient les memes gagnants et les memes
        offres, et chaque bac est dans le bundle et le chemin de
        son seul gagnant.
        """

        states = [
            self.latest_states[truck_id]
            for truck_id in sorted(self.expected_trucks)
        ]
        reference = states[0]

        for state in states[1:]:

            if state["winners"] != reference["winners"]:
                return False

            for bin_id in reference["winners"]:
                if not self._same_bid(
                    state["winning_bids"].get(bin_id),
                    reference["winning_bids"].get(bin_id)
                ):
                    return False

        for truck_id in self.expected_trucks:

            state = self.latest_states[truck_id]
            owned = {
                bin_id
                for bin_id, winner in reference["winners"].items()
                if winner == truck_id
            }

            if set(state["bundle"]) != owned:
                return False

            if set(state["path"]) != owned:
                return False

        return True

    def _check_convergence(self):

        self.max_iterations_reached = any(
            state.get("max_iterations_reached", False)
            for truck_id, state in self.latest_states.items()
            if truck_id in self.expected_trucks
        )

        if set(self.latest_states) != self.expected_trucks:
            self.converged = False
            return False

        all_converged = all(
            self.latest_states[truck_id].get("converged", False)
            for truck_id in self.expected_trucks
        )

        self.converged = all_converged and self._states_agree()

        if self.converged:
            self._on_convergence()

        return self.converged

    def get_episode_iterations(self):
        """
        Iterations de l'episode en cours : le plus grand nombre
        d'iterations annonce par un camion.
        """

        return max(
            (
                state.get("episode_iterations", 0)
                for truck_id, state in self.latest_states.items()
                if truck_id in self.expected_trucks
            ),
            default=0
        )

    @property
    def total_iterations(self):
        """Iterations cumulees sur tous les episodes."""

        current = (
            self.get_episode_iterations()
            if self._episode_open else 0
        )

        return sum(self.convergence_history) + current

    def _on_convergence(self):

        self.confirmed_assignments = {
            truck_id: list(
                self.latest_states[truck_id].get("confirmed", [])
            )
            for truck_id in self.expected_trucks
        }

        if not self._episode_open:
            return

        self._episode_open = False
        iterations = self.get_episode_iterations()

        if iterations > 0:
            self.convergence_history.append(iterations)
        else:
            self.trivial_episodes += 1

        print(
            f"\nObservateur CBBA : tous les camions ont converge "
            f"({iterations} iteration(s))."
        )

        event = self._pending_failure_event

        if event is not None:

            winners = self.latest_states[
                sorted(self.expected_trucks)[0]
            ]["winners"]

            event["iterations_to_reassign"] = iterations
            event["reassigned_to"] = {
                bin_id: winners.get(bin_id)
                for bin_id in event["released_bins"]
            }
            self._pending_failure_event = None

            print(
                f"Observateur CBBA : reattribution apres la panne "
                f"de {event['truck_id']} en {iterations} "
                f"iteration(s) : {event['reassigned_to']}"
            )

    # =============================================
    # PANNE D'UN CAMION (LWT OBSERVE)
    # =============================================

    def record_failure(self, truck_id, reason="LWT offline"):
        """
        Note la panne d'un camion annoncee par son LWT. Les bacs
        liberes sont lus dans son dernier etat publie. Ce sont les
        camions eux-memes qui les reattribuent.
        """

        if truck_id not in self.expected_trucks:
            return []

        last_state = self.latest_states.get(truck_id) or {}
        released = list(last_state.get("path", []))

        self.expected_trucks.discard(truck_id)
        self.failed_trucks.add(truck_id)
        self.confirmed_assignments.pop(truck_id, None)

        # Il faut de nouveaux etats des camions restants.
        self.latest_states = {}
        self._episode_open = True
        self.converged = False

        event = {
            "truck_id": truck_id,
            "reason": reason,
            "released_bins": released,
            "iterations_to_reassign": None,
            "reassigned_to": None
        }

        self.failure_events.append(event)
        self._pending_failure_event = event

        print(
            f"\nObservateur CBBA : panne de {truck_id} ({reason}). "
            f"Bacs a reattribuer : {released}. "
            f"Camions restants : {sorted(self.expected_trucks)}"
        )

        return released

    # =============================================
    # RESULTATS
    # =============================================

    def get_final_assignments(self):
        """Chemin publie par chaque camion (bacs qu'il gagne)."""

        assignments = {}

        for truck_id in sorted(self.expected_trucks):

            state = self.latest_states.get(truck_id)

            if state is None:
                assignments[truck_id] = []
                continue

            assignments[truck_id] = [
                bin_id for bin_id in state["path"]
                if state["winners"].get(bin_id) == truck_id
            ]

        return assignments

    def get_summary(self):

        return {
            "converged": self.converged,
            "episode_status": (
                "converge" if self.converged
                else "delai maximal atteint"
                if self.max_iterations_reached
                else "episode ouvert, en attente de negociation"
            ),
            "total_iterations": self.total_iterations,
            "episode_iterations": self.get_episode_iterations(),
            "convergence_history": list(self.convergence_history),
            "trivial_episodes": self.trivial_episodes,
            "failed_trucks": sorted(self.failed_trucks),
            "max_iterations_per_episode":
                self.max_iterations_per_episode,
            "max_iterations_reached": self.max_iterations_reached,
            "known_trucks": sorted(self.latest_states),
            "expected_trucks": sorted(self.expected_trucks),
            "processed_messages": self.processed_messages,
            "assignments": self.get_final_assignments(),
            "confirmed_assignments": {
                truck_id: list(bin_ids)
                for truck_id, bin_ids
                in self.confirmed_assignments.items()
            }
        }
 
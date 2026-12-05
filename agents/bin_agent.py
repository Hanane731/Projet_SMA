
from agents.base_agent import Agent
from models.sensor import Sensor


class BinAgent(Agent):

    COLLECTION_THRESHOLD = 80

    def __init__(self, bin_object):
        super().__init__(f"Agent_{bin_object.bin_id}")

        self.bin = bin_object

        # Capteur associe au bac.
        self.sensor = Sensor(
            sensor_id=f"Sensor_{bin_object.bin_id}",
            bin_object=bin_object
        )

        # Etat de la demande.
        self.collection_requested = False
        self.alert_pending = False

        # Gestion de la mission.
        self.assigned_truck_id = None
        self.collection_in_progress = False

    def perceive(self):
        """Lit le niveau de remplissage du bac."""
        return self.sensor.measure_fill_level()

    def decide(self):
        """Detecte une nouvelle demande de collecte."""

        previous_request = self.collection_requested
        fill_level = self.perceive()

        self.collection_requested = (
            fill_level >= self.COLLECTION_THRESHOLD
        )

        if self.collection_requested and not previous_request:
            self.alert_pending = True

        elif not self.collection_requested:
            self.alert_pending = False

        return self.collection_requested

    def mark_alert_published(self):
        """Confirme la publication de l'alerte MQTT."""
        self.alert_pending = False

    def assign_to_truck(self, truck_id):
        """Enregistre le camion auquel le bac est affecte."""

        if not self.collection_requested:
            return False

        if self.collection_in_progress:
            return False

        if self.assigned_truck_id is not None:
            return False

        self.assigned_truck_id = truck_id
        return True

    def start_collection(self, truck_id):
        """Signale que le camion commence la collecte."""

        if self.assigned_truck_id != truck_id:
            return False

        if self.collection_in_progress:
            return False

        self.collection_in_progress = True
        return True

    def complete_collection(self, truck_id):
        """
        Termine la collecte et remet le niveau du bac a zero.

        Retourne le volume effectivement collecte.
        """

        if self.assigned_truck_id != truck_id:
            return 0.0

        if not self.collection_in_progress:
            return 0.0

        collected_volume = (
            self.bin.capacity
            * self.bin.fill_level
            / 100
        )

        self.bin.update_fill_level(0)

        self.collection_requested = False
        self.alert_pending = False

        self.assigned_truck_id = None
        self.collection_in_progress = False

        return collected_volume

    def release_assignment(self, truck_id):
        """
        Libere une affectation si la collecte n'a pas commence.
        """

        if self.assigned_truck_id != truck_id:
            return False

        if self.collection_in_progress:
            return False

        self.assigned_truck_id = None
        return True

    def get_status(self):
        """Retourne l'etat actuel du BinAgent."""

        return {
            "agent_id": self.agent_id,
            "bin_id": self.bin.bin_id,
            "sensor_id": self.sensor.sensor_id,
            "fill_level": self.perceive(),
            "collection_requested": self.collection_requested,
            "alert_pending": self.alert_pending,
            "assigned_truck_id": self.assigned_truck_id,
            "collection_in_progress": self.collection_in_progress
        }

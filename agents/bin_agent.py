
from agents.base_agent import Agent
from models.sensor import Sensor


class BinAgent(Agent):

    COLLECTION_THRESHOLD = 80

    # Collecte groupee : un bac deja assez plein (>= 60 %) peut etre
    # vide avec un bac urgent (>= 80 %) de son quartier, pour
    # eviter un nouveau trajet quelques heures plus tard.
    GROUPED_THRESHOLD = 60

    # Modele de remplissage (prevision) : vitesse lissee en %/h.
    FILL_RATE_SMOOTHING = 0.3

    # Un bac a 100 % deborde (le niveau simule est plafonne a 100).
    OVERFLOW_LEVEL = 100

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
        # Bac pris en collecte groupee (pas une demande urgente).
        self.grouped = False

        # Gestion de la mission.
        self.assigned_truck_id = None
        self.collection_in_progress = False

        # Metriques (question 3 du cahier des charges).
        # overflow_count : nombre de debordements (passages a 100 %).
        # overflow_steps : nombre de cycles passes en debordement.
        # collected_fill_levels : remplissage (%) au moment de
        # chaque collecte.
        self.overflowing = False
        self.overflow_count = 0
        self.overflow_steps = 0
        self.collected_fill_levels = []

        # Modele interne S_t = Model(S_t-1, O_t, A_t-1) : vitesse de
        # remplissage estimee (%/h), utilisee pour la prevision.
        self.fill_rate = 0.0
        self._last_fill_level = None

    def perceive(self):
        """Lit le niveau de remplissage du bac."""
        return self.sensor.measure_fill_level()

    def decide(self):
        """Detecte une nouvelle demande de collecte."""

        previous_request = self.collection_requested
        fill_level = self.perceive()

        self._update_overflow(fill_level)

        self.collection_requested = (
            fill_level >= self.COLLECTION_THRESHOLD
        )

        if self.collection_requested:
            # Devenu urgent : ce n'est plus une collecte groupee.
            self.grouped = False

        if self.collection_requested and not previous_request:
            self.alert_pending = True

        elif not self.collection_requested:
            self.alert_pending = False

        return self.collection_requested

    def update_fill_model(self, elapsed_minutes):
        """
        Met a jour la vitesse de remplissage estimee a partir de la
        nouvelle mesure (lissage exponentiel). Une baisse du niveau
        vient d'une collecte (action A_t-1) : elle ne compte pas
        comme une vitesse. Retourne la vitesse estimee (%/h).
        """
        level = self.bin.fill_level

        if (
            self._last_fill_level is not None
            and elapsed_minutes > 0
            and level >= self._last_fill_level
        ):
            observed = (
                (level - self._last_fill_level) * 60.0 / elapsed_minutes
            )
            alpha = self.FILL_RATE_SMOOTHING
            self.fill_rate = alpha * observed + (1 - alpha) * self.fill_rate

        self._last_fill_level = level
        return self.fill_rate

    def predicted_fill(self, minutes_ahead):
        """Remplissage prevu (%) dans minutes_ahead minutes."""
        return min(
            100.0,
            self.bin.fill_level
            + self.fill_rate * max(0.0, minutes_ahead) / 60.0
        )

    def _update_overflow(self, fill_level):
        """Compte un nouveau debordement et sa duree."""

        if fill_level >= self.OVERFLOW_LEVEL:

            if not self.overflowing:
                self.overflow_count += 1

            self.overflowing = True
            self.overflow_steps += 1

        else:
            self.overflowing = False

    def mark_alert_published(self):
        """Confirme la publication de l'alerte MQTT."""
        self.alert_pending = False

    @property
    def collectable(self):
        """Le bac peut etre planifie : demande urgente ou groupee."""
        return self.collection_requested or self.grouped

    def set_grouped(self, flag):
        """
        Collecte groupee (regle de la ville) : seulement pour un bac
        sans demande urgente et rempli a GROUPED_THRESHOLD au moins.
        """
        self.grouped = bool(
            flag
            and not self.collection_requested
            and self.bin.fill_level >= self.GROUPED_THRESHOLD
        )
        return self.grouped

    def assign_to_truck(self, truck_id, force=False):
        """
        Enregistre le camion auquel le bac est affecte.
        force : tournee fixe, le bac est vide meme sans demande.
        """

        if not self.collectable and not force:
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

        self.collected_fill_levels.append(self.bin.fill_level)

        self.bin.update_fill_level(0)
        self.overflowing = False

        self.collection_requested = False
        self.alert_pending = False
        self.grouped = False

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
            "collection_in_progress": self.collection_in_progress,
            "overflowing": self.overflowing,
            "overflow_count": self.overflow_count,
            "overflow_steps": self.overflow_steps
        }

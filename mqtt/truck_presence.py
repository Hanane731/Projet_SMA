"""
Presence MQTT d'un camion, avec Last Will and Testament (LWT).
TruckPresence est le MqttClient du camion (mqtt/client.py).

Chaque camion a sa propre connexion MQTT. A la connexion, il
declare au broker un "testament" : le message
    sma/agent/{truck_id}/statut = offline   (QoS 1, retenu)
Si la connexion est coupee sans deconnexion propre (panne,
perte de reseau), c'est le BROKER qui publie ce message. Les
autres agents, abonnes a sma/agent/+/statut, apprennent ainsi
la panne sans que le camion en panne ait a envoyer quoi que ce soit.

simulate_crash() coupe brutalement la connexion pour reproduire
une panne (question 2 du cahier des charges).

Consensus distribue (point D) : cette meme connexion sert au camion
pour tout son dialogue avec les autres camions :
- publier son etat CBBA sur fleet/consensus/state/{truck_id} ;
- recevoir les etats des autres (fleet/consensus/state/+) ;
- recevoir les statuts et LWT des autres (sma/agent/+/statut) ;
- publier sa route confirmee sur fleet/truck/{truck_id}/route
  (QoS 1, retenu) juste apres la convergence (point L) ;
- publier son etat reel sur fleet/truck/{truck_id}/status (QoS 1,
  retenu) : parti, bac vide, retour, vidage (retour de l'actionneur).
Les messages recus sont mis dans une boite de reception propre
au camion (poll()).
"""

from mqtt.client import MqttClient
from mqtt.mqtt_client import (
    publish_cbba_state,
    publish_truck_route,
    publish_truck_status,
    validate_cbba_state,
    CBBA_STATE_TOPIC,
    AGENT_STATUS_TOPIC
)


class TruckPresence(MqttClient):

    def __init__(self, truck_id, broker=None, port=None):

        # Abonnements du camion : etats CBBA et statuts (LWT) des
        # autres camions.
        super().__init__(
            truck_id,
            subscriptions=[(CBBA_STATE_TOPIC, 1), (AGENT_STATUS_TOPIC, 1)],
            broker=broker,
            port=port
        )
        self.truck_id = truck_id
        self.topic = self.status_topic

    def handle_message(self, topic, message, retained):
        """Garde les etats CBBA et les statuts des autres camions."""

        parts = topic.split("/")

        # Etat CBBA d'un autre camion.
        if (
            len(parts) == 4
            and parts[:3] == ["fleet", "consensus", "state"]
        ):
            sender_id = parts[3]

            if (
                sender_id == self.truck_id
                or message.sender_id != sender_id
                or not validate_cbba_state(message.value)
            ):
                return None

            return {
                "kind": "state",
                "sender_id": sender_id,
                "value": message.value
            }

        # Statut d'un autre camion (online / offline, LWT).
        if (
            len(parts) == 4
            and parts[0] == "sma"
            and parts[1] == "agent"
            and parts[3] == "statut"
        ):
            agent_id = parts[2]

            if agent_id == self.truck_id:
                return None

            return {
                "kind": "status",
                "agent_id": agent_id,
                "value": message.value,
                # Un statut retenu est ancien (execution precedente).
                "retained": retained
            }

        return None

    def publish_state(self, state):
        """Publie l'etat CBBA de ce camion (QoS 1)."""

        if self.crashed:
            return False

        return publish_cbba_state(self.client, self.truck_id, state)

    def publish_status(self, status):
        """Etat reel du camion (retour de l'actionneur)."""

        if self.crashed:
            return False

        return publish_truck_status(self.client, self.truck_id, status)

    def publish_route(self, bin_ids):
        """
        Publie la route confirmee (QoS 1, retenue) : c'est la
        commande de tournee du camion, avant son depart.
        """

        if self.crashed:
            return False

        return publish_truck_route(self.client, self.truck_id, bin_ids)

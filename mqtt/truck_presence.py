"""
Presence MQTT d'un camion, avec Last Will and Testament (LWT).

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

import json
import queue
import time
import uuid

import paho.mqtt.client as mqtt

from mqtt.mqtt_client import (
    MQTT_BROKER,
    MQTT_PORT,
    current_timestamp,
    publish_agent_status,
    publish_cbba_state,
    publish_truck_route,
    publish_truck_status,
    validate_cbba_state,
    CBBA_STATE_TOPIC,
    AGENT_STATUS_TOPIC
)


class TruckPresence:

    # Intervalle keepalive court : si le broker ne recoit plus
    # rien, il declare le camion hors ligne apres ~1,5 x keepalive.
    KEEPALIVE_S = 10

    def __init__(self, truck_id, broker=None, port=None):

        self.truck_id = truck_id
        self.broker = broker or MQTT_BROKER
        self.port = port or MQTT_PORT
        self.topic = f"sma/agent/{truck_id}/statut"
        self.connected = False
        self.crashed = False

        # Boite de reception du camion (remplie par le thread MQTT).
        self.inbox = queue.Queue()

        # Identifiant unique : evite qu'une autre execution sur
        # le broker public ferme cette connexion.
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"Projet13_{truck_id}_{uuid.uuid4().hex[:8]}"
        )

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

        lwt_payload = {
            "timestamp": current_timestamp(),
            "sender_id": truck_id,
            "value": "offline",
            "unit": "status"
        }

        # Le testament doit etre declare AVANT la connexion.
        self.client.will_set(
            self.topic,
            json.dumps(lwt_payload),
            qos=1,
            retain=True
        )

    def _on_connect(self, client, userdata, flags, reason_code, *args):
        self.connected = not reason_code.is_failure

        if self.connected:
            # Abonnements du camion : etats CBBA et statuts (LWT)
            # des autres camions.
            client.subscribe([
                (CBBA_STATE_TOPIC, 1),
                (AGENT_STATUS_TOPIC, 1)
            ])

    def _on_message(self, client, userdata, msg):
        """Range les messages utiles dans la boite de reception."""

        try:
            data = json.loads(msg.payload.decode())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return

        if not isinstance(data, dict):
            return

        parts = msg.topic.split("/")

        # Etat CBBA d'un autre camion.
        if (
            len(parts) == 4
            and parts[:3] == ["fleet", "consensus", "state"]
        ):
            sender_id = parts[3]
            state = data.get("value")

            if (
                sender_id == self.truck_id
                or data.get("sender_id") != sender_id
                or not validate_cbba_state(state)
            ):
                return

            self.inbox.put({
                "kind": "state",
                "sender_id": sender_id,
                "value": state
            })
            return

        # Statut d'un autre camion (online / offline, LWT).
        if (
            len(parts) == 4
            and parts[0] == "sma"
            and parts[1] == "agent"
            and parts[3] == "statut"
        ):
            agent_id = parts[2]

            if agent_id == self.truck_id:
                return

            self.inbox.put({
                "kind": "status",
                "agent_id": agent_id,
                "value": data.get("value"),
                # Un statut retenu est ancien (execution precedente).
                "retained": bool(msg.retain)
            })

    def poll(self):
        """Retourne et vide la boite de reception."""

        messages = []

        while True:
            try:
                messages.append(self.inbox.get_nowait())
            except queue.Empty:
                return messages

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

    def _on_disconnect(self, client, userdata, flags, reason_code, *args):
        self.connected = False

    def connect(self, timeout=10):
        """Se connecte puis publie online (retenu)."""

        self.client.connect(
            self.broker,
            self.port,
            keepalive=self.KEEPALIVE_S
        )
        self.client.loop_start()

        deadline = time.time() + timeout

        while not self.connected and time.time() < deadline:
            time.sleep(0.05)

        if not self.connected:
            raise ConnectionError(
                f"Presence MQTT de {self.truck_id} : "
                f"connexion impossible."
            )

        publish_agent_status(self.client, self.truck_id, "online")

    def simulate_crash(self):
        """
        Panne simulee : la connexion est coupee sans message
        DISCONNECT. Le broker publie alors le testament (LWT).
        """

        if self.crashed:
            return

        self.crashed = True
        self.client.loop_stop()

        sock = self.client.socket()

        if sock is not None:
            sock.close()

        self.connected = False

        print(
            f"\nPANNE SIMULEE : connexion MQTT de {self.truck_id} "
            f"coupee sans deconnexion propre."
        )

    def disconnect(self):
        """Arret normal : offline publie explicitement, sans LWT."""

        if self.crashed:
            return

        try:
            publish_agent_status(
                self.client, self.truck_id, "offline"
            )
        except (RuntimeError, TimeoutError, ValueError):
            pass

        self.client.disconnect()
        self.client.loop_stop()
        self.connected = False

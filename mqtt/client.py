"""
MqttClient : connexion MQTT propre a un agent (couche de communication
du diagramme de classes, section 6.1).

- une connexion par agent, avec un identifiant unique ;
- Last Will and Testament : sma/agent/{id}/statut = offline (QoS 1,
  retenu), publie par le BROKER si la connexion se coupe sans
  deconnexion propre (section 6.3, point 4) ;
- statut online a la connexion, offline a l'arret normal ;
- boite de reception remplie par le thread MQTT, lue par poll() ;
- tous les messages suivent le schema commun Message.

Une sous-classe choisit ses abonnements et dit quels messages recus
garder (handle_message). TruckPresence est le client d'un camion.
"""

import queue
import time
import uuid

import paho.mqtt.client as mqtt

from mqtt.message import Message
from mqtt.mqtt_client import MQTT_BROKER, MQTT_PORT, publish_agent_status


class MqttClient:

    # Keepalive court : sans nouvelles, le broker declare l'agent hors
    # ligne apres environ 1,5 x keepalive et publie son LWT.
    KEEPALIVE_S = 10

    def __init__(self, agent_id, subscriptions=(), broker=None, port=None):

        self.agent_id = agent_id
        self.broker = broker or MQTT_BROKER
        self.port = port or MQTT_PORT
        self.status_topic = f"sma/agent/{agent_id}/statut"
        self.subscriptions = list(subscriptions)
        self.connected = False
        self.crashed = False
        self.inbox = queue.Queue()

        # Identifiant unique : evite qu'une autre execution sur le
        # broker public ferme cette connexion.
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"Projet13_{agent_id}_{uuid.uuid4().hex[:8]}"
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

        # Le testament doit etre declare AVANT la connexion.
        self.client.will_set(
            self.status_topic,
            Message(agent_id, "offline", "status").to_json(),
            qos=1,
            retain=True
        )

    # ----------------------------------------------------------
    def handle_message(self, topic, message, retained):
        """
        A redefinir : retourne l'element a ranger dans la boite de
        reception, ou None pour ignorer le message.
        """
        return None

    def _on_connect(self, client, userdata, flags, reason_code, *args):
        self.connected = not reason_code.is_failure

        if self.connected and self.subscriptions:
            client.subscribe(self.subscriptions)

    def _on_disconnect(self, client, userdata, flags, reason_code, *args):
        self.connected = False

    def _on_message(self, client, userdata, msg):
        message = Message.from_json(msg.payload)

        if message is None:
            return

        item = self.handle_message(msg.topic, message, bool(msg.retain))

        if item is not None:
            self.inbox.put(item)

    # ----------------------------------------------------------
    def poll(self):
        """Retourne et vide la boite de reception."""

        messages = []

        while True:
            try:
                messages.append(self.inbox.get_nowait())
            except queue.Empty:
                return messages

    def connect(self, timeout=10):
        """Se connecte puis publie online (retenu)."""

        self.client.connect(self.broker, self.port,
                            keepalive=self.KEEPALIVE_S)
        self.client.loop_start()

        deadline = time.time() + timeout

        while not self.connected and time.time() < deadline:
            time.sleep(0.05)

        if not self.connected:
            raise ConnectionError(
                f"Client MQTT de {self.agent_id} : connexion impossible."
            )

        publish_agent_status(self.client, self.agent_id, "online")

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
            f"\nPANNE SIMULEE : connexion MQTT de {self.agent_id} "
            f"coupee sans deconnexion propre."
        )

    def disconnect(self):
        """Arret normal : offline publie explicitement, sans LWT."""

        if self.crashed:
            return

        try:
            publish_agent_status(self.client, self.agent_id, "offline")
        except (RuntimeError, TimeoutError, ValueError):
            pass

        self.client.disconnect()
        self.client.loop_stop()
        self.connected = False

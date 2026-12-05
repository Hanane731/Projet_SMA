
import json
import time
from datetime import datetime, timezone
from queue import Queue, Empty

import paho.mqtt.client as mqtt


class CBBAMQTTTransport:

    BROKER = "broker.hivemq.com"
    PORT = 1883
    TOPIC_PREFIX = "fleet/consensus/state"

    def __init__(self, client_id="Python_Projet13_CBBA"):

        self.client_id = client_id
        self.received_messages = Queue()

        self.connected = False
        self.subscribed = False

        self.client = mqtt.Client(client_id=self.client_id)

        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect
        self.client.on_subscribe = self._on_subscribe

    def connect(self):

        print("\nConnexion MQTT pour le consensus CBBA...")

        self.client.connect(
            self.BROKER,
            self.PORT,
            keepalive=60
        )

        self.client.loop_start()

        timeout = time.time() + 10

        while not self.connected and time.time() < timeout:
            time.sleep(0.1)

        if not self.connected:
            raise ConnectionError(
                "Connexion MQTT CBBA impossible."
            )

        topic = f"{self.TOPIC_PREFIX}/+"

        self.client.subscribe(topic, qos=1)

        timeout = time.time() + 10

        while not self.subscribed and time.time() < timeout:
            time.sleep(0.1)

        if not self.subscribed:
            raise TimeoutError(
                "Abonnement au topic CBBA impossible."
            )

        print("Transport MQTT CBBA connecte.")

    def _on_connect(self, client, userdata, flags, rc, *args):

        if rc == 0:
            self.connected = True
            print("Connexion MQTT CBBA reussie.")
        else:
            self.connected = False
            print(f"Erreur connexion MQTT CBBA : {rc}")

    def _on_subscribe(
        self, client, userdata, mid, reason_code_list, *args
    ):
        self.subscribed = True
        print("Abonnement au topic CBBA reussi.")

    def _on_message(self, client, userdata, msg):

        try:
            payload = json.loads(msg.payload.decode("utf-8"))

            if (
                isinstance(payload, dict)
                and "sender_id" in payload
                and "value" in payload
            ):
                self.received_messages.put(payload)

        except (json.JSONDecodeError, UnicodeDecodeError):
            print("Message CBBA invalide ignore.")

    def _on_disconnect(
        self, client, userdata, disconnect_flags, rc, *args
    ):
        self.connected = False

        if rc != 0:
            print("Connexion MQTT CBBA interrompue.")

    def publish_state(self, truck_id, state):

        topic = f"{self.TOPIC_PREFIX}/{truck_id}"

        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sender_id": truck_id,
            "value": state,
            "unit": "cbba_state"
        }

        result = self.client.publish(
            topic,
            json.dumps(payload),
            qos=1,
            retain=False
        )

        result.wait_for_publish(timeout=5)

        if not result.is_published():
            raise RuntimeError(
                f"Echec publication CBBA pour {truck_id}."
            )

        print(f"Etat CBBA publie : {truck_id}")

    def get_received_states(self):

        messages = []

        while True:
            try:
                messages.append(
                    self.received_messages.get_nowait()
                )
            except Empty:
                break

        return messages

    def disconnect(self):

        if self.client is not None:

            self.client.loop_stop()
            self.client.disconnect()

            self.connected = False
            self.subscribed = False

            print("Transport MQTT CBBA deconnecte.")

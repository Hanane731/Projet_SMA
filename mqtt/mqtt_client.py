
import json
import math
import threading
import time
import queue
import uuid

import paho.mqtt.client as mqtt

from mqtt.message import Message, current_timestamp


# ==================================================
# CONFIGURATION MQTT
# ==================================================

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883

WOKWI_TOPIC = "sma/poubelles/test/Projet13/mesures"

LEVEL_TOPIC = "city/+/bin/+/level"
ALERT_TOPIC = "city/+/bin/+/alert"
# Supervision de toute la ville avec le joker # (plusieurs niveaux) :
# niveaux et alertes de tous les quartiers et de tous les bacs, et
# tout sous-topic ajoute plus tard sous city/. Abonnement en QoS 1 :
# le broker livre chaque message avec min(QoS publie, QoS abonne),
# donc les niveaux restent en QoS 0 et les alertes en QoS 1.
CITY_TOPIC = "city/#"

TRUCK_POSITION_TOPIC = "fleet/truck/+/position"
TRUCK_ROUTE_TOPIC = "fleet/truck/+/route"
# Retour d'etat reel du camion (actionneur) apres la commande route :
# parti, bac vide, retour, vidage... QoS 1 (un changement d'etat ne
# doit pas se perdre), retenu (dernier etat connu de l'actionneur).
TRUCK_STATUS_TOPIC = "fleet/truck/+/status"
TRUCK_EVENTS = (
    "departed", "collected", "returning", "unloaded", "idle", "failed"
)

# Nouveau topic pour le consensus CBBA
CBBA_STATE_TOPIC = "fleet/consensus/state/+"

AGENT_STATUS_TOPIC = "sma/agent/+/statut"

APPLICATION_ID = "python_app"
APPLICATION_STATUS_TOPIC = (
    f"sma/agent/{APPLICATION_ID}/statut"
)




# ==================================================
# PUBLICATION DU STATUT D'UN AGENT
# ==================================================

def publish_agent_status(
    client,
    agent_id,
    status,
    timeout=5,
    wait_for_confirmation=True
):
    """Publie le statut retained d'un agent."""

    if not agent_id:
        raise ValueError(
            "Identifiant de l'agent obligatoire."
        )

    if status not in ("online", "offline"):
        raise ValueError(
            "Le statut doit être online ou offline."
        )

    topic = f"sma/agent/{agent_id}/statut"

    payload = Message(
        sender_id=agent_id,
        value=status,
        unit="status"
    ).to_dict()

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=1,
        retain=True
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(
            f"Échec de publication du statut de {agent_id}."
        )

    if wait_for_confirmation:

        info.wait_for_publish(timeout=timeout)

        if not info.is_published():
            raise TimeoutError(
                f"Publication du statut non confirmée "
                f"pour {agent_id}."
            )

    print(
        f"Statut publié : {agent_id} = {status} "
        f"| QoS 1 | retain=True"
    )

    return True


# ==================================================
# VALIDATION D'UN ETAT CBBA
# ==================================================

def validate_cbba_state(state):
    """
    Vérifie la structure d'un état CBBA.

    Structure attendue :
    {
        "iteration": 1,
        "bundle": ["B001"],
        "path": ["B001"],
        "winners": {"B001": "T001"},
        "winning_bids": {"B001": 1.25}
    }
    """

    if not isinstance(state, dict):
        return False

    iteration = state.get("iteration")
    bundle = state.get("bundle")
    path = state.get("path")
    winners = state.get("winners")
    winning_bids = state.get("winning_bids")

    if (
        isinstance(iteration, bool)
        or not isinstance(iteration, int)
        or iteration < 0
    ):
        return False

    if (
        not isinstance(bundle, list)
        or not all(
            isinstance(item, str) and item
            for item in bundle
        )
    ):
        return False

    if (
        not isinstance(path, list)
        or not all(
            isinstance(item, str) and item
            for item in path
        )
    ):
        return False

    if len(bundle) != len(set(bundle)):
        return False

    if len(path) != len(set(path)):
        return False

    if not isinstance(winners, dict):
        return False

    if not isinstance(winning_bids, dict):
        return False

    for bin_id, truck_id in winners.items():

        if not isinstance(bin_id, str) or not bin_id:
            return False

        if truck_id is not None and (
            not isinstance(truck_id, str) or not truck_id
        ):
            return False

    for bin_id, bid in winning_bids.items():

        if not isinstance(bin_id, str) or not bin_id:
            return False

        if (
            isinstance(bid, bool)
            or not isinstance(bid, (int, float))
            or not math.isfinite(bid)
        ):
            return False

    return True


# ==================================================
# DEMARRAGE MQTT
# ==================================================

def start_mqtt(city):
    """Démarre MQTT et attend la confirmation des abonnements."""

    # ----------------------------------------------
    # ASSOCIATION DES CAPTEURS WOKWI AUX BACS
    # ----------------------------------------------

    sensor_mapping = {
        "POU_01": "B001",
        "POU_02": "B002",
        "POU_03": "B003"
    }

    bins_by_id = {
        bin_object.bin_id: bin_object
        for bin_object in city.bins
    }

    districts_by_bin = {}

    for district in city.districts:

        for bin_object in district.get_bins():

            districts_by_bin[bin_object.bin_id] = (
                district.district_id
            )

    # ----------------------------------------------
    # GESTION DES ABONNEMENTS
    # ----------------------------------------------

    subscriptions_ready = threading.Event()

    subscription_mids = set()
    acknowledged_mids = set()

    # ----------------------------------------------
    # MESURES DES BACS
    # ----------------------------------------------

    received_condition = threading.Condition()

    received_versions = {
        bin_id: 0
        for bin_id in bins_by_id
    }

    # ----------------------------------------------
    # ALERTES
    # ----------------------------------------------

    received_alerts = []
    alert_queue = queue.Queue()

    received_alert_keys = set()
    alert_lock = threading.Lock()

    # ----------------------------------------------
    # POSITIONS DES CAMIONS
    # ----------------------------------------------

    truck_position_queue = queue.Queue()

    received_position_keys = set()
    position_lock = threading.Lock()

    # ----------------------------------------------
    # ETATS DE CONSENSUS CBBA
    # ----------------------------------------------

    cbba_state_queue = queue.Queue()

    received_cbba_state_keys = set()
    cbba_state_lock = threading.Lock()

    # ----------------------------------------------
    # AUTRES FILES
    # ----------------------------------------------

    truck_route_queue = queue.Queue()
    truck_status_queue = queue.Queue()
    agent_status_queue = queue.Queue()

    # Heure (time.monotonic) de la dernière mesure Wokwi
    # valide reçue pour chaque bac physique.
    wokwi_last_seen = {}

    # ==============================================
    # PUBLICATION D'UN NIVEAU DE BAC
    # ==============================================

    def publish_level(
        client,
        bin_id,
        level,
        sender_id
    ):

        district_id = districts_by_bin.get(bin_id)

        if district_id is None:

            print(
                "Quartier inconnu pour :",
                bin_id
            )

            return

        topic = (
            f"city/{district_id}/bin/{bin_id}/level"
        )

        payload = Message(
            sender_id=sender_id,
            value=float(level),
            unit="%"
        ).to_dict()

        info = client.publish(
            topic,
            json.dumps(payload),
            qos=0,
            retain=False
        )

        if info.rc != mqtt.MQTT_ERR_SUCCESS:

            print(
                "Erreur de publication MQTT pour :",
                bin_id
            )

            return

        print(
            f"Publication MQTT : {topic} "
            f"-> {float(level):.1f}%"
        )

    # ==============================================
    # CONNEXION AU BROKER
    # ==============================================

    def on_connect(
        client,
        userdata,
        flags,
        reason_code,
        properties
    ):

        if reason_code == 0:

            print("\nPython connecté à HiveMQ !")

            publish_agent_status(
                client,
                APPLICATION_ID,
                "online",
                wait_for_confirmation=False
            )

            subscriptions_ready.clear()

            subscription_mids.clear()
            acknowledged_mids.clear()

            subscriptions = (
                (WOKWI_TOPIC, 0),
                (CITY_TOPIC, 1),
                (TRUCK_POSITION_TOPIC, 0),
                (TRUCK_ROUTE_TOPIC, 1),
                (TRUCK_STATUS_TOPIC, 1),
                (CBBA_STATE_TOPIC, 1),
                (AGENT_STATUS_TOPIC, 1)
            )

            for topic, qos in subscriptions:

                result, mid = client.subscribe(
                    topic,
                    qos=qos
                )

                if result == mqtt.MQTT_ERR_SUCCESS:

                    subscription_mids.add(mid)

                    print(
                        "Abonnement demandé :",
                        topic
                    )

                else:

                    print(
                        "Erreur d'abonnement :",
                        topic
                    )

            if not subscription_mids:
                subscriptions_ready.set()

        else:

            print(
                "Erreur de connexion MQTT :",
                reason_code
            )

    # ==============================================
    # CONFIRMATION DES ABONNEMENTS
    # ==============================================

    def on_subscribe(
        client,
        userdata,
        mid,
        reason_code_list,
        properties
    ):

        successful = all(
            not reason_code.is_failure
            for reason_code in reason_code_list
        )

        if not successful:

            print(
                "Un abonnement MQTT a été refusé."
            )

            return

        acknowledged_mids.add(mid)

        if subscription_mids.issubset(
            acknowledged_mids
        ):

            subscriptions_ready.set()

            print(
                "Abonnements MQTT confirmés."
            )

    # ==============================================
    # RECEPTION DES MESSAGES MQTT
    # ==============================================

    def on_message(client, userdata, msg):

        # ------------------------------------------
        # 1. MESURES GLOBALES WOKWI
        # ------------------------------------------

        if msg.topic == WOKWI_TOPIC:

            try:

                data = json.loads(
                    msg.payload.decode()
                )

                print(
                    "\n--- Mesures reçues de Wokwi ---"
                )

                for sensor_id, fill_level in data.items():

                    if sensor_id not in sensor_mapping:

                        print(
                            "Capteur inconnu :",
                            sensor_id
                        )

                        continue

                    if (
                        isinstance(fill_level, bool)
                        or not isinstance(
                            fill_level,
                            (int, float)
                        )
                        or not 0 <= fill_level <= 100
                    ):

                        print(
                            "Niveau invalide :",
                            sensor_id,
                            fill_level
                        )

                        continue

                    publish_level(
                        client,
                        sensor_mapping[sensor_id],
                        fill_level,
                        sender_id=f"sensor-{sensor_id}"
                    )

                    wokwi_last_seen[
                        sensor_mapping[sensor_id]
                    ] = time.monotonic()

            except (
                json.JSONDecodeError,
                UnicodeDecodeError
            ) as error:

                print(
                    "Message Wokwi invalide :",
                    error
                )

            return

        # ------------------------------------------
        # 2. STATUTS DES AGENTS
        # ------------------------------------------

        if msg.topic.startswith("sma/agent/"):

            try:

                parts = msg.topic.split("/")

                if (
                    len(parts) != 4
                    or parts[0] != "sma"
                    or parts[1] != "agent"
                    or parts[3] != "statut"
                ):

                    return

                agent_id = parts[2]

                data = json.loads(
                    msg.payload.decode()
                )

                timestamp = data.get("timestamp")
                sender_id = data.get("sender_id")
                value = data.get("value")
                unit = data.get("unit")

                if (
                    not isinstance(timestamp, str)
                    or sender_id != agent_id
                    or value not in ("online", "offline")
                    or unit != "status"
                ):

                    print(
                        "Statut MQTT invalide :",
                        msg.topic
                    )

                    return

                status_message = {
                    "timestamp": timestamp,
                    "sender_id": sender_id,
                    "agent_id": agent_id,
                    "value": value,
                    "unit": unit,
                    "retained": bool(msg.retain)
                }

                agent_status_queue.put(
                    status_message
                )

                print(
                    f"Statut MQTT reçu : {agent_id} = "
                    f"{value} | retained={msg.retain}"
                )

            except (
                json.JSONDecodeError,
                UnicodeDecodeError
            ) as error:

                print(
                    "Message de statut invalide :",
                    error
                )

            return

        # ------------------------------------------
        # 3. ETATS DE CONSENSUS CBBA
        # ------------------------------------------

        if msg.topic.startswith("fleet/consensus/state/"):

            try:

                parts = msg.topic.split("/")

                if (
                    len(parts) != 4
                    or parts[0] != "fleet"
                    or parts[1] != "consensus"
                    or parts[2] != "state"
                ):

                    return

                truck_id = parts[3]

                if not truck_id:
                    return

                data = json.loads(
                    msg.payload.decode()
                )

                timestamp = data.get("timestamp")
                sender_id = data.get("sender_id")
                value = data.get("value")
                unit = data.get("unit")

                if (
                    not isinstance(timestamp, str)
                    or sender_id != truck_id
                    or unit != "cbba_state"
                    or not validate_cbba_state(value)
                ):

                    print(
                        "Etat CBBA MQTT invalide :",
                        msg.topic
                    )

                    return

                cbba_message = {
                    "timestamp": timestamp,
                    "sender_id": sender_id,
                    "truck_id": truck_id,
                    "value": value,
                    "unit": unit,
                    "retained": bool(msg.retain)
                }

                state_key = (
                    truck_id,
                    timestamp
                )

                with cbba_state_lock:

                    if state_key in received_cbba_state_keys:
                        return

                    received_cbba_state_keys.add(
                        state_key
                    )

                    cbba_state_queue.put(
                        cbba_message
                    )

                print(
                    f"Etat CBBA reçu : {truck_id} | "
                    f"Itération : {value['iteration']} | "
                    f"Bundle : {value['bundle']} | "
                    f"Path : {value['path']}"
                )

            except (
                json.JSONDecodeError,
                UnicodeDecodeError
            ) as error:

                print(
                    "Message CBBA invalide :",
                    error
                )

            return

        # ------------------------------------------
        # 4. POSITIONS ET ITINERAIRES DES CAMIONS
        # ------------------------------------------

        if msg.topic.startswith("fleet/truck/"):

            try:

                parts = msg.topic.split("/")

                if (
                    len(parts) != 4
                    or parts[0] != "fleet"
                    or parts[1] != "truck"
                ):

                    return

                truck_id = parts[2]
                message_type = parts[3]

                data = json.loads(
                    msg.payload.decode()
                )

                timestamp = data.get("timestamp")
                sender_id = data.get("sender_id")
                value = data.get("value")
                unit = data.get("unit")

                if (
                    not isinstance(timestamp, str)
                    or sender_id != truck_id
                ):

                    print(
                        "En-tête camion MQTT invalide :",
                        msg.topic
                    )

                    return

                # Position du camion.
                if message_type == "position":

                    if (
                        not isinstance(value, dict)
                        or unit != "degrees"
                    ):

                        print(
                            "Position MQTT invalide :",
                            msg.topic
                        )

                        return

                    latitude = value.get("latitude")
                    longitude = value.get("longitude")

                    if (
                        isinstance(latitude, bool)
                        or not isinstance(
                            latitude,
                            (int, float)
                        )
                        or not -90 <= latitude <= 90
                        or isinstance(longitude, bool)
                        or not isinstance(
                            longitude,
                            (int, float)
                        )
                        or not -180 <= longitude <= 180
                    ):

                        print(
                            "Coordonnées GPS invalides :",
                            truck_id
                        )

                        return

                    position = {
                        "timestamp": timestamp,
                        "sender_id": sender_id,
                        "truck_id": truck_id,
                        "latitude": float(latitude),
                        "longitude": float(longitude),
                        "unit": unit
                    }

                    position_key = (
                        truck_id,
                        timestamp,
                        latitude,
                        longitude
                    )

                    with position_lock:

                        if position_key in received_position_keys:
                            return

                        received_position_keys.add(
                            position_key
                        )

                        truck_position_queue.put(
                            position
                        )

                    print(
                        f"Position MQTT reçue : {truck_id} | "
                        f"Latitude : {latitude} | "
                        f"Longitude : {longitude}"
                    )

                # Itinéraire du camion.
                elif message_type == "route":

                    if (
                        not isinstance(value, list)
                        or not all(
                            isinstance(item, str)
                            for item in value
                        )
                        or unit != "bin_ids"
                    ):

                        print(
                            "Itinéraire MQTT invalide :",
                            msg.topic
                        )

                        return

                    route = {
                        "timestamp": timestamp,
                        "sender_id": sender_id,
                        "truck_id": truck_id,
                        "bin_ids": value,
                        "unit": unit,
                        "retained": bool(msg.retain)
                    }

                    truck_route_queue.put(route)

                    print(
                        f"Itinéraire MQTT reçu : {truck_id} | "
                        f"Bacs : {value} | "
                        f"retained={msg.retain}"
                    )

                # Etat reel du camion (retour de l'actionneur).
                elif message_type == "status":

                    if (
                        not validate_truck_status(value)
                        or unit != "truck_status"
                    ):

                        print(
                            "Etat camion MQTT invalide :",
                            msg.topic
                        )

                        return

                    truck_status_queue.put({
                        "timestamp": timestamp,
                        "sender_id": sender_id,
                        "truck_id": truck_id,
                        "value": value,
                        "unit": unit,
                        "retained": bool(msg.retain)
                    })

                    print(
                        f"Etat camion MQTT reçu : {truck_id} | "
                        f"{value['events']} | "
                        f"mission={value['mission_status']} | "
                        f"retained={msg.retain}"
                    )

            except (
                json.JSONDecodeError,
                UnicodeDecodeError
            ) as error:

                print(
                    "Message camion invalide :",
                    error
                )

            return

        # ------------------------------------------
        # 5. MESSAGES INDIVIDUELS DES BACS
        # ------------------------------------------

        try:

            parts = msg.topic.split("/")

            if (
                len(parts) != 5
                or parts[0] != "city"
                or parts[2] != "bin"
                or parts[3] not in bins_by_id
                or districts_by_bin.get(parts[3]) != parts[1]
            ):

                return

            district_id = parts[1]
            bin_id = parts[3]
            message_type = parts[4]

            # Schema JSON commun (mqtt/message.py).
            message = Message.from_json(msg.payload)

            if message is None:

                print(
                    "En-tête JSON MQTT invalide :",
                    msg.topic
                )

                return

            timestamp = message.timestamp
            sender_id = message.sender_id
            value = message.value
            unit = message.unit

            # Mesure du niveau.
            if message_type == "level":

                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or not 0 <= value <= 100
                    or unit != "%"
                ):

                    print(
                        "Mesure MQTT invalide :",
                        msg.topic
                    )

                    return

                bins_by_id[bin_id].update_fill_level(
                    float(value)
                )

                with received_condition:

                    received_versions[bin_id] += 1

                    received_condition.notify_all()

                print(
                    f"Mesure reçue par MQTT : "
                    f"{bin_id} = {float(value):.1f}%"
                )

            # Alerte de collecte.
            elif message_type == "alert":

                if (
                    value != "COLLECTION_REQUIRED"
                    or unit != "event"
                ):

                    print(
                        "Alerte MQTT invalide :",
                        msg.topic
                    )

                    return

                alert = {
                    "timestamp": timestamp,
                    "sender_id": sender_id,
                    "value": value,
                    "unit": unit,
                    "bin_id": bin_id,
                    "district_id": district_id
                }

                alert_key = (
                    bin_id,
                    timestamp,
                    sender_id,
                    value
                )

                with alert_lock:

                    if alert_key in received_alert_keys:
                        return

                    received_alert_keys.add(alert_key)

                    received_alerts.append(alert)
                    alert_queue.put(alert)

                print(
                    f"Alerte MQTT reçue : {bin_id} - "
                    "COLLECTION_REQUIRED"
                )

        except (
            json.JSONDecodeError,
            UnicodeDecodeError
        ) as error:

            print(
                "Message MQTT invalide :",
                error
            )

    # ==============================================
    # CREATION DU CLIENT MQTT
    # ==============================================

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        # Identifiant unique : sur un broker public, deux clients
        # avec le meme identifiant se deconnectent mutuellement.
        client_id=f"Python_Projet13_receiver_{uuid.uuid4().hex[:8]}"
    )

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message

    # ----------------------------------------------
    # CONFIGURATION DU LWT
    # ----------------------------------------------

    lwt_payload = Message(
        sender_id=APPLICATION_ID,
        value="offline",
        unit="status"
    ).to_dict()

    client.will_set(
        APPLICATION_STATUS_TOPIC,
        json.dumps(lwt_payload),
        qos=1,
        retain=True
    )

    # ----------------------------------------------
    # ATTRIBUTION DES FILES AU CLIENT
    # ----------------------------------------------

    client._project_districts_by_bin = districts_by_bin

    client._project_received_condition = received_condition
    client._project_received_versions = received_versions

    client._project_received_alerts = received_alerts
    client._project_alert_queue = alert_queue

    client._project_truck_position_queue = (
        truck_position_queue
    )

    client._project_cbba_state_queue = (
        cbba_state_queue
    )

    client._project_truck_route_queue = (
        truck_route_queue
    )

    client._project_truck_status_queue = (
        truck_status_queue
    )

    client._project_agent_status_queue = (
        agent_status_queue
    )

    client._project_wokwi_last_seen = wokwi_last_seen

    # ----------------------------------------------
    # CONNEXION
    # ----------------------------------------------

    client.connect(
        MQTT_BROKER,
        MQTT_PORT,
        60
    )

    print(
        "Connexion au broker MQTT..."
    )

    client.loop_start()

    if not subscriptions_ready.wait(timeout=15):

        client.loop_stop()
        client.disconnect()

        raise RuntimeError(
            "Les abonnements MQTT n'ont pas été confirmés "
            "en 15 secondes."
        )

    return client


# ==================================================
# DERNIERES MESURES WOKWI
# ==================================================

def get_wokwi_last_seen(client):
    """Copie de {bin_id: time.monotonic()} des mesures Wokwi."""

    return dict(client._project_wokwi_last_seen)


# ==================================================
# RECUPERATION DES ALERTES
# ==================================================

def get_received_alerts(client, max_items=None):

    alert_queue = client._project_alert_queue
    new_alerts = []

    while (
        max_items is None
        or len(new_alerts) < max_items
    ):

        try:
            new_alerts.append(
                alert_queue.get_nowait()
            )

        except queue.Empty:
            break

    return new_alerts


# ==================================================
# RECUPERATION DES POSITIONS
# ==================================================

def get_received_truck_positions(
    client,
    max_items=None
):

    position_queue = client._project_truck_position_queue
    positions = []

    while (
        max_items is None
        or len(positions) < max_items
    ):

        try:
            positions.append(
                position_queue.get_nowait()
            )

        except queue.Empty:
            break

    return positions


# ==================================================
# RECUPERATION DES ETATS CBBA
# ==================================================

def get_received_cbba_states(
    client,
    max_items=None
):

    state_queue = client._project_cbba_state_queue
    states = []

    while (
        max_items is None
        or len(states) < max_items
    ):

        try:
            states.append(
                state_queue.get_nowait()
            )

        except queue.Empty:
            break

    return states


# ==================================================
# RECUPERATION DES ITINERAIRES
# ==================================================

def get_received_truck_routes(
    client,
    max_items=None
):

    route_queue = client._project_truck_route_queue
    routes = []

    while (
        max_items is None
        or len(routes) < max_items
    ):

        try:
            routes.append(
                route_queue.get_nowait()
            )

        except queue.Empty:
            break

    return routes


# ==================================================
# RECUPERATION DES ETATS REELS DES CAMIONS
# ==================================================

def get_received_truck_statuses(
    client,
    max_items=None
):

    status_queue = client._project_truck_status_queue
    statuses = []

    while (
        max_items is None
        or len(statuses) < max_items
    ):

        try:
            statuses.append(status_queue.get_nowait())

        except queue.Empty:
            break

    return statuses


# ==================================================
# RECUPERATION DES STATUTS
# ==================================================

def get_received_agent_statuses(
    client,
    max_items=None
):

    status_queue = client._project_agent_status_queue
    statuses = []

    while (
        max_items is None
        or len(statuses) < max_items
    ):

        try:
            statuses.append(
                status_queue.get_nowait()
            )

        except queue.Empty:
            break

    return statuses


# ==================================================
# PUBLICATION DES POSITIONS DES CAMIONS
# ==================================================

def publish_truck_position(
    client,
    truck,
    timeout=5
):

    if (
        truck.latitude is None
        or truck.longitude is None
    ):

        print(
            f"Position non publiée : coordonnées GPS absentes "
            f"pour {truck.truck_id}"
        )

        return False

    topic = (
        f"fleet/truck/{truck.truck_id}/position"
    )

    payload = Message(
        sender_id=truck.truck_id,
        value={
            "latitude": float(truck.latitude),
            "longitude": float(truck.longitude)
        },
        unit="degrees"
    ).to_dict()

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=0,
        retain=False
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:

        raise RuntimeError(
            f"Échec de publication de la position de "
            f"{truck.truck_id}."
        )

    info.wait_for_publish(timeout=timeout)

    if not info.is_published():

        raise TimeoutError(
            f"Publication MQTT non confirmée pour "
            f"{truck.truck_id}."
        )

    print(
        f"Position publiée : {topic} | "
        f"({truck.latitude}, {truck.longitude})"
    )

    return True


# ==================================================
# PUBLICATION DES ITINERAIRES DES CAMIONS
# ==================================================

def validate_truck_status(value):
    """
    Etat reel d'un camion :
    {
        "events": ["collected", "departed"],
        "mission_status": "moving",
        "target": "B004",
        "departed_to": ["B004"],   (departs depuis le dernier etat)
        "actuator_active": true,   (actionneur en marche)
        "bin_id": "B002",          (bac vide, ou null)
        "load_l": 1840.0,
        "route": ["B004", "B007"]
    }
    """

    if not isinstance(value, dict):
        return False

    events = value.get("events")

    if (
        not isinstance(events, list)
        or not events
        or not all(event in TRUCK_EVENTS for event in events)
    ):
        return False

    if not isinstance(value.get("mission_status"), str):
        return False

    for key in ("target", "bin_id"):
        item = value.get(key)
        if item is not None and not isinstance(item, str):
            return False

    load = value.get("load_l")

    if (
        isinstance(load, bool)
        or not isinstance(load, (int, float))
        or not math.isfinite(load)
        or load < 0
    ):
        return False

    for key in ("route", "departed_to"):
        items = value.get(key, [])
        if not isinstance(items, list) or not all(
            isinstance(item, str) for item in items
        ):
            return False

    if not isinstance(value.get("actuator_active", False), bool):
        return False

    return "route" in value


def publish_truck_status(
    client,
    truck_id,
    status,
    timeout=5
):
    """
    Retour d'etat reel du camion apres la commande de tournee
    (section 6.2, point 7) : fleet/truck/{id}/status, QoS 1, retenu.
    """

    if not truck_id:
        raise ValueError("Identifiant du camion obligatoire.")

    if not validate_truck_status(status):
        raise ValueError("Etat du camion invalide.")

    topic = f"fleet/truck/{truck_id}/status"

    payload = Message(
        sender_id=truck_id,
        value=status,
        unit="truck_status"
    ).to_dict()

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=1,
        retain=True
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(
            f"Échec de publication de l'état de {truck_id}."
        )

    info.wait_for_publish(timeout=timeout)

    if not info.is_published():
        raise TimeoutError(
            f"Publication de l'état non confirmée pour {truck_id}."
        )

    print(
        f"Etat camion publié : {truck_id} -> {status['events']} | "
        f"QoS 1 | retain=True"
    )

    return True


def publish_truck_route(
    client,
    truck_id,
    bin_ids,
    timeout=5
):

    if not truck_id:

        raise ValueError(
            "Identifiant du camion obligatoire."
        )

    if (
        not isinstance(bin_ids, (list, tuple))
        or not all(
            isinstance(bin_id, str)
            for bin_id in bin_ids
        )
    ):

        raise ValueError(
            "La tournée doit être une liste "
            "d'identifiants de bacs."
        )

    topic = f"fleet/truck/{truck_id}/route"

    payload = Message(
        sender_id=truck_id,
        value=list(bin_ids),
        unit="bin_ids"
    ).to_dict()

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=1,
        retain=True
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:

        raise RuntimeError(
            f"Échec de publication de l'itinéraire "
            f"de {truck_id}."
        )

    info.wait_for_publish(timeout=timeout)

    if not info.is_published():

        raise TimeoutError(
            f"Publication de l'itinéraire non confirmée "
            f"pour {truck_id}."
        )

    print(
        f"Itinéraire publié : {truck_id} -> "
        f"{list(bin_ids)} | QoS 1 | retain=True"
    )

    return True


# ==================================================
# PUBLICATION D'UN ETAT DE CONSENSUS CBBA
# ==================================================

def publish_cbba_state(
    client,
    truck_id,
    state,
    timeout=5
):
    """
    Publie l'état CBBA d'un camion.

    L'état contient :
    - iteration
    - bundle
    - path
    - winners
    - winning_bids

    Le message est publié sans retained pour éviter
    de réutiliser un ancien état lors d'une nouvelle
    simulation.
    """

    if not truck_id:

        raise ValueError(
            "Identifiant du camion obligatoire."
        )

    if not validate_cbba_state(state):

        raise ValueError(
            "Structure de l'état CBBA invalide."
        )

    topic = (
        f"fleet/consensus/state/{truck_id}"
    )

    payload = Message(
        sender_id=truck_id,
        value={
            "iteration": state["iteration"],
            "bundle": list(state["bundle"]),
            "path": list(state["path"]),
            "winners": dict(state["winners"]),
            "winning_bids": dict(state["winning_bids"])
        },
        unit="cbba_state"
    ).to_dict()

    # Decision locale du camion (consensus distribue) : lue par
    # les observateurs, ignoree par les anciens lecteurs.
    for key in (
        "converged",
        "episode_iterations",
        "max_iterations_reached",
        "confirmed"
    ):
        if key in state:
            payload["value"][key] = state[key]

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=1,
        retain=False
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:

        raise RuntimeError(
            f"Échec de publication de l'état CBBA "
            f"de {truck_id}."
        )

    info.wait_for_publish(timeout=timeout)

    if not info.is_published():

        raise TimeoutError(
            f"Publication de l'état CBBA non confirmée "
            f"pour {truck_id}."
        )

    print(
        f"Etat CBBA publié : {truck_id} | "
        f"Itération : {state['iteration']} | "
        f"Bundle : {state['bundle']} | "
        f"Path : {state['path']} | QoS 1"
    )

    return True


# ==================================================
# PUBLICATION DES NIVEAUX VIRTUELS
# ==================================================

def publish_virtual_levels(
    client,
    city,
    levels,
    timeout=10
):

    if not levels:
        return

    districts_by_bin = (
        client._project_districts_by_bin
    )

    received_condition = (
        client._project_received_condition
    )

    received_versions = (
        client._project_received_versions
    )

    expected_versions = {}

    with received_condition:

        for bin_id in levels:

            expected_versions[bin_id] = (
                received_versions.get(bin_id, 0) + 1
            )

    for bin_id, level in levels.items():

        district_id = districts_by_bin.get(bin_id)

        if district_id is None:

            raise ValueError(
                f"Quartier introuvable pour le bac {bin_id}."
            )

        topic = (
            f"city/{district_id}/bin/{bin_id}/level"
        )

        payload = Message(
            sender_id=f"simulator-{bin_id}",
            value=float(level),
            unit="%"
        ).to_dict()

        info = client.publish(
            topic,
            json.dumps(payload),
            qos=0,
            retain=False
        )

        if info.rc != mqtt.MQTT_ERR_SUCCESS:

            raise RuntimeError(
                f"Échec de publication MQTT pour {bin_id}."
            )

        print(
            f"Publication MQTT : {topic} "
            f"-> {float(level):.1f}%"
        )

    deadline = time.monotonic() + timeout

    with received_condition:

        while any(
            received_versions.get(bin_id, 0) < expected
            for bin_id, expected in expected_versions.items()
        ):

            remaining = deadline - time.monotonic()

            if remaining <= 0:

                missing = [
                    bin_id
                    for bin_id, expected in expected_versions.items()
                    if received_versions.get(bin_id, 0) < expected
                ]

                raise TimeoutError(
                    "Réception MQTT non confirmée pour : "
                    + ", ".join(missing)
                )

            received_condition.wait(
                timeout=remaining
            )

    print(
        f"{len(levels)} mesures virtuelles "
        "publiées et reçues par MQTT."
    )


# ==================================================
# PUBLICATION DES ALERTES DES BINAGENTS
# ==================================================

def publish_bin_alert(
    client,
    city,
    bin_agent,
    timeout=5
):

    if not bin_agent.alert_pending:
        return False

    district_by_bin = (
        client._project_districts_by_bin
    )

    bin_id = bin_agent.bin.bin_id

    district_id = district_by_bin.get(bin_id)

    if district_id is None:

        raise ValueError(
            f"Quartier introuvable pour le bac {bin_id}."
        )

    topic = (
        f"city/{district_id}/bin/{bin_id}/alert"
    )

    payload = Message(
        sender_id=bin_agent.agent_id,
        value="COLLECTION_REQUIRED",
        unit="event"
    ).to_dict()

    info = client.publish(
        topic,
        json.dumps(payload),
        qos=1,
        retain=False
    )

    if info.rc != mqtt.MQTT_ERR_SUCCESS:

        raise RuntimeError(
            f"Échec de publication de l'alerte "
            f"pour {bin_id}."
        )

    info.wait_for_publish(timeout=timeout)

    if not info.is_published():

        raise TimeoutError(
            f"Confirmation MQTT non reçue "
            f"pour l'alerte {bin_id}."
        )

    bin_agent.mark_alert_published()

    print(
        f"Alerte publiée avec QoS 1 : {topic}"
    )

    return True


# ==================================================
# ARRET PROPRE DE MQTT
# ==================================================

def stop_mqtt(client, timeout=5):
    """
    Publie offline avant une déconnexion normale.
    Le LWT reste réservé aux déconnexions inattendues.
    """

    if client is None:
        return

    try:

        if client.is_connected():

            publish_agent_status(
                client,
                APPLICATION_ID,
                "offline",
                timeout=timeout,
                wait_for_confirmation=True
            )

    finally:

        client.disconnect()
        client.loop_stop()

        print(
            "Connexion MQTT arrêtée proprement."
        )

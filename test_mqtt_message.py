"""Schema JSON commun (Message) et client MQTT d'un agent."""

import json

from mqtt.message import Message
from mqtt.truck_presence import TruckPresence


def test_message_round_trip():
    msg = Message("sensor-POU_01", 87.0, "%")
    back = Message.from_json(msg.to_json().encode())
    assert back == msg
    assert set(json.loads(msg.to_json())) == {
        "timestamp", "sender_id", "value", "unit"}


def test_invalid_header_is_refused():
    assert Message.from_json(b"not json") is None
    assert Message.from_json(json.dumps({"value": 1, "unit": "%"})) is None
    assert Message.from_dict({"timestamp": "t", "sender_id": "",
                              "value": 1, "unit": "%"}) is None


def test_truck_client_keeps_peer_states_and_lwt():
    presence = TruckPresence("T001")       # pas de connexion
    state = {"iteration": 1, "bundle": [], "path": [], "winners": {},
             "winning_bids": {}}
    item = presence.handle_message(
        "fleet/consensus/state/T002", Message("T002", state, "cbba_state"),
        False)
    assert item["kind"] == "state" and item["sender_id"] == "T002"
    # Son propre etat est ignore.
    assert presence.handle_message(
        "fleet/consensus/state/T001", Message("T001", state, "cbba_state"),
        False) is None
    lwt = presence.handle_message(
        "sma/agent/T003/statut", Message("T003", "offline", "status"), False)
    assert lwt == {"kind": "status", "agent_id": "T003",
                   "value": "offline", "retained": False}
    assert presence.status_topic == "sma/agent/T001/statut"

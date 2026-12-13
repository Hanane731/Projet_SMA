"""
Format commun des messages MQTT (section 6.3, point 5).

Tous les messages du projet ont le meme schema JSON :

    {
        "timestamp": "2026-10-09T05:00:00+00:00",   horodatage UTC (ISO 8601)
        "sender_id": "sensor-POU_01",               identifiant de l'emetteur
        "value": 87.0,                              valeur (nombre, texte, liste ou objet)
        "unit": "%"                                 unite ou type de la valeur
    }
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def current_timestamp():
    """Date et heure UTC au format ISO 8601."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Message:

    sender_id: str
    value: Any
    unit: str
    timestamp: str = field(default_factory=current_timestamp)

    def to_dict(self):
        return {
            "timestamp": self.timestamp,
            "sender_id": self.sender_id,
            "value": self.value,
            "unit": self.unit,
        }

    def to_json(self):
        return json.dumps(self.to_dict())

    @classmethod
    def from_dict(cls, data) -> Optional["Message"]:
        """
        Lit un message recu. Retourne None si l'en-tete est invalide
        (horodatage ou emetteur manquant). La valeur est verifiee
        ensuite selon le topic.
        """
        if not isinstance(data, dict):
            return None

        timestamp = data.get("timestamp")
        sender_id = data.get("sender_id")
        unit = data.get("unit")

        if (
            not isinstance(timestamp, str)
            or not isinstance(sender_id, str)
            or not sender_id
            or not isinstance(unit, str)
            or "value" not in data
        ):
            return None

        return cls(
            sender_id=sender_id,
            value=data["value"],
            unit=unit,
            timestamp=timestamp,
        )

    @classmethod
    def from_json(cls, payload) -> Optional["Message"]:
        try:
            if isinstance(payload, (bytes, bytearray)):
                payload = payload.decode()
            return cls.from_dict(json.loads(payload))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

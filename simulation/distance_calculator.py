
import math


class DistanceCalculator:
    """
    Calcule la distance geographique entre deux positions GPS
    avec la formule de Haversine.
    """

    EARTH_RADIUS_KM = 6371.0

    @staticmethod
    def calculate_distance(
        latitude1,
        longitude1,
        latitude2,
        longitude2
    ):
        """
        Retourne la distance entre deux positions en kilometres.
        """

        coordinates = [
            (latitude1, longitude1),
            (latitude2, longitude2)
        ]

        for latitude, longitude in coordinates:

            if latitude is None or longitude is None:
                raise ValueError("GPS coordinates are required.")

            if not -90 <= latitude <= 90:
                raise ValueError("Invalid latitude.")

            if not -180 <= longitude <= 180:
                raise ValueError("Invalid longitude.")

        # Conversion des degres en radians
        lat1 = math.radians(latitude1)
        lon1 = math.radians(longitude1)

        lat2 = math.radians(latitude2)
        lon2 = math.radians(longitude2)

        # Differences entre les coordonnees
        delta_lat = lat2 - lat1
        delta_lon = lon2 - lon1

        # Formule de Haversine
        a = (
            math.sin(delta_lat / 2) ** 2
            + math.cos(lat1)
            * math.cos(lat2)
            * math.sin(delta_lon / 2) ** 2
        )

        c = 2 * math.atan2(
            math.sqrt(a),
            math.sqrt(1 - a)
        )

        distance = DistanceCalculator.EARTH_RADIUS_KM * c

        return distance

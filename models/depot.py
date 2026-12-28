
class Depot:
    def __init__(
        self,
        depot_id,
        name,
        location,
        latitude=None,
        longitude=None
    ):

        if (latitude is None) != (longitude is None):
            raise ValueError(
                "Latitude and longitude must be provided together."
            )

        if latitude is not None:
            if not -90 <= latitude <= 90:
                raise ValueError("Invalid latitude.")

            if not -180 <= longitude <= 180:
                raise ValueError("Invalid longitude.")

        self.depot_id = depot_id
        self.name = name
        self.location = location
        self.latitude = latitude
        self.longitude = longitude

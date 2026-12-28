
class Bin:
    WASTE_TYPES = [
        "plastic",
        "paper",
        "glass",
        "organic",
        "metal",
        "general"
    ]

    def __init__(
        self,
        bin_id,
        location,
        capacity,
        waste_type,
        zone,
        latitude=None,
        longitude=None
    ):

        if waste_type not in self.WASTE_TYPES:
            raise ValueError(
                f"Invalid waste type: {waste_type}. "
                f"Allowed types: {self.WASTE_TYPES}"
            )

        self._validate_coordinates(latitude, longitude)

        self.bin_id = bin_id
        self.location = location
        self.capacity = capacity
        self.waste_type = waste_type
        self.zone = zone
        self.fill_level = 0.0

        self.latitude = latitude
        self.longitude = longitude

    @staticmethod
    def _validate_coordinates(latitude, longitude):

        if (latitude is None) != (longitude is None):
            raise ValueError(
                "Latitude and longitude must be provided together."
            )

        if latitude is not None:
            if not -90 <= latitude <= 90:
                raise ValueError("Invalid latitude.")

            if not -180 <= longitude <= 180:
                raise ValueError("Invalid longitude.")

    def update_fill_level(self, level):
        if 0 <= level <= 100:
            self.fill_level = level
        else:
            raise ValueError("Fill level must be between 0 and 100.")

    def is_full(self):
        return self.fill_level >= 100

    def get_remaining_capacity(self):
        return self.capacity * (1 - self.fill_level / 100)

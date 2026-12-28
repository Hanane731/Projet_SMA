
class Truck:
    def __init__(
        self,
        truck_id,
        location,
        capacity,
        latitude=None,
        longitude=None
    ):

        self._validate_coordinates(latitude, longitude)

        self.truck_id = truck_id
        self.location = location
        self.capacity = capacity
        self.current_load = 0.0
        self.available = True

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

    def update_position(self, latitude, longitude):
        """
        Met a jour la position geographique du camion.
        """

        self._validate_coordinates(latitude, longitude)

        self.latitude = latitude
        self.longitude = longitude

    def load_waste(self, quantity):
        if quantity <= 0:
            raise ValueError("Quantity must be positive.")

        if self.current_load + quantity > self.capacity:
            raise ValueError("Truck capacity exceeded.")

        self.current_load += quantity

    def unload_waste(self):
        self.current_load = 0.0

    def remaining_capacity(self):
        return self.capacity - self.current_load

    def is_full(self):
        return self.current_load >= self.capacity

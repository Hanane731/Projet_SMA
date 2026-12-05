
import time


class TruckMovement:
    """
    Simule le deplacement progressif d'un camion
    entre sa position actuelle et une destination GPS.
    """

    def __init__(self, truck, steps=10, delay=0.5):

        if steps <= 0:
            raise ValueError("Steps must be positive.")

        if delay < 0:
            raise ValueError("Delay cannot be negative.")

        self.truck = truck
        self.steps = steps
        self.delay = delay

    def move_to(self, destination_latitude, destination_longitude):
        """
        Deplace progressivement le camion vers sa destination.
        """

        if destination_latitude is None or destination_longitude is None:
            raise ValueError("Destination GPS coordinates are required.")

        if not -90 <= destination_latitude <= 90:
            raise ValueError("Invalid destination latitude.")

        if not -180 <= destination_longitude <= 180:
            raise ValueError("Invalid destination longitude.")

        if self.truck.latitude is None or self.truck.longitude is None:
            raise ValueError("Truck GPS position is required.")

        start_latitude = self.truck.latitude
        start_longitude = self.truck.longitude

        print(f"\nDepart du camion {self.truck.truck_id}")

        for step in range(1, self.steps + 1):

            progress = step / self.steps

            new_latitude = (
                start_latitude
                + (destination_latitude - start_latitude) * progress
            )

            new_longitude = (
                start_longitude
                + (destination_longitude - start_longitude) * progress
            )

            self.truck.update_position(
                new_latitude,
                new_longitude
            )

            print(
                f"Etape {step}/{self.steps} : "
                f"Latitude={self.truck.latitude:.6f}, "
                f"Longitude={self.truck.longitude:.6f}"
            )

            if step < self.steps:
                time.sleep(self.delay)

        print(f"Camion {self.truck.truck_id} arrive a destination.")


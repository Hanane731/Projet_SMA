
from models.truck import Truck
from models.bin import Bin
from simulation.truck_movement import TruckMovement


# Position initiale du camion : depot
truck = Truck(
    truck_id="T001",
    location="Depot",
    capacity=3000,
    latitude=33.5731,
    longitude=-7.5898
)


# Destination : poubelle B001
bin_object = Bin(
    bin_id="B001",
    location="District 1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1",
    latitude=33.5750,
    longitude=-7.5910
)


print("Position initiale :")
print(truck.latitude, truck.longitude)


# Creation du systeme de deplacement
movement = TruckMovement(
    truck=truck,
    steps=10,
    delay=0.5
)


# Deplacement vers la poubelle
movement.move_to(
    destination_latitude=bin_object.latitude,
    destination_longitude=bin_object.longitude
)


print("\nPosition finale :")
print(truck.latitude, truck.longitude)

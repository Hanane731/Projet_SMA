
from models.bin import Bin
from models.truck import Truck
from models.depot import Depot

from simulation.distance_calculator import DistanceCalculator


# Creation du depot
depot = Depot(
    depot_id="D001",
    name="Depot Central",
    location="City Center",
    latitude=33.5731,
    longitude=-7.5898
)


# Creation d'une poubelle
bin_object = Bin(
    bin_id="B001",
    location="District 1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1",
    latitude=33.5750,
    longitude=-7.5910
)


# Creation d'un camion
truck = Truck(
    truck_id="T001",
    location="Depot",
    capacity=3000,
    latitude=depot.latitude,
    longitude=depot.longitude
)


# Distance entre le camion et la poubelle
distance = DistanceCalculator.calculate_distance(
    truck.latitude,
    truck.longitude,
    bin_object.latitude,
    bin_object.longitude
)

print("Distance camion - poubelle :", round(distance, 3), "km")


# Distance entre la poubelle et le depot
distance_depot = DistanceCalculator.calculate_distance(
    bin_object.latitude,
    bin_object.longitude,
    depot.latitude,
    depot.longitude
)

print("Distance poubelle - depot :", round(distance_depot, 3), "km")


# Distance entre deux positions identiques
same_position = DistanceCalculator.calculate_distance(
    truck.latitude,
    truck.longitude,
    truck.latitude,
    truck.longitude
)

print("Distance meme position :", round(same_position, 3), "km")

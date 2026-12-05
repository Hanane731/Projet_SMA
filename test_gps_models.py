
from models.bin import Bin
from models.truck import Truck
from models.depot import Depot


# 1. Creation du depot
depot = Depot(
    depot_id="D001",
    name="Depot Central",
    location="City Center",
    latitude=33.5731,
    longitude=-7.5898
)


# 2. Creation d'une poubelle
bin_object = Bin(
    bin_id="B001",
    location="District 1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1",
    latitude=33.5750,
    longitude=-7.5910
)


# 3. Creation d'un camion
truck = Truck(
    truck_id="T001",
    location="Depot",
    capacity=3000,
    latitude=depot.latitude,
    longitude=depot.longitude
)


# 4. Affichage des positions initiales
print("\n--- Positions initiales ---")

print(
    f"Depot : ({depot.latitude}, {depot.longitude})"
)

print(
    f"Poubelle B001 : "
    f"({bin_object.latitude}, {bin_object.longitude})"
)

print(
    f"Camion T001 : "
    f"({truck.latitude}, {truck.longitude})"
)


# 5. Simulation d'un changement de position du camion
truck.update_position(
    latitude=33.5740,
    longitude=-7.5905
)

print("\n--- Nouvelle position du camion ---")

print(
    f"Camion T001 : "
    f"({truck.latitude}, {truck.longitude})"
)


# 6. Verification des anciennes fonctionnalites
truck.load_waste(500)

print("\n--- Capacite du camion ---")
print("Charge actuelle :", truck.current_load)
print("Capacite restante :", truck.remaining_capacity())

print("\nTest termine avec succes !")

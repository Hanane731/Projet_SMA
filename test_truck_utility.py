
from models.truck import Truck
from models.bin import Bin
from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent


# 1. Creation de deux poubelles
bin1 = Bin(
    bin_id="B001",
    location="Location_1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1",
    latitude=33.5750,
    longitude=-7.5910
)

bin2 = Bin(
    bin_id="B002",
    location="Location_2",
    capacity=1000,
    waste_type="paper",
    zone="District 1",
    latitude=33.5800,
    longitude=-7.5950
)

bin1.update_fill_level(90)
bin2.update_fill_level(85)


# 2. Creation des BinAgents
bin_agent1 = BinAgent(bin1)
bin_agent2 = BinAgent(bin2)

bin_agent1.decide()
bin_agent2.decide()


# 3. Creation du camion avec sa position GPS
truck = Truck(
    truck_id="T001",
    location="Depot",
    capacity=3000,
    latitude=33.5731,
    longitude=-7.5898
)


# 4. Creation du TruckAgent
truck_agent = TruckAgent(truck)


# 5. Perception des demandes
requests = truck_agent.perceive(
    [bin_agent1, bin_agent2]
)

print("\n--- Demandes detectees ---")

for request in requests:
    print(request.bin.bin_id)


# 6. Evaluation et classement selon l'utilite
ranked_requests = truck_agent.decide(
    [bin_agent1, bin_agent2]
)

print("\n--- Classement des demandes ---")

for request in ranked_requests:

    score = truck_agent.calculate_utility(request)

    print(
        f"Poubelle : {request.bin.bin_id} | "
        f"Remplissage : {request.bin.fill_level}% | "
        f"Utilite : {score:.3f}"
    )


# 7. Etat du camion
print("\n--- Etat du camion ---")
print(truck_agent.get_status())

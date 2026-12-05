
from models.truck import Truck
from models.bin import Bin
from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from agents.base_agent import UtilityAgent

# Creation d'une poubelle
bin_object = Bin(
    bin_id="B001",
    location="Location_1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1"
)

bin_object.update_fill_level(85)

bin_agent = BinAgent(bin_object)
bin_agent.decide()

# Creation d'un camion
truck = Truck(
    truck_id="T001",
    location="Depot",
    capacity=3000
)

truck_agent = TruckAgent(truck)

print(
    "Heritage UtilityAgent :",
    isinstance(truck_agent, UtilityAgent)
)

print("Perception :", truck_agent.perceive([bin_agent]))

print("Decision :", truck_agent.decide([bin_agent]))

print("Etat :", truck_agent.get_status())

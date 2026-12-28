
from models.bin import Bin
from agents.bin_agent import BinAgent
from agents.base_agent import Agent

bin_object = Bin(
    bin_id="B001",
    location="Location_1",
    capacity=1000,
    waste_type="plastic",
    zone="District 1"
)

bin_object.update_fill_level(85)

bin_agent = BinAgent(bin_object)

print("Heritage Agent :", isinstance(bin_agent, Agent))
print("Perception :", bin_agent.perceive())
print("Decision :", bin_agent.decide())
print("Etat :", bin_agent.get_status())

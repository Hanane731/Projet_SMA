
from agents.base_agent import Agent


class DepotAgent(Agent):

    def __init__(self, depot, truck_agents):
        super().__init__(f"Agent_Depot_{depot.depot_id}")

        self.depot = depot
        self.truck_agents = truck_agents

    def perceive(self):
        available_trucks = [
            agent for agent in self.truck_agents
            if agent.truck.available
        ]

        unavailable_trucks = [
            agent for agent in self.truck_agents
            if not agent.truck.available
        ]

        return {
            "available_trucks": available_trucks,
            "unavailable_trucks": unavailable_trucks
        }

    def decide(self):
        situation = self.perceive()

        return {
            "depot_id": self.depot.depot_id,
            "depot_name": self.depot.name,
            "available_trucks": [
                agent.truck.truck_id
                for agent in situation["available_trucks"]
            ],
            "unavailable_trucks": [
                agent.truck.truck_id
                for agent in situation["unavailable_trucks"]
            ]
        }

    def get_status(self):
        return self.decide()


from agents.base_agent import Agent


class DepotAgent(Agent):

    def __init__(self, depot, truck_agents):
        super().__init__(f"Agent_Depot_{depot.depot_id}")

        self.depot = depot
        self.truck_agents = truck_agents

        # Camions en panne dont la route a ete effacee.
        self.cleared_routes = []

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

    def handle_truck_offline(self, truck_id, publish_route):
        """
        Panne d'un camion (LWT offline recu) : le depot, qui gere la
        flotte, retire la commande de tournee de ce camion. Le camion
        en panne ne peut plus le faire lui-meme. Sinon, son ancienne
        route resterait retenue sur le broker et serait donnee a tout
        nouvel abonne comme si elle etait encore valable.

        publish_route(truck_id, bin_ids) publie sur
        fleet/truck/{truck_id}/route (QoS 1, retenu). Une liste vide
        remplace donc l'ancienne route retenue.
        Retourne True si la route a ete effacee.
        """
        known_ids = {agent.truck.truck_id for agent in self.truck_agents}

        if truck_id not in known_ids or truck_id in self.cleared_routes:
            return False

        publish_route(truck_id, [])
        self.cleared_routes.append(truck_id)

        print(
            f"{self.agent_id} : route de {truck_id} effacee "
            f"(route vide retenue, QoS 1)."
        )

        return True
 
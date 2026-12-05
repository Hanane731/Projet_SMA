
from mesa import Agent, Model


# ==================================================
# 1. ADAPTATEUR MESA DE BASE
# ==================================================

class BusinessAgentAdapter(Agent):
    """
    Adaptateur qui permet d'intégrer un agent métier
    existant dans Mesa sans modifier sa logique.
    """

    def __init__(self, model, business_agent):
        super().__init__(model)

        self.business_agent = business_agent

    def get_business_status(self):
        return self.business_agent.get_status()


# ==================================================
# 2. ADAPTATEUR DU BINAGENT
# ==================================================

class BinAgentAdapter(BusinessAgentAdapter):

    def step(self):
        return self.business_agent.decide()


# ==================================================
# 3. ADAPTATEUR DU TRUCKAGENT
# ==================================================

class TruckAgentAdapter(BusinessAgentAdapter):

    def __init__(self, model, business_agent, bin_agents):
        super().__init__(model, business_agent)

        self.bin_agents = bin_agents
        self.ranked_requests = []

    def step(self):
        self.ranked_requests = self.business_agent.decide(
            self.bin_agents
        )

        return self.ranked_requests


# ==================================================
# 4. ADAPTATEUR DU CITYAGENT
# ==================================================

class CityAgentAdapter(BusinessAgentAdapter):

    def step(self):
        return self.business_agent.decide()


# ==================================================
# 5. ADAPTATEUR DU DEPOTAGENT
# ==================================================

class DepotAgentAdapter(BusinessAgentAdapter):

    def step(self):
        return self.business_agent.decide()


# ==================================================
# 6. MODELE PRINCIPAL MESA
# ==================================================

class WasteCollectionModel(Model):
    """
    Modèle Mesa de simulation de collecte dynamique
    des déchets.

    Il orchestre les agents métier existants sans
    remplacer leurs méthodes et leurs responsabilités.
    """

    def __init__(
        self,
        city,
        bin_agents,
        truck_agents,
        city_agent,
        depot_agent
    ):

        super().__init__()

        # Données principales
        self.city = city

        self.bin_agents = bin_agents
        self.truck_agents = truck_agents

        self.city_agent = city_agent
        self.depot_agent = depot_agent

        self.current_step = 0

        # ------------------------------------------
        # Création des adaptateurs Mesa
        # ------------------------------------------

        self.bin_adapters = [
            BinAgentAdapter(self, agent)
            for agent in self.bin_agents
        ]

        self.truck_adapters = [
            TruckAgentAdapter(
                self,
                agent,
                self.bin_agents
            )
            for agent in self.truck_agents
        ]

        self.city_adapter = CityAgentAdapter(
            self,
            self.city_agent
        )

        self.depot_adapter = DepotAgentAdapter(
            self,
            self.depot_agent
        )

    # ==========================================
    # EXECUTION D'UNE ETAPE DE SIMULATION
    # ==========================================

    def step(self):
        """
        Exécute un cycle complet de simulation.

        Ordre :
        1. BinAgents
        2. TruckAgents
        3. CityAgent
        4. DepotAgent
        """

        self.current_step += 1

        # --------------------------------------
        # Phase 1 : décisions des BinAgents
        # --------------------------------------

        for adapter in self.bin_adapters:
            adapter.step()

        # --------------------------------------
        # Phase 2 : décisions des TruckAgents
        # --------------------------------------

        for adapter in self.truck_adapters:
            adapter.step()

        # --------------------------------------
        # Phase 3 : supervision par CityAgent
        # --------------------------------------

        self.city_adapter.step()

        # --------------------------------------
        # Phase 4 : supervision par DepotAgent
        # --------------------------------------

        self.depot_adapter.step()

    # ==========================================
    # INFORMATIONS SUR LE MODELE
    # ==========================================

    def get_simulation_status(self):

        return {
            "step": self.current_step,
            "city": self.city.name,
            "number_of_bins": len(self.bin_adapters),
            "number_of_trucks": len(self.truck_adapters),
            "number_of_mesa_agents": len(self.agents)
        }

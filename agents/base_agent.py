
from abc import ABC, abstractmethod


class Agent(ABC):
    """
    Classe abstraite de base pour tous les agents du système SMA.
    """

    def __init__(self, agent_id):
        self.agent_id = agent_id

    @abstractmethod
    def perceive(self):
        """
        Permet à l'agent d'observer son environnement.
        """
        pass

    @abstractmethod
    def decide(self):
        """
        Permet à l'agent de prendre une décision.
        """
        pass

    def get_status(self):
        """
        Retourne l'identifiant et l'état général de l'agent.
        """
        return {
            "agent_id": self.agent_id
        }


class UtilityAgent(Agent):
    """
    Classe abstraite pour les agents qui prennent
    leurs décisions en maximisant une fonction d'utilité.
    """

    def __init__(self, agent_id, utility_function):
        super().__init__(agent_id)
        self.utility_function = utility_function

    def calculate_utility(self, action):
        """
        Calcule l'utilité d'une action.
        """
        return self.utility_function(action)

    def select_best_action(self, actions):
        """
        Sélectionne l'action qui maximise l'utilité.
        """

        if not actions:
            return None

        best_action = max(
            actions,
            key=self.calculate_utility
        )

        return best_action

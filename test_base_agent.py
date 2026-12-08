"""
Test de la classe de base UtilityAgent : l'agent choisit l'action
qui a la plus grande utilite.

Ancienne version : un script avec une fonction nommee test_utility(action).
pytest la prenait pour un test et echouait (fixture 'action' introuvable).
"""

from agents.base_agent import Agent, UtilityAgent


def utility_of(action):
    return {"B001": 60, "B002": 85, "B003": 40}[action]


class ChoiceAgent(UtilityAgent):

    def perceive(self):
        return ["B001", "B002", "B003"]

    def decide(self):
        return self.select_best_action(self.perceive())


def test_utility_agent_picks_best_action():
    agent = ChoiceAgent("Test_001", utility_of)

    assert isinstance(agent, Agent)
    assert agent.decide() == "B002"

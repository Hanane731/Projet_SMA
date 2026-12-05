
from agents.base_agent import Agent, UtilityAgent

print("Agent :", Agent.__name__)
print("UtilityAgent :", UtilityAgent.__name__)

# Fonction d'utilité temporaire pour tester
def test_utility(action):
    utilities = {
        "B001": 60,
        "B002": 85,
        "B003": 40
    }
    return utilities[action]


class TestAgent(UtilityAgent):

    def perceive(self):
        return ["B001", "B002", "B003"]

    def decide(self):
        actions = self.perceive()
        return self.select_best_action(actions)


agent = TestAgent("Test_001", test_utility)

print("Action choisie :", agent.decide())

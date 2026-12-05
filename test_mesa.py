
from mesa import Agent, Model


class TestAgent(Agent):

    def __init__(self, model, name):
        super().__init__(model)
        self.name = name

    def step(self):
        print(f"{self.name} execute son action.")


class TestModel(Model):

    def __init__(self, n_agents):
        super().__init__()

        for i in range(n_agents):
            TestAgent(self, f"Agent_{i + 1}")

    def step(self):
        print("\n--- Nouvelle etape de simulation ---")
        self.agents.shuffle_do("step")


# Creation du modele
model = TestModel(n_agents=3)

# Execution de 3 etapes
for i in range(3):
    print(f"\nEtape {i + 1}")
    model.step()

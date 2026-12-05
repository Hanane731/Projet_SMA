
from agents.utility_function import UtilityFunction

utility = UtilityFunction()

score = utility.calculate(
    fill_level=90,
    distance=5,
    remaining_capacity=2000,
    bin_volume=900
)

print("Score d'utilite :", round(score, 3))

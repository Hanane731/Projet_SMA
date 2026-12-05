
class UtilityFunction:
    """
    Calcule l'utilité d'une poubelle pour un camion.

    Formule provisoire pour le classement individuel :
        U(b) = w_b * f_b - c * d_b

    w_b : priorité de la poubelle obtenue depuis la KnowledgeBase
    f_b : niveau de remplissage entre 0 et 1
    c   : coût de la distance
    d_b : distance camion-poubelle en kilomètres
    """

    def __init__(self, distance_cost=0.1):
        if distance_cost < 0:
            raise ValueError(
                "Le coût de la distance ne peut pas être négatif."
            )

        self.distance_cost = distance_cost

    def calculate(self, priority_weight, fill_level, distance):

        if priority_weight < 0:
            raise ValueError(
                "La priorité ne peut pas être négative."
            )

        if not 0 <= fill_level <= 100:
            raise ValueError(
                "Le niveau de remplissage doit être entre 0 et 100."
            )

        if distance < 0:
            raise ValueError(
                "La distance ne peut pas être négative."
            )

        fill_fraction = fill_level / 100

        utility = (
            priority_weight * fill_fraction
            - self.distance_cost * distance
        )

        return utility

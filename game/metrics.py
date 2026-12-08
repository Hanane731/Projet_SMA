"""Metriques definies dans le cahier des charges."""


def jain_index(values):
    """J = (somme x_i)^2 / (N * somme x_i^2), dans [1/N, 1]."""
    xs = list(values)
    if not xs:
        raise ValueError("Aucune valeur.")
    total_sq = sum(x * x for x in xs)
    if total_sq == 0:
        return 1.0
    return sum(xs) ** 2 / (len(xs) * total_sq)


def price_of_anarchy(optimum_utility, nash_utility):
    """PoA = utilite sociale optimale / utilite a l'equilibre de Nash."""
    if nash_utility <= 0:
        return float("inf")
    return optimum_utility / nash_utility

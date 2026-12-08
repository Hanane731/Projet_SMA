"""
Test de UtilityFunction : U(b) = w_b * f_b - c * d_b.

Ancienne version : appelait calculate(fill_level, distance,
remaining_capacity, bin_volume), une signature qui n'existe plus
(TypeError). La capacite est maintenant une contrainte de
faisabilite, et plus un terme de l'utilite.
"""

import pytest

from agents.utility_function import UtilityFunction


def test_utility_formula():
    utility = UtilityFunction(distance_cost=0.04)

    # w = 1,7 (zone sensible), f = 90 %, d = 5 km
    assert utility.calculate(
        priority_weight=1.7, fill_level=90, distance=5
    ) == pytest.approx(1.7 * 0.9 - 0.04 * 5)


def test_far_bin_has_lower_utility():
    utility = UtilityFunction(distance_cost=0.04)

    near = utility.calculate(priority_weight=1.0, fill_level=80, distance=1)
    far = utility.calculate(priority_weight=1.0, fill_level=80, distance=8)

    assert near > far


@pytest.mark.parametrize("kwargs", [
    {"priority_weight": -1, "fill_level": 50, "distance": 1},
    {"priority_weight": 1, "fill_level": 120, "distance": 1},
    {"priority_weight": 1, "fill_level": 50, "distance": -1},
])
def test_invalid_values_are_refused(kwargs):
    with pytest.raises(ValueError):
        UtilityFunction().calculate(**kwargs)


def test_negative_distance_cost_is_refused():
    with pytest.raises(ValueError):
        UtilityFunction(distance_cost=-0.1)

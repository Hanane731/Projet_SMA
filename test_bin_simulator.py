"""Modèle de remplissage de la démonstration en direct (point 5)."""

import random

from experiments import config as cfg
from models.bin import Bin
from models.city import City
from models.district import District
from simulation.bin_simulator import (
    PHYSICAL_BINS,
    hourly_fill_rate,
    silent_physical_bins,
    update_virtual_bins,
)


class FakeKB:
    def __init__(self, market_bins=()):
        self.market_bins = set(market_bins)

    def is_market_active(self, bin_id, day):
        return bin_id in self.market_bins and day == "Saturday"


def make_city():
    city = City("Test")
    for d_index, district_id in enumerate(["D01", "D04"]):
        district = District(district_id, f"Quartier {district_id}")
        city.add_district(district)
        for k in range(3):
            n = d_index * 3 + k + 1
            b = Bin(f"B{n:03d}", "loc", 1000, "plastic", district.name,
                    33.5, -7.5)
            b.fill_level = 20.0
            district.add_bin(b)
            city.add_bin(b)
    return city


def test_rate_depends_on_district_weekend_and_market():
    city = make_city()
    b004 = city.bins[3]
    kb = FakeKB(market_bins=["B004"])
    base = cfg.FILL_RATES["mqtt"]
    assert hourly_fill_rate(b004, "D04", "Monday", kb) == base * 0.8
    assert hourly_fill_rate(b004, "D01", "Monday", kb) == base * 1.2
    assert hourly_fill_rate(b004, "D04", "Saturday", kb) == (
        base * 0.8 * cfg.WEEKEND_FACTOR * cfg.MARKET_FACTOR
    )


def test_physical_bins_only_simulated_when_wokwi_silent():
    city = make_city()
    random.seed(1)
    levels = update_virtual_bins(city, "Monday", FakeKB(), 10)
    assert not set(levels) & set(PHYSICAL_BINS)
    levels = update_virtual_bins(city, "Monday", FakeKB(), 10,
                                 simulated_physical_bins=["B001"])
    assert "B001" in levels and "B002" not in levels


def test_increase_stays_in_noise_bounds():
    city = make_city()
    random.seed(2)
    levels = update_virtual_bins(city, "Monday", FakeKB(), 10)
    rate = cfg.FILL_RATES["mqtt"] * 0.8 / 6.0   # D04, 10 min
    low, high = cfg.NOISE_RANGE
    for bin_id in ("B004", "B005", "B006"):
        inc = levels[bin_id] - 20.0
        assert rate * low - 1e-9 <= inc <= rate * high + 1e-9


def test_silent_physical_bins():
    last_seen = {"B001": 100.0, "B002": 50.0}
    assert silent_physical_bins(last_seen, 110.0, limit_s=30) == [
        "B002", "B003"
    ]

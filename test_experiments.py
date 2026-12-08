"""
Tests du mode experiences (etape 4) : optimum exact, equilibre de
Nash, strategies interchangeables, simulateur et coalitions.
"""

import itertools

from game.instance import Instance, Task, TruckSpec
from game.nash import (
    best_response_dynamics,
    is_nash_equilibrium,
    nash_equilibria,
    price_of_anarchy_instance,
)
from game.solver import allocation_utility, exact_allocation
from game.subsets import build_table, optimal_allocation_dp
from game.utility import is_feasible

from experiments import config as cfg
from experiments.analysis import (
    cbba_convergence_and_failure,
    coalition_snapshot,
    poa_snapshot,
)
from experiments.simulator import Simulator
from experiments.strategies import (
    CBBAStrategy,
    FixedRoutesStrategy,
    NashStrategy,
    OptimumStrategy,
    SelfishStrategy,
    Strategy,
)

import random

DEPOT = (33.5731, -7.5898)


def small_instance(seed, n_tasks=6, n_trucks=3, schedules=None):
    rng = random.Random(seed)
    tasks = {}
    for i in range(n_tasks):
        t = f"B{i + 1:03d}"
        tasks[t] = Task(
            t, DEPOT[0] + rng.uniform(-0.04, 0.04),
            DEPOT[1] + rng.uniform(-0.04, 0.04),
            weight=rng.uniform(1.0, 2.0), fill=rng.uniform(0.8, 1.0),
            volume=rng.uniform(700, 1000), district=rng.choice(["D01", "D03"]),
        )
    trucks = {
        f"T{j + 1:03d}": TruckSpec(f"T{j + 1:03d}", rng.choice([2000, 3000]), *DEPOT)
        for j in range(n_trucks)
    }
    return Instance(DEPOT, tasks, trucks, distance_cost=0.4,
                    start_minute=16 * 60 + 50,
                    schedules=schedules or {})


def test_dp_optimum_equals_brute_force():
    for seed in range(30):
        schedules = {"D03": (17 * 60, 2 * 60)} if seed % 2 else None
        inst = small_instance(seed, schedules=schedules)
        dp = optimal_allocation_dp(inst)
        brute = exact_allocation(inst)
        assert abs(allocation_utility(inst, dp)
                   - allocation_utility(inst, brute)) < 1e-7, seed
        for c, route in dp.items():
            assert is_feasible(inst, inst.trucks[c], route)[0]
        bins = [b for r in dp.values() for b in r]
        assert len(bins) == len(set(bins))


def test_best_response_dynamics_reaches_a_nash_equilibrium():
    for seed in range(30):
        inst = small_instance(seed, n_tasks=7)
        table = build_table(inst)
        ids = sorted(inst.trucks)
        choice, rounds, _ = best_response_dynamics(inst, table, ids)
        assert is_nash_equilibrium(inst, table, choice, ids)
        masks = [m for m in choice.values() if m]
        for a, b in itertools.combinations(masks, 2):
            assert not a & b          # contrainte couplante


def test_price_of_anarchy_is_at_least_one():
    for seed in range(20):
        res = price_of_anarchy_instance(small_instance(seed), restarts=5)
        assert res["poa"] >= 1 - 1e-9
        assert res["nash_worst"] <= res["nash_best"] + 1e-9 <= res["opt"] + 2e-9


def test_strategies_share_one_interface():
    for strategy in (SelfishStrategy(), NashStrategy(), CBBAStrategy(),
                     OptimumStrategy(), FixedRoutesStrategy(1)):
        assert isinstance(strategy, Strategy)


def test_simulation_is_reproducible():
    a = Simulator(OptimumStrategy(), seed=4, n_days=1).run()
    b = Simulator(OptimumStrategy(), seed=4, n_days=1).run()
    c = Simulator(OptimumStrategy(), seed=5, n_days=1).run()
    assert a == b
    assert a != c


def test_coordinated_strategies_never_waste_a_visit():
    for strategy in (NashStrategy(seed=1), CBBAStrategy(), OptimumStrategy()):
        m = Simulator(strategy, seed=2, n_days=1).run()
        assert m["wasted_visits"] == 0
        assert m["not_converged"] == 0


def test_fixed_routes_visit_every_bin_of_the_district():
    strategy = FixedRoutesStrategy(1)
    m = Simulator(strategy, seed=1, n_days=1).run()
    # 4 camions x 5 bacs, une fois par jour (plus d'eventuels
    # retours pour vider le camion).
    assert m["collections"] >= 20
    assert m["epochs"] == 0


def test_failure_releases_bins_and_run_continues():
    m = Simulator(CBBAStrategy(), seed=3, n_days=2,
                  failure=("T003", 24 * 60 + 18 * 60 + 10)).run()
    assert m["km_T003"] < Simulator(
        CBBAStrategy(), seed=3, n_days=2).run()["km_T003"] + 1e-9
    assert m["collections"] > 0


def test_cbba_reconverges_after_failure():
    for seed in range(1, 6):
        r = cbba_convergence_and_failure(seed, 8)
        assert r["converged"] and r["converged_after_failure"]
        assert r["iterations"] <= cfg.CBBA_MAX_ITERATIONS


def test_poa_snapshot_and_shapley_efficiency():
    p = poa_snapshot(2, 8)
    assert p["poa"] >= 1 - 1e-9
    c = coalition_snapshot(2, 8)
    phi_sum = sum(c[f"phi_{t}"] for t, _ in cfg.TRUCKS)
    assert abs(phi_sum - c["v_grand"]) < 1e-7          # efficacite
    assert c["cooperation_gain"] >= -1e-9               # mise en commun
    assert c["superadditive"]


def test_fixed_passes_start_inside_district_window():
    """Tournees fixes 1x, 2x, 3x : tous les departs dans l'horaire."""
    from experiments.strategies import FixedRoutesStrategy
    from experiments.world import World

    world = World(seed=1)
    for passes in (1, 2, 3):
        strategy = FixedRoutesStrategy(passes)
        for truck_id in ("T001", "T002", "T003", "T004"):
            starts = strategy.start_minutes(world, truck_id)
            district = cfg.FIXED_ASSIGNMENT[truck_id]
            opening, closing = world.schedules[district]
            window = (closing - opening) % (24 * 60)
            assert len(set(starts)) == passes
            for m in starts:
                assert (m - opening) % (24 * 60) < window
                assert m % cfg.STEP_MIN == 0

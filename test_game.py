import random

from game.instance import Instance, Task, TruckSpec
from game.utility import (
    haversine_km, route_distance, route_utility, is_feasible, time_allowed
)
from game.solver import greedy_allocation, exact_allocation, allocation_utility
from game.coalition import shapley_values, failure_loss, make_characteristic_function
from game.metrics import jain_index, price_of_anarchy

DEPOT = (33.5731, -7.5898)


def make_instance(n_tasks=5, n_trucks=3, seed=1, **kw):
    rng = random.Random(seed)
    tasks = {}
    for i in range(n_tasks):
        tid = f"B{i + 1:03d}"
        tasks[tid] = Task(
            tid,
            DEPOT[0] + rng.uniform(-0.03, 0.03),
            DEPOT[1] + rng.uniform(-0.03, 0.03),
            weight=rng.uniform(1.0, 2.0),
            fill=rng.uniform(0.8, 1.0),
            volume=950.0,
            district="D01",
        )
    trucks = {
        f"T{j + 1:03d}": TruckSpec(f"T{j + 1:03d}", 3000.0, *DEPOT)
        for j in range(n_trucks)
    }
    return Instance(depot=DEPOT, tasks=tasks, trucks=trucks, **kw)


def one_task_instance(fill=0.9, district="D03", start_minute=10 * 60, **kw):
    t = Task("B1", DEPOT[0] + 0.02, DEPOT[1], 1.5, fill, 950.0, district)
    tr = TruckSpec("T1", 3000.0, *DEPOT)
    return Instance(
        DEPOT, {"B1": t}, {"T1": tr},
        start_minute=start_minute,
        schedules={"D03": (17 * 60, 2 * 60)},
        **kw,
    )


# ---------- tournee, capacite, T_max ----------

def test_route_includes_return_to_depot():
    inst = one_task_instance(district="D01")
    tr, t = inst.trucks["T1"], inst.tasks["B1"]
    d = haversine_km(DEPOT[0], DEPOT[1], t.lat, t.lon)
    assert abs(route_distance(inst, tr, ["B1"]) - 2 * d) < 1e-9


def test_capacity_constraint():
    inst = make_instance(n_tasks=4, n_trucks=1)
    tr = inst.trucks["T001"]
    assert is_feasible(inst, tr, ["B001", "B002", "B003"])[0]
    assert not is_feasible(inst, tr, ["B001", "B002", "B003", "B004"])[0]


def test_tmax_constraint():
    inst = make_instance(n_tasks=3, n_trucks=1, tmax_min=10.0)
    tr = inst.trucks["T001"]
    ok, why = is_feasible(inst, tr, ["B001", "B002", "B003"])
    assert not ok and "T_max" in why


# ---------- horaires et derogation d'urgence ----------

def test_overnight_window():
    inst = one_task_instance()
    t = inst.tasks["B1"]
    assert time_allowed(inst, t, 18 * 60)
    assert time_allowed(inst, t, 1 * 60)
    assert not time_allowed(inst, t, 12 * 60)


def test_out_of_hours_blocked_without_emergency():
    inst = one_task_instance(fill=0.90)
    assert not is_feasible(inst, inst.trucks["T1"], ["B1"])[0]


def test_emergency_overrides_schedule():
    inst = one_task_instance(fill=0.97)
    assert is_feasible(inst, inst.trucks["T1"], ["B1"])[0]


# ---------- allocations ----------

def test_greedy_allocation_is_disjoint_and_feasible():
    inst = make_instance(n_tasks=6, n_trucks=3, seed=3)
    alloc = greedy_allocation(inst)
    seen = [t for r in alloc.values() for t in r]
    assert len(seen) == len(set(seen))
    for c, r in alloc.items():
        assert is_feasible(inst, inst.trucks[c], r)[0]


def test_exact_is_at_least_greedy():
    for seed in range(5):
        inst = make_instance(n_tasks=5, n_trucks=2, seed=seed)
        g = allocation_utility(inst, greedy_allocation(inst))
        e = allocation_utility(inst, exact_allocation(inst))
        assert e >= g - 1e-9


# ---------- jeu cooperatif ----------

def test_shapley_efficiency():
    inst = make_instance(n_tasks=6, n_trucks=4, seed=2)
    phi, v_n = shapley_values(inst)
    assert abs(sum(phi.values()) - v_n) < 1e-9


def test_shapley_symmetry():
    inst = make_instance(n_tasks=5, n_trucks=3, seed=4)   # camions identiques
    phi, _ = shapley_values(inst)
    vals = sorted(phi.values())
    # Camions identiques et au meme depart : contributions equivalentes
    # a l'ordre d'arrivee pres ; la somme reste v(N).
    v = make_characteristic_function(inst)
    assert abs(v({"T001"}) - v({"T002"})) < 1e-9
    assert abs(phi["T001"] - phi["T002"]) < 1e-6
    assert vals[0] >= -1e-9


def test_shapley_dummy_player():
    inst = make_instance(n_tasks=4, n_trucks=2, seed=5)
    inst.trucks["T002"] = TruckSpec("T002", 0.0, *DEPOT)   # ne peut rien porter
    phi, _ = shapley_values(inst)
    assert abs(phi["T002"]) < 1e-9


def test_failure_loss_is_non_negative():
    inst = make_instance(n_tasks=6, n_trucks=3, seed=6)
    for c in inst.trucks:
        assert failure_loss(inst, c) >= -1e-9


# ---------- metriques ----------

def test_jain_bounds():
    assert abs(jain_index([1, 1, 1, 1]) - 1.0) < 1e-12
    assert abs(jain_index([4, 0, 0, 0]) - 0.25) < 1e-12


def test_price_of_anarchy():
    assert abs(price_of_anarchy(10.0, 8.0) - 1.25) < 1e-12


if __name__ == "__main__":
    import sys
    import pytest
    sys.exit(pytest.main([__file__, "-q"]))

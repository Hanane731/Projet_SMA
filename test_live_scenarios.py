"""
Scenarios en direct (main_cbba.py --scenario) : la demo utilise les
memes Strategy que python -m experiments.run_all.
"""

import pytest

from experiments.live_world import LiveWorld
from experiments.strategies import (
    CBBAStrategy,
    FixedRoutesStrategy,
    NashStrategy,
    OptimumStrategy,
    SelfishStrategy,
)
from experiments.world import World

MINUTE = 4 * 60          # 04:00 : D01 et D02 ouverts


def build(seed=3):
    world = World(seed=seed)
    for b in world.bins.values():
        b.fill = 85.0 if b.district in ("D01", "D02") else 30.0
    requested = sorted(
        b.bin_id for b in world.bins.values() if b.fill >= 80
    )
    trucks = sorted(world.truck_capacity)
    bin_agents, truck_agents = CBBAStrategy.build_agents(
        world, MINUTE, [b for b in world.bins], trucks
    )
    for agent in truck_agents:
        agent.apply_assigned_route([], bin_agents)
    live = LiveWorld(
        bin_agents, truck_agents, world.kb, world.depot,
        world.day_name(MINUTE), world.distance_cost
    )
    return world, live, bin_agents, truck_agents, requested, trucks


def test_live_instance_matches_experiment_instance():
    world, live, _, _, requested, trucks = build()
    a = world.instance(MINUTE, requested, trucks)
    b = live.instance(MINUTE, requested, trucks)
    assert a.tasks == b.tasks
    assert a.trucks == b.trucks          # camions au depot, vides
    assert a.schedules == b.schedules
    assert (a.distance_cost, a.speed_kmh, a.service_min, a.tmax_min,
            a.start_minute, a.emergency_fill) == (
        b.distance_cost, b.speed_kmh, b.service_min, b.tmax_min,
        b.start_minute, b.emergency_fill)


@pytest.mark.parametrize("make", [
    SelfishStrategy, lambda: NashStrategy(seed=1), OptimumStrategy
])
def test_live_plan_is_the_run_all_plan(make):
    world, live, _, _, requested, trucks = build()
    assert (make().plan(live, MINUTE, requested, trucks).routes
            == make().plan(world, MINUTE, requested, trucks).routes)


def test_assigned_route_is_executed_by_the_truck():
    world, live, bin_agents, truck_agents, requested, trucks = build()
    plan = OptimumStrategy().plan(live, MINUTE, requested, trucks)
    by_id = {a.bin.bin_id: a for a in bin_agents}
    agent = next(a for a in truck_agents if plan.routes[a.truck.truck_id])
    route = agent.apply_assigned_route(
        plan.routes[agent.truck.truck_id], bin_agents
    )
    assert agent.get_confirmed_route() == route

    for _ in range(40):
        agent.advance_mission(600, agent.get_confirmed_tasks())
    assert agent.mission_completed_count == len(route)
    assert all(by_id[b].bin.fill_level == 0 for b in route)


def test_fixed_route_empties_bins_without_request():
    world, live, bin_agents, truck_agents, _, _ = build()
    strategy = FixedRoutesStrategy(1)
    agent = next(a for a in truck_agents if a.truck.truck_id == "T003")
    route = agent.apply_assigned_route(
        strategy.route(live, "T003"), bin_agents, collect_unrequested=True
    )
    assert len(route) == 5               # tout le quartier D03
    by_id = {a.bin.bin_id: a for a in bin_agents}
    assert not any(by_id[b].collection_requested for b in route)

    for _ in range(40):
        agent.advance_mission(600, agent.get_confirmed_tasks())
    assert agent.mission_completed_count == 5


def test_fixed_route_unloads_when_full_then_comes_back():
    world, live, bin_agents, truck_agents, _, _ = build()
    by_id = {a.bin.bin_id: a for a in bin_agents}
    for b in ("B011", "B012", "B013", "B014", "B015"):
        by_id[b].bin.update_fill_level(90)        # 5 x 900 L
    agent = next(a for a in truck_agents if a.truck.truck_id == "T001")
    agent.apply_assigned_route(
        ["B011", "B012", "B013", "B014", "B015"], bin_agents,
        collect_unrequested=True
    )                                             # T001 : 3000 L

    for _ in range(80):
        agent.advance_mission(600, agent.get_confirmed_tasks())
    assert agent.mission_completed_count == 5
    assert agent.unload_count >= 1

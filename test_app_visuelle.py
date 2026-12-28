"""Tests de l'application visuelle (app_visuelle/)."""

import json

import pytest

from app_visuelle.engine import LiveSimulation, compare_all, realized_utility
from app_visuelle.server import App, _clean
from experiments.analysis import allocation_value
from experiments.run_all import STRATEGY_ORDER, make_strategy
from experiments.simulator import Simulator
from experiments.world import World


@pytest.mark.parametrize("scenario", STRATEGY_ORDER)
def test_memes_chiffres_que_le_simulateur(scenario):
    """Pas a pas, l'application donne exactement Simulator.run."""
    ref = Simulator(make_strategy(scenario, 3), 3, n_days=1).run()
    live = LiveSimulation(scenario, seed=3, n_days=1)
    while not live.finished:
        live.step()
    assert live.metrics() == ref


def test_trajectoire_minute_par_minute():
    live = LiveSimulation("cbba", seed=1, n_days=1)
    track = live.step()
    assert set(track) == set(live.trucks)
    for pts in track.values():
        assert [p[0] for p in pts] == list(range(1, 11))


def test_panne_libere_les_bacs_et_reparation():
    live = LiveSimulation("cbba", seed=1, n_days=1)
    # Avancer jusqu'a ce qu'un camion soit en tournee.
    busy = None
    while busy is None and not live.finished:
        live.step()
        busy = next((c for c, t in live.trucks.items() if t.stops), None)
    assert busy is not None
    bins = [b for b in live.trucks[busy].stops if b != "DEPOT"]
    live.fail_truck(busy)
    t = live.trucks[busy]
    assert t.failed and not t.stops
    assert all(live.reserved.get(b) != busy for b in bins)
    assert live.events[-1]["kind"] == "failure"
    km = t.km
    for _ in range(6):
        live.step()
    assert t.km == km                      # un camion en panne ne roule pas
    live.repair_truck(busy)
    assert not t.failed and t.stops == ["DEPOT"]
    for _ in range(12):
        live.step()
    assert t.pos == live.world.depot


def test_utilite_realisee_sans_doublon_egale_somme():
    world = World(1)
    ids = sorted(world.bins)[:4]
    inst = world.instance(6 * 60, ids, ["T001", "T002"])
    routes = {"T001": ids[:2], "T002": ids[2:]}
    assert realized_utility(inst, routes) == pytest.approx(
        allocation_value(inst, routes))
    # Doublon : le bac ne rapporte qu'une fois, la distance compte deux fois.
    dup = {"T001": ids[:1], "T002": ids[:1]}
    assert realized_utility(inst, dup) < allocation_value(inst, dup)


def test_api_json_strict():
    app = App()
    out = app.reset({"scenario": "nash", "seed": 2, "n_days": 1})
    assert out["static"]["scenario"] == "nash"
    res = app.step({"n": 30})
    text = json.dumps(_clean(res), allow_nan=False)
    assert '"minute": 300' in text
    assert len(res["tracks"]["T001"]) == 300


def test_comparaison_sept_scenarios():
    res = compare_all(seed=1, n_days=1)
    assert [r["scenario"] for r in res["rows"]] == STRATEGY_ORDER


def test_etat_pour_le_tableau_de_bord():
    app = App()
    out = app.reset({"scenario": "cbba", "seed": 1, "n_days": 1})
    bins = out["static"]["bins"]
    assert len(bins) == 20
    assert all(b["waste_type"] for b in bins.values())
    res = app.step({"n": 48})
    m = res["state"]["metrics"]
    assert m["epochs"] > 0 and m["messages_total"] > 0
    assert m["decision_ms_last"] is not None
    assert 0 <= m["bins_collected"] <= 20
    b = res["state"]["bins"][0]
    assert {"priority", "market", "collections"} <= set(b)


def test_les_deux_pages_existent():
    import os
    from app_visuelle.server import STATIC
    for page in ("index.html", "classique.html"):
        assert os.path.exists(os.path.join(STATIC, page))

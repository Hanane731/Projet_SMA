"""
Tests du consensus CBBA (etape 1 de la correction).

Verifie, sans broker MQTT (les messages sont echanges en memoire) :
- aucun bac orphelin : un bac reconnu comme gagne par un camion
  est bien dans le chemin de ce camion ;
- aucun doublon : un bac est dans le chemin d'un seul camion ;
- un bac reste libre seulement si aucun camion ne peut le prendre ;
- la capacite planifiee de chaque camion est respectee ;
- un bac hors horaire ne bloque pas la convergence ;
- le compteur d'iterations repart de 0 a chaque episode ;
- un camion ne demarre que les taches confirmees.

Le consensus est distribue (point D) : chaque camion recoit les
etats des autres, les fusionne et decide seul de sa convergence.
CBBAConsensus est seulement un observateur des messages publies.
"""

import random

from agents.bin_agent import BinAgent
from agents.truck_agent import TruckAgent
from models.bin import Bin
from models.truck import Truck
from simulation.cbba_consensus import CBBAConsensus


class FakeKnowledgeBase:
    """Base de connaissances minimale pour les tests."""

    def __init__(self, forbidden_bins=None, priorities=None):
        self.forbidden_bins = set(forbidden_bins or [])
        self.priorities = priorities or {}

    def get_bin_info(self, bin_id):
        return {"district": "D01"}

    def is_collection_time_allowed(
        self, district_id, current_time=None, fill_level=None
    ):
        return True

    def calculate_bin_priority(self, bin_id, current_day):
        return {"priority": self.priorities.get(bin_id, 1.0)}


class ForbiddenBinKnowledgeBase(FakeKnowledgeBase):
    """Certains bacs sont hors horaire."""

    def get_bin_info(self, bin_id):
        return {"district": bin_id}

    def is_collection_time_allowed(
        self, district_id, current_time=None, fill_level=None
    ):
        return district_id not in self.forbidden_bins


BASE_LAT = 33.5731
BASE_LON = -7.5898


def make_instance(seed, n_trucks=4, n_bins=10, kb=None):
    rng = random.Random(seed)

    if kb is None:
        kb = FakeKnowledgeBase(priorities={
            f"B{i:03d}": rng.choice([1.0, 1.5, 2.0])
            for i in range(1, n_bins + 1)
        })

    bin_agents = []

    for i in range(1, n_bins + 1):
        bin_object = Bin(
            bin_id=f"B{i:03d}",
            location="test",
            capacity=1000,
            waste_type="general",
            zone="test",
            latitude=BASE_LAT + rng.uniform(0, 0.05),
            longitude=BASE_LON + rng.uniform(0, 0.05)
        )
        bin_object.update_fill_level(rng.uniform(80, 100))

        agent = BinAgent(bin_object)
        agent.decide()
        bin_agents.append(agent)

    truck_agents = []

    for k in range(1, n_trucks + 1):
        truck = Truck(
            truck_id=f"T{k:03d}",
            location="test",
            capacity=rng.choice([3000, 3500, 4000, 5000]),
            latitude=BASE_LAT + rng.uniform(0, 0.05),
            longitude=BASE_LON + rng.uniform(0, 0.05)
        )
        truck_agents.append(
            TruckAgent(
                truck,
                knowledge_base=kb,
                current_day="Monday",
                simulation_time="08:00"
            )
        )

    return bin_agents, truck_agents


def setup_consensus(bin_agents, truck_agents, max_iterations=30):
    """Chaque camion prepare son bundle ; l'observateur est cree."""

    truck_ids = [agent.truck.truck_id for agent in truck_agents]

    for agent in truck_agents:
        agent.init_consensus(bin_agents, truck_ids, max_iterations)

    return CBBAConsensus(truck_ids, max_iterations)


def publish_states(truck_agents):
    """Messages que les camions en service publieraient sur MQTT."""

    return [
        {
            "sender_id": agent.truck.truck_id,
            "value": agent.get_cbba_state()
        }
        for agent in truck_agents
        if agent.truck.available
    ]


def exchange_round(truck_agents, messages):
    """Chaque camion recoit les etats des autres et les fusionne."""

    for agent in truck_agents:
        if not agent.truck.available:
            continue

        for message in messages:
            agent.receive_peer_state(
                message["sender_id"], message["value"]
            )

        agent.consensus_step()


def exchange_until_converged(observer, truck_agents, max_rounds=80):
    """
    Simule le broker : a chaque tour, chaque camion publie son etat,
    l'observateur lit les messages, puis chaque camion fusionne
    les etats recus. Retourne True quand l'observateur voit que
    tous les camions ont converge vers les memes gagnants.
    """

    for _ in range(max_rounds):
        messages = publish_states(truck_agents)

        if observer.observe(messages):
            return True

        if observer.max_iterations_reached:
            return False

        exchange_round(truck_agents, messages)

    return False


def complete_task_everywhere(truck_agents, bin_id):
    """Le bac annonce qu'il a ete vide : chaque camion l'oublie."""

    for agent in truck_agents:
        agent.notice_completed_task(bin_id)


def fail_truck(truck_agents, observer, truck_id):
    """
    Panne : le camion s'arrete, les autres recoivent son LWT et le
    retirent eux-memes ; l'observateur note la panne.
    """

    failed = next(a for a in truck_agents if a.truck.truck_id == truck_id)
    released = failed.fail()

    for agent in truck_agents:
        if agent is not failed:
            agent.remove_peer(truck_id)

    observer.record_failure(truck_id)

    remaining = [a for a in truck_agents if a is not failed]

    return released, remaining


def check_assignment(bin_agents, truck_agents):
    """Leve une AssertionError en cas d'orphelin ou de doublon."""

    for bin_agent in bin_agents:
        bin_id = bin_agent.bin.bin_id

        owners = [
            agent.truck.truck_id
            for agent in truck_agents
            if bin_id in agent.cbba_path
        ]
        winners = {
            agent.cbba_winners.get(bin_id)
            for agent in truck_agents
        }

        # Pas de doublon.
        assert len(owners) <= 1, (bin_id, owners)

        # Tous les camions sont d'accord sur le gagnant.
        assert len(winners) == 1, (bin_id, winners)
        winner = next(iter(winners))

        if winner is None:
            # Bac libre : aucun camion ne doit pouvoir le prendre.
            assert owners == [], (bin_id, owners)

            for agent in truck_agents:
                possible, _ = agent.get_request_feasibility(bin_agent)
                volume = agent.calculate_bin_volume(bin_agent)
                room = (
                    agent.truck.remaining_capacity()
                    - agent.cbba_planned_load
                )

                if not possible or volume > room:
                    continue

                # Sinon, aucune insertion faisable et rentable :
                # utilite marginale <= 0 (bac trop loin) ou
                # contrainte T_max / horaire a l'arrivee.
                bid, position, _ = agent._find_best_insertion(
                    bin_agent=bin_agent,
                    route=agent.cbba_path,
                    bin_agents_by_id=agent._cbba_bin_agents,
                    minimum_position=(
                        1 if agent.current_target_bin_id else 0
                    )
                )
                assert position is None or bid <= 0, (
                    f"{bin_id} reste libre alors que "
                    f"{agent.truck.truck_id} peut le prendre"
                )
        else:
            # Pas d'orphelin : le gagnant a bien le bac.
            assert owners == [winner], (bin_id, winner, owners)

    # Capacite planifiee respectee.
    for agent in truck_agents:
        planned = sum(
            agent.calculate_bin_volume(
                next(b for b in bin_agents if b.bin.bin_id == bin_id)
            )
            for bin_id in agent.cbba_path
        )
        assert planned <= agent.truck.remaining_capacity() + 1e-6


def test_no_orphan_no_duplicate_on_random_instances():
    for seed in range(150):
        bin_agents, truck_agents = make_instance(seed)

        consensus = setup_consensus(bin_agents, truck_agents)

        assert exchange_until_converged(consensus, truck_agents), (
            f"pas de convergence (graine {seed})"
        )
        assert not consensus.max_iterations_reached, seed

        check_assignment(bin_agents, truck_agents)

        # Les affectations confirmees sont disjointes.
        confirmed = [
            bin_id
            for agent in truck_agents
            for bin_ids in [agent.get_confirmed_route()]
            for bin_id in bin_ids
        ]
        assert len(confirmed) == len(set(confirmed)), seed


def test_bundle_bids_are_non_increasing():
    """Regle DMG : les offres du bundle sont decroissantes."""

    for seed in range(50):
        bin_agents, truck_agents = make_instance(seed)
        consensus = setup_consensus(bin_agents, truck_agents)
        exchange_until_converged(consensus, truck_agents)

        for agent in truck_agents:
            bids = [
                agent.cbba_winning_bids[bin_id]
                for bin_id in agent.cbba_bundle
            ]
            assert all(
                bids[i] >= bids[i + 1] - 1e-12
                for i in range(len(bids) - 1)
            ), (seed, agent.truck.truck_id, bids)


def test_unassignable_bin_does_not_block_convergence():
    kb = ForbiddenBinKnowledgeBase(forbidden_bins={"B003"})
    bin_agents, truck_agents = make_instance(7, kb=kb)

    consensus = setup_consensus(bin_agents, truck_agents)

    assert exchange_until_converged(consensus, truck_agents)

    for agent in truck_agents:
        assert "B003" not in agent.cbba_path
        assert agent.cbba_winners.get("B003") is None

    check_assignment(bin_agents, truck_agents)


def test_iterations_are_counted_per_episode():
    bin_agents, truck_agents = make_instance(3, n_bins=12)

    # Les 2 derniers bacs arrivent plus tard.
    late_bins = bin_agents[-2:]
    for bin_agent in late_bins:
        bin_agent.collection_requested = False

    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)
    assert len(consensus.convergence_history) == 1

    for bin_agent in late_bins:
        bin_agent.collection_requested = True

    for agent in truck_agents:
        agent.add_new_tasks(bin_agents)
        agent.start_consensus_episode()
        assert agent.episode_iterations == 0

    assert exchange_until_converged(consensus, truck_agents)
    assert len(consensus.convergence_history) == 2
    assert consensus.convergence_history[-1] <= 30

    check_assignment(bin_agents, truck_agents)


def test_truck_starts_only_confirmed_tasks():
    bin_agents, truck_agents = make_instance(11)

    consensus = setup_consensus(bin_agents, truck_agents)

    # Avant toute convergence : aucune tache confirmee.
    agent = next(a for a in truck_agents if a.cbba_path)
    truck_id = agent.truck.truck_id
    assert agent.get_confirmed_tasks() == set()
    assert not agent.start_next_mission(confirmed_tasks=set())
    assert agent.mission_status == "idle"

    assert exchange_until_converged(consensus, truck_agents)

    for agent in truck_agents:
        confirmed = agent.get_confirmed_tasks()
        assert confirmed == set(agent.cbba_path)
        assert consensus.confirmed_assignments[
            agent.truck.truck_id
        ] == agent.get_confirmed_route()

        if confirmed:
            assert agent.start_next_mission(confirmed_tasks=confirmed)
            assert agent.current_target_bin_id in confirmed


def test_released_task_becomes_free_again():
    """
    Regression : quand un camion perd un bac, les bacs suivants
    de son bundle doivent redevenir libres pour tous les camions
    (avant la correction, ils restaient attribues a ce camion
    sans qu'il les collecte).
    """

    for seed in range(150):
        bin_agents, truck_agents = make_instance(seed)
        consensus = setup_consensus(bin_agents, truck_agents)
        exchange_until_converged(consensus, truck_agents)

        for bin_agent in bin_agents:
            bin_id = bin_agent.bin.bin_id
            winner = truck_agents[0].cbba_winners.get(bin_id)

            if winner is None:
                continue

            winner_agent = next(
                a for a in truck_agents
                if a.truck.truck_id == winner
            )
            assert bin_id in winner_agent.cbba_path, (seed, bin_id)


def test_collected_bin_leaves_bundle_and_path():
    """
    Regression : un bac collecte ne doit pas rester dans le
    bundle ni dans le chemin, meme si le camion demarre et
    termine la mission dans le meme cycle.
    """
    bin_agents, truck_agents = make_instance(5, n_trucks=2, n_bins=4)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    agent = next(a for a in truck_agents if a.cbba_path)
    target = agent.cbba_path[0]

    # Un pas tres long : depart et collecte dans le meme appel.
    agent.advance_mission(
        delta_seconds=3600 * 10,
        confirmed_tasks=agent.get_confirmed_tasks()
    )

    assert agent.last_completed_bin_id == target
    assert target not in agent.cbba_bundle
    assert target not in agent.cbba_path
    assert target not in agent.cbba_winners

    complete_task_everywhere(truck_agents, target)
    for other in truck_agents:
        assert target not in other.cbba_bundle
        assert target not in other.cbba_path


def test_tie_break_does_not_favor_lowest_id():
    """
    A offres egales, le gagnant depend du couple (bac, camion)
    et non du plus petit identifiant : sur 400 bacs, chacun des
    4 camions gagne environ un quart des egalites.
    """
    trucks = ["T001", "T002", "T003", "T004"]
    wins = {truck_id: 0 for truck_id in trucks}

    for i in range(400):
        bin_id = f"B{i:03d}"
        winner = trucks[0]
        for truck_id in trucks[1:]:
            if TruckAgent._bid_beats(1.0, truck_id, 1.0, winner, bin_id):
                winner = truck_id
        wins[winner] += 1

    assert all(60 <= count <= 140 for count in wins.values()), wins

    # La regle est la meme pour tous : elle est antisymetrique.
    assert TruckAgent._bid_beats(1.0, "T001", 1.0, "T002", "B001") != (
        TruckAgent._bid_beats(1.0, "T002", 1.0, "T001", "B001")
    )

    # Une offre strictement meilleure gagne toujours.
    assert TruckAgent._bid_beats(1.1, "T004", 1.0, "T001", "B001")


def test_global_counter_can_exceed_max_iterations():
    """
    Le compteur global depasse max_iterations_per_episode sur une longue
    simulation sans rien bloquer : la limite s'applique a
    chaque episode.
    """
    bin_agents, truck_agents = make_instance(21, n_bins=12)
    consensus = setup_consensus(bin_agents, truck_agents, 10)
    assert exchange_until_converged(consensus, truck_agents)

    rng = random.Random(0)

    for _ in range(40):
        # Un bac change d'etat (nouvelle demande ou fin).
        bin_agent = rng.choice(bin_agents)
        bin_agent.collection_requested = (
            not bin_agent.collection_requested
        )

        if bin_agent.collection_requested:
            for agent in truck_agents:
                agent.add_new_tasks(bin_agents)
                agent.start_consensus_episode()
        else:
            complete_task_everywhere(
                truck_agents, bin_agent.bin.bin_id
            )

        assert exchange_until_converged(consensus, truck_agents)
        assert not consensus.max_iterations_reached

    assert consensus.total_iterations > consensus.max_iterations_per_episode
    assert all(0 < n <= 10 for n in consensus.convergence_history)


def test_trivial_episode_is_not_recorded():
    bin_agents, truck_agents = make_instance(4)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    history = list(consensus.convergence_history)
    trivial = consensus.trivial_episodes

    # Bac libre qui n'etait attribue a personne : aucun changement.
    complete_task_everywhere(truck_agents, "B999")
    assert exchange_until_converged(consensus, truck_agents)

    assert consensus.convergence_history == history
    assert consensus.trivial_episodes == trivial + 1


def test_truck_failure_releases_and_reassigns_bins():
    for seed in range(40):
        bin_agents, truck_agents = make_instance(seed)
        consensus = setup_consensus(bin_agents, truck_agents)
        assert exchange_until_converged(consensus, truck_agents)

        failed = max(truck_agents, key=lambda a: len(a.cbba_path))
        failed_id = failed.truck.truck_id
        planned = list(failed.cbba_path)

        released, remaining = fail_truck(
            truck_agents, consensus, failed_id
        )
        assert released == planned
        assert failed_id not in consensus.expected_trucks
        for agent in remaining:
            assert failed_id not in agent.active_peers
        assert not failed.truck.available
        assert failed.cbba_path == []

        assert exchange_until_converged(consensus, remaining), seed

        for agent in remaining:
            assert failed_id not in agent.cbba_winners.values()

        check_assignment(bin_agents, remaining)

        event = consensus.failure_events[-1]
        assert event["truck_id"] == failed_id
        assert event["iterations_to_reassign"] is not None


def test_failure_during_mission_releases_reserved_bin():
    bin_agents, truck_agents = make_instance(8)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    agent = next(a for a in truck_agents if a.cbba_path)
    truck_id = agent.truck.truck_id
    assert agent.start_next_mission(agent.get_confirmed_tasks())
    target = agent.current_target_bin_id
    target_bin = next(b for b in bin_agents if b.bin.bin_id == target)
    assert target_bin.assigned_truck_id == truck_id

    # Panne en route vers le bac.
    _, remaining = fail_truck(truck_agents, consensus, truck_id)
    assert target_bin.assigned_truck_id is None
    assert agent.mission_status == "failed"

    assert exchange_until_converged(consensus, remaining)
    check_assignment(bin_agents, remaining)
    assert any(target in a.cbba_path for a in remaining)


def test_summary_counters_and_status_are_consistent():
    bin_agents, truck_agents = make_instance(6)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    summary = consensus.get_summary()
    assert summary["converged"] is True
    assert summary["episode_status"] == "converge"
    assert summary["max_iterations_per_episode"] == 30
    assert summary["total_iterations"] == consensus.total_iterations

    # Une collecte ouvre un nouvel episode : le resume le dit.
    agent = next(a for a in truck_agents if a.cbba_path)
    complete_task_everywhere(truck_agents, agent.cbba_path[0])
    consensus.observe(publish_states(truck_agents))
    summary = consensus.get_summary()
    assert summary["converged"] is False
    assert summary["episode_status"].startswith("episode ouvert")

    # Un nouvel echange d'etats confirme de nouveau la convergence.
    assert exchange_until_converged(consensus, truck_agents)
    assert consensus.get_summary()["episode_status"] == "converge"


def test_tie_order_changes_with_the_shared_clock():
    """
    Le sel (horloge commune) change l'ordre de departage d'une
    etape a l'autre : sur 144 heures simulees, chaque camion
    gagne environ un quart des egalites pour un MEME bac.
    """
    trucks = ["T001", "T002", "T003", "T004"]
    wins = {truck_id: 0 for truck_id in trucks}

    for minute in range(0, 24 * 60, 10):
        salt = f"Monday|{minute // 60:02d}:{minute % 60:02d}"
        winner = trucks[0]
        for truck_id in trucks[1:]:
            if TruckAgent._bid_beats(
                1.0, truck_id, 1.0, winner, "B008", salt
            ):
                winner = truck_id
        wins[winner] += 1

    assert all(15 <= count <= 60 for count in wins.values()), wins


def test_plan_is_revalidated_when_bin_grows():
    """
    Regression : un bac planifie qui se remplit au-dela de la
    place restante du camion doit etre libere puis repris par
    un autre camion (avant, il restait bloque dans le plan).
    """
    bin_agents, truck_agents = make_instance(9, n_trucks=2, n_bins=3)
    for bin_agent in bin_agents:
        bin_agent.bin.update_fill_level(85)

    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    owner = next(a for a in truck_agents if a.cbba_path)
    other = next(a for a in truck_agents if a is not owner)
    target = owner.cbba_path[-1]
    target_bin = next(b for b in bin_agents if b.bin.bin_id == target)

    # Le camion est presque plein : il reste juste la place prevue.
    owner.truck.current_load = (
        owner.truck.capacity - owner.cbba_planned_load
    )
    other.truck.current_load = 0.0

    # Le bac continue a se remplir.
    target_bin.bin.update_fill_level(100)

    dropped = owner.revalidate_plan()
    owner.start_consensus_episode()
    assert target in dropped
    assert target not in owner.cbba_path

    assert exchange_until_converged(consensus, truck_agents)
    assert target in other.cbba_path
    check_assignment(bin_agents, truck_agents)


def test_truck_needs_every_peer_state_to_converge():
    """
    Decision locale (point D) : un camion ne se declare converge
    qu'avec un etat recent de CHAQUE collegue.
    """
    bin_agents, truck_agents = make_instance(12)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert exchange_until_converged(consensus, truck_agents)

    for agent in truck_agents:
        agent.start_consensus_episode()

    lonely, silent = truck_agents[0], truck_agents[1]
    messages = publish_states(truck_agents)

    for message in messages:
        if message["sender_id"] != silent.truck.truck_id:
            lonely.receive_peer_state(
                message["sender_id"], message["value"]
            )

    lonely.consensus_step()
    assert not lonely.local_converged

    for message in messages:
        if message["sender_id"] == silent.truck.truck_id:
            lonely.receive_peer_state(
                message["sender_id"], message["value"]
            )

    lonely.consensus_step()
    assert lonely.local_converged


def test_observer_only_reads_published_messages():
    """
    L'observateur ne recoit que des identifiants et des messages :
    il ne voit la convergence que quand chaque camion l'annonce.
    """
    bin_agents, truck_agents = make_instance(13)
    consensus = setup_consensus(bin_agents, truck_agents)
    assert not hasattr(consensus, "truck_agents")

    assert exchange_until_converged(consensus, truck_agents)

    # Un camion annonce un nouvel episode : plus de convergence.
    truck_agents[2].start_consensus_episode()
    assert not consensus.observe(publish_states(truck_agents))
    assert exchange_until_converged(consensus, truck_agents)


def test_old_peer_state_is_ignored():
    bin_agents, truck_agents = make_instance(14, n_trucks=2)
    setup_consensus(bin_agents, truck_agents)
    receiver, sender = truck_agents
    sender_id = sender.truck.truck_id

    new_state = sender.get_cbba_state()
    new_state["iteration"] = 5
    old_state = sender.get_cbba_state()
    old_state["iteration"] = 4
    old_state["bundle"] = []

    assert receiver.receive_peer_state(sender_id, new_state)
    assert not receiver.receive_peer_state(sender_id, old_state)
    assert receiver.peer_states[sender_id]["iteration"] == 5


def test_depot_clears_route_of_failed_truck():
    """
    Quand le LWT d'un camion arrive, le DepotAgent publie une route
    vide retenue pour lui, une seule fois, et seulement pour un
    camion de sa flotte.
    """
    from agents.depot_agent import DepotAgent

    class FakeDepot:
        depot_id = "DEP01"
        name = "Depot test"

    bin_agents, truck_agents = make_instance(15)
    depot_agent = DepotAgent(FakeDepot(), truck_agents)
    published = []

    def publish_route(truck_id, bin_ids):
        published.append((truck_id, list(bin_ids)))

    assert depot_agent.handle_truck_offline("T002", publish_route)
    assert published == [("T002", [])]

    # Un second LWT (ou un doublon) ne republie rien.
    assert not depot_agent.handle_truck_offline("T002", publish_route)
    # Un camion inconnu est ignore.
    assert not depot_agent.handle_truck_offline("T999", publish_route)
    assert published == [("T002", [])]
 
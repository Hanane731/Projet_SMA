"""
Patron Strategy (section 6.1 du cahier des charges).

Chaque scenario de la section 5.c est une Strategy interchangeable :
le simulateur lui donne, a chaque epoque de decision, les bacs qui
demandent une collecte et les camions libres au depot, et la
strategie repond par une tournee pour chaque camion.

    Strategy.plan(world, minute, task_ids, truck_ids) -> Plan

(1) SelfishStrategy        agents egoistes sans coordination
(2) NashStrategy           equilibre de Nash (meilleure reponse)
(3) CBBAStrategy           consensus distribue (TruckAgent reels)
(4) OptimumStrategy        optimum centralise exact (reference)
(+) FixedRoutesStrategy    tournees fixes (question 3)
"""

import contextlib
import io
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from game.nash import (
    best_response,
    best_response_dynamics,
    nash_equilibria,
    social_utility,
)
from game.subsets import build_table, optimal_allocation_dp
from game.utility import urgency_order

from experiments import config as cfg

DAY_MIN = 24 * 60


@dataclass
class Plan:
    routes: Dict[str, List[str]]
    iterations: Optional[int] = None     # iterations jusqu'a l'accord
    converged: bool = True
    info: dict = field(default_factory=dict)


def order_routes_by_urgency(inst, routes):
    """Meme regle de depart que CBBA : a distance egale, les bacs
    les plus pleins d'abord (comparaison equitable)."""
    return {
        c: urgency_order(inst, inst.trucks[c], r) if r else []
        for c, r in routes.items()
    }


class Strategy(ABC):
    """Algorithme de coordination interchangeable."""

    name = "strategy"
    label = "Strategy"
    # False : un camion ne voit pas les tournees des autres
    # (il peut viser un bac deja promis a un autre camion).
    coordinated = True
    # True : tournees a heure fixe, sans epoque de decision.
    fixed_schedule = False

    @abstractmethod
    def plan(self, world, minute, task_ids, truck_ids):
        """Retourne un Plan pour les camions libres."""


# ------------------------------------------------------------------
# (1) Egoistes sans coordination
# ------------------------------------------------------------------

class SelfishStrategy(Strategy):
    """
    Chaque camion maximise SA propre utilite sur tous les bacs
    demandes, sans savoir ce que choisissent les autres. Plusieurs
    camions peuvent donc viser le meme bac : le premier arrive le
    vide, les autres font le trajet pour rien.
    """

    name = "selfish"
    label = "(1) Egoistes"
    coordinated = False

    def plan(self, world, minute, task_ids, truck_ids):
        inst = world.instance(minute, task_ids, truck_ids)
        table = build_table(inst)
        full = (1 << len(table.task_ids)) - 1
        routes = {}
        for c in sorted(truck_ids):
            mask, _ = best_response(table, inst.trucks[c].capacity, full)
            routes[c] = table.route(mask) if mask else []
        return Plan(order_routes_by_urgency(inst, routes), iterations=0)


# ------------------------------------------------------------------
# (2) Equilibre de Nash
# ------------------------------------------------------------------

class NashStrategy(Strategy):
    """
    Les camions jouent tour a tour leur meilleure reponse aux bacs
    laisses par les autres (contrainte couplante respectee) jusqu'a
    ce que plus aucun ne veuille changer. Le jeu est un jeu de
    potentiel exact : la dynamique s'arrete sur un equilibre de Nash.
    L'ordre de jeu est tire au hasard (graine fixe).

    A chaque epoque, on calcule aussi l'optimum et le pire equilibre
    trouve (relances) : ce sont les donnees du prix de l'anarchie.
    """

    name = "nash"
    label = "(2) Nash"

    def __init__(self, seed=0, restarts=cfg.NASH_RESTARTS):
        self.rng = random.Random(seed)
        self.restarts = restarts
        self.poa_records = []

    def plan(self, world, minute, task_ids, truck_ids):
        inst = world.instance(minute, task_ids, truck_ids)
        ids = sorted(truck_ids)
        table = build_table(inst)
        order = self.rng.sample(ids, len(ids))
        choice, rounds, changes = best_response_dynamics(
            inst, table, ids, order=order
        )
        routes = {
            c: table.route(choice[c]) if choice[c] else [] for c in ids
        }

        # Donnees du PoA pour cette epoque.
        opt_alloc = optimal_allocation_dp(inst, ids, table=table)
        opt = sum(
            table.utility(table.mask_of(r)) for r in opt_alloc.values() if r
        )
        eqs = nash_equilibria(
            inst, ids, restarts=self.restarts,
            seed=self.rng.randrange(10 ** 9), table=table,
        )
        played = social_utility(table, choice)
        worst = min([e["utility"] for e in eqs] + [played])
        self.poa_records.append({
            "minute": minute,
            "n_bins": len(task_ids),
            "n_trucks": len(ids),
            "opt": opt,
            "nash_played": played,
            "nash_worst": worst,
            "br_rounds": rounds,
        })
        return Plan(order_routes_by_urgency(inst, routes),
                    iterations=rounds, info={"changes": changes})


# ------------------------------------------------------------------
# (3) Consensus distribue CBBA (TruckAgent reels)
# ------------------------------------------------------------------

class CBBAStrategy(Strategy):
    """
    Les vrais TruckAgent (agents/truck_agent.py) negocient avec CBBA.
    Le broker est remplace par un echange en memoire : a chaque tour,
    chaque camion publie son etat, recoit celui des autres, fusionne
    et decide seul de sa convergence ; l'observateur passif
    (CBBAConsensus) compte les iterations. Chaque camion part avec
    sa route confirmee.
    """

    name = "cbba"
    label = "(3) CBBA"

    def __init__(self, max_iterations=cfg.CBBA_MAX_ITERATIONS):
        self.max_iterations = max_iterations
        self.records = []

    @staticmethod
    def build_agents(world, minute, task_ids, truck_ids):
        from agents.bin_agent import BinAgent
        from agents.truck_agent import TruckAgent
        from agents.utility_function import UtilityFunction
        from models.bin import Bin
        from models.truck import Truck

        day = world.day_name(minute)
        m = int(minute % DAY_MIN)
        hhmm = f"{m // 60:02d}:{m % 60:02d}"

        bin_agents = []
        for t in sorted(task_ids):
            b = world.bins[t]
            obj = Bin(
                bin_id=t, location=t, capacity=b.capacity,
                waste_type="general", zone=b.district,
                latitude=b.lat, longitude=b.lon,
            )
            obj.update_fill_level(b.fill)
            agent = BinAgent(obj)
            agent.decide()
            # Vitesse de remplissage du modele (prevision).
            agent.fill_rate = world.hourly_rate(b, day)
            # Sous 80 % : bac propose en collecte groupee.
            agent.set_grouped(b.fill < cfg.REQUEST_THRESHOLD)
            bin_agents.append(agent)

        truck_agents = []
        for c in sorted(truck_ids):
            truck = Truck(
                truck_id=c, location="Depot",
                capacity=world.truck_capacity[c],
                latitude=world.depot[0], longitude=world.depot[1],
            )
            truck_agents.append(TruckAgent(
                truck,
                knowledge_base=world.kb,
                utility_function=UtilityFunction(
                    distance_cost=world.distance_cost
                ),
                current_day=day,
                simulation_time=hhmm,
            ))
        return bin_agents, truck_agents

    @staticmethod
    def exchange(observer, truck_agents, max_rounds):
        """Echange en memoire jusqu'a la convergence vue par
        l'observateur. Retourne (converge, tours, messages)."""
        messages_count = 0
        for rounds in range(1, max_rounds + 1):
            messages = [
                {"sender_id": a.truck.truck_id, "value": a.get_cbba_state()}
                for a in truck_agents if a.truck.available
            ]
            messages_count += len(messages)
            if observer.observe(messages):
                return True, rounds, messages_count
            if observer.max_iterations_reached:
                return False, rounds, messages_count
            for agent in truck_agents:
                if not agent.truck.available:
                    continue
                for msg in messages:
                    agent.receive_peer_state(msg["sender_id"], msg["value"])
                agent.consensus_step()
        return False, max_rounds, messages_count

    def run_consensus(self, world, minute, task_ids, truck_ids):
        from simulation.cbba_consensus import CBBAConsensus

        bin_agents, truck_agents = self.build_agents(
            world, minute, task_ids, truck_ids
        )
        ids = [a.truck.truck_id for a in truck_agents]
        for agent in truck_agents:
            agent.init_consensus(bin_agents, ids, self.max_iterations)
        observer = CBBAConsensus(ids, self.max_iterations)
        converged, rounds, msgs = self.exchange(
            observer, truck_agents, 3 * self.max_iterations + 3
        )
        return bin_agents, truck_agents, observer, converged, rounds, msgs

    def plan(self, world, minute, task_ids, truck_ids):
        # Les agents ecrivent un journal : on le coupe ici.
        with contextlib.redirect_stdout(io.StringIO()):
            _, truck_agents, observer, converged, rounds, msgs = (
                self.run_consensus(world, minute, task_ids, truck_ids)
            )
        iterations = (
            observer.convergence_history[-1]
            if observer.convergence_history else 0
        )
        routes = {
            a.truck.truck_id: a.get_confirmed_route() for a in truck_agents
        }
        self.records.append({
            "minute": minute,
            "n_bins": len(task_ids),
            "n_trucks": len(truck_ids),
            "iterations": iterations,
            "rounds": rounds,
            "messages": msgs,
            "converged": converged,
        })
        return Plan(routes, iterations=iterations, converged=converged)


# ------------------------------------------------------------------
# (4) Optimum centralise
# ------------------------------------------------------------------

class OptimumStrategy(Strategy):
    """
    Un planificateur central connait tout et calcule la repartition
    qui maximise l'utilite totale (programmation dynamique exacte,
    game/subsets.py). Reference des comparaisons.
    """

    name = "optimum"
    label = "(4) Optimum"

    def plan(self, world, minute, task_ids, truck_ids):
        inst = world.instance(minute, task_ids, truck_ids)
        routes = optimal_allocation_dp(inst, sorted(truck_ids))
        return Plan(order_routes_by_urgency(inst, routes), iterations=0)


# ------------------------------------------------------------------
# Reference : tournees fixes (question 3)
# ------------------------------------------------------------------

class FixedRoutesStrategy(Strategy):
    """
    Pratique actuelle : chaque camion a son quartier et passe a heure
    fixe (ouverture de l'horaire du quartier), sur tous ses bacs,
    pleins ou non, sans utiliser les capteurs. S'il est plein, il va
    vider au depot puis reprend sa tournee.
    passes = 1, 2 ou 3 passages par jour.
    """

    fixed_schedule = True
    coordinated = True

    def __init__(self, passes=1):
        self.passes = passes
        self.name = f"fixed{passes}"
        self.label = f"Fixes {passes}x/jour"

    def start_minutes(self, world, truck_id):
        """
        Departs des passages. Le 1er part a l'ouverture de l'horaire.
        Les suivants sont espaces de FIXED_SECOND_PASS_OFFSET (3 h) au
        plus, et assez peu pour que tous partent dans l'horaire du
        quartier (ex. 3 passages en D01, 03:30-09:00 : toutes les
        110 min).
        """
        district = cfg.FIXED_ASSIGNMENT[truck_id]
        opening, closing = world.schedules[district]
        window = (closing - opening) % DAY_MIN
        spacing = min(cfg.FIXED_SECOND_PASS_OFFSET, window // self.passes)
        spacing -= spacing % cfg.STEP_MIN
        return [
            (opening + k * spacing) % DAY_MIN for k in range(self.passes)
        ]

    def route(self, world, truck_id):
        """Ordre fixe : plus proche voisin depuis le depot."""
        from game.utility import haversine_km

        district = cfg.FIXED_ASSIGNMENT[truck_id]
        left = [b for b in world.bins.values() if b.district == district]
        pos = world.depot
        order = []
        while left:
            nxt = min(left, key=lambda b: (haversine_km(*pos, b.lat, b.lon), b.bin_id))
            order.append(nxt.bin_id)
            pos = (nxt.lat, nxt.lon)
            left.remove(nxt)
        return order

    def plan(self, world, minute, task_ids, truck_ids):
        raise NotImplementedError("Tournees fixes : pas d'epoque.")

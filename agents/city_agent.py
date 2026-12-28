
from agents.base_agent import Agent
from knowledge.knowledge_base import KnowledgeBase


class CityAgent(Agent):

    def __init__(
        self,
        city,
        bin_agents,
        truck_agents,
        knowledge_base=None
    ):
        super().__init__(f"Agent_City_{city.name}")

        self.city = city
        self.bin_agents = bin_agents
        self.truck_agents = truck_agents

        if knowledge_base is None:
            knowledge_base = KnowledgeBase()

        self.knowledge_base = knowledge_base

        # Historique des alertes reçues par MQTT.
        self.received_alerts = []
        self._received_alert_keys = set()

    # ==========================================
    # RECEPTION DES ALERTES MQTT
    # ==========================================

    def receive_alert(self, alert):
        """
        Enregistre une alerte MQTT reçue.
        L'alerte est une notification : les demandes
        réelles restent déterminées par les BinAgents.
        """

        alert_key = (
            alert["bin_id"],
            alert["timestamp"],
            alert["sender_id"]
        )

        if alert_key in self._received_alert_keys:
            return False

        self._received_alert_keys.add(alert_key)
        self.received_alerts.append(alert)

        return True

    # ==========================================
    # 1. PERCEPTION DE LA VILLE
    # ==========================================

    def perceive(self):

        collection_requests = [
            agent for agent in self.bin_agents
            if agent.collection_requested
        ]

        available_trucks = [
            agent for agent in self.truck_agents
            if agent.truck.available
        ]

        return {
            "collection_requests": collection_requests,
            "available_trucks": available_trucks
        }

    # ==========================================
    # 2. RECUPERATION DES HORAIRES
    # ==========================================

    def get_collection_schedules(self):

        return self.knowledge_base.get_all_collection_schedules()

    # ==========================================
    # 3. CONTRAINTES DES DEMANDES DE COLLECTE
    # ==========================================

    def get_pending_collection_details(self):

        situation = self.perceive()
        schedules = self.get_collection_schedules()

        schedules_by_district = {
            schedule["district_id"]: schedule
            for schedule in schedules
        }

        pending_details = []

        for bin_agent in situation["collection_requests"]:

            bin_id = bin_agent.bin.bin_id

            bin_info = self.knowledge_base.get_bin_info(
                bin_id
            )

            district_id = bin_info["district"]

            if district_id is None:
                raise ValueError(
                    f"No district associated with bin {bin_id}."
                )

            schedule = schedules_by_district.get(
                district_id
            )

            if schedule is None:
                raise ValueError(
                    f"No collection schedule found for "
                    f"district {district_id}."
                )

            pending_details.append({
                "bin_id": bin_id,
                "district_id": district_id,
                "waste_type": bin_info["waste_type"],
                "fill_level": bin_agent.bin.fill_level,
                "authorized_start": schedule["start_hour"],
                "authorized_end": schedule["end_hour"]
            })

        return pending_details

    # ==========================================
    # 4. DECISION ET SUPERVISION
    # ==========================================

    def apply_grouped_collection(self, planned_bin_ids=()):
        """
        Regle de la ville (collecte groupee) : quand un bac d'un
        quartier demande une collecte (>= 80 %), les bacs du meme
        quartier deja remplis a 60 % au moins sont proposes aussi.
        Un camion qui va dans ce quartier les vide en passant, au lieu
        de revenir quelques heures plus tard pour eux.
        Un bac deja prevu dans une tournee le reste jusqu'a sa
        collecte. Retourne les bacs groupes.
        """
        districts = {}
        for agent in self.bin_agents:
            bin_id = agent.bin.bin_id
            districts[bin_id] = self.knowledge_base.get_bin_info(
                bin_id
            )["district"]

        urgent_districts = {
            districts[agent.bin.bin_id]
            for agent in self.bin_agents
            if agent.collection_requested
        }
        planned = set(planned_bin_ids)

        grouped = []
        for agent in self.bin_agents:
            bin_id = agent.bin.bin_id
            keep = (
                districts[bin_id] in urgent_districts
                or (agent.grouped and bin_id in planned)
            )
            if agent.set_grouped(keep):
                grouped.append(bin_id)

        return sorted(grouped)

    def decide(self):

        situation = self.perceive()
        schedules = self.get_collection_schedules()
        pending_details = self.get_pending_collection_details()

        return {
            "city": self.city.name,

            "number_of_districts": len(
                self.city.districts
            ),

            "number_of_bins": len(
                self.city.bins
            ),

            "number_of_trucks": len(
                self.city.trucks
            ),

            "pending_collections": len(
                situation["collection_requests"]
            ),

            "available_trucks": len(
                situation["available_trucks"]
            ),

            "collection_schedules": schedules,

            "pending_collection_details": pending_details
        }

    # ==========================================
    # 5. ETAT DE L'AGENT
    # ==========================================

    def get_status(self):
        return self.decide()


from pathlib import Path
from datetime import datetime, time
from owlready2 import get_ontology


class KnowledgeBase:

    def __init__(self, ontology_path=None, base_priority=1.0):

        if ontology_path is None:
            ontology_path = (
                Path(__file__).resolve().parent
                / "waste_collection.owl"
            )

        self.ontology_path = Path(ontology_path)
        self.base_priority = base_priority

        if not self.ontology_path.exists():
            raise FileNotFoundError(
                f"Ontology file not found: {self.ontology_path}"
            )

        self.onto = get_ontology(
            str(self.ontology_path)
        ).load()

        print("Knowledge Base loaded successfully.")

    # ==========================================
    # METHODES UTILITAIRES
    # ==========================================

    @staticmethod
    def _first_value(value):

        if value is None:
            return None

        if isinstance(value, (list, tuple)):
            return value[0] if value else None

        return value

    @staticmethod
    def _property_values(value):

        if value is None:
            return []

        if isinstance(value, (list, tuple)):
            return list(value)

        return [value]

    # ==========================================
    # INFORMATIONS SUR LES POUBELLES
    # ==========================================

    def get_bin(self, bin_id):

        bin_individual = self.onto[bin_id]

        if bin_individual is None:
            raise ValueError(
                f"Bin {bin_id} does not exist in the ontology."
            )

        return bin_individual

    def get_bin_info(self, bin_id):

        bin_individual = self.get_bin(bin_id)

        districts = self._property_values(
            bin_individual.locatedIn
        )

        waste_type = self._first_value(
            bin_individual.hasWasteType
        )

        return {
            "bin_id": bin_id,
            "district": (
                districts[0].name if districts else None
            ),
            "waste_type": (
                waste_type.name if waste_type else None
            )
        }

    # ==========================================
    # REGLES DE PRIORITE
    # ==========================================

    def is_market_active(self, bin_id, current_day):

        bin_individual = self.get_bin(bin_id)

        markets = self._property_values(
            bin_individual.nearMarket
        )

        day_name = current_day.strip().capitalize()
        market_day = self.onto[day_name]

        if market_day is None:
            raise ValueError(
                f"Unknown day: {current_day}"
            )

        for market in markets:

            market_days = self._property_values(
                market.hasMarketDay
            )

            if market_day in market_days:
                return True

        return False

    def is_in_sensitive_zone(self, bin_id):

        bin_individual = self.get_bin(bin_id)

        sensitive_zones = self._property_values(
            bin_individual.locatedInSensitiveZone
        )

        return len(sensitive_zones) > 0

    def get_rule_adjustment(self, condition_type):

        rules = self.onto.CollectionRule.instances()

        for rule in rules:

            rule_condition = self._first_value(
                rule.hasConditionType
            )

            if rule_condition == condition_type:

                adjustment = self._first_value(
                    rule.hasPriorityAdjustment
                )

                if adjustment is None:
                    raise ValueError(
                        f"No priority adjustment for rule: "
                        f"{condition_type}"
                    )

                return float(adjustment)

        raise ValueError(
            f"Rule not found: {condition_type}"
        )

    def get_waste_type_adjustment(self, bin_id):
        """
        Bonus des regles "waste_type" qui visent le type de dechets
        du bac (propriete appliesToWasteType).
        """
        waste_type = self._first_value(
            self.get_bin(bin_id).hasWasteType
        )

        if waste_type is None:
            return 0.0

        adjustment = 0.0

        for rule in self.onto.CollectionRule.instances():
            if self._first_value(rule.hasConditionType) != "waste_type":
                continue

            if waste_type in self._property_values(
                rule.appliesToWasteType
            ):
                value = self._first_value(rule.hasPriorityAdjustment)
                adjustment += float(value or 0.0)

        return adjustment

    def calculate_bin_priority(self, bin_id, current_day):

        priority = self.base_priority

        market_active = self.is_market_active(
            bin_id,
            current_day
        )

        sensitive_zone = self.is_in_sensitive_zone(
            bin_id
        )

        market_adjustment = 0.0
        sensitive_adjustment = 0.0

        if market_active:

            market_adjustment = self.get_rule_adjustment(
                "market_active"
            )

            priority += market_adjustment

        if sensitive_zone:

            sensitive_adjustment = self.get_rule_adjustment(
                "sensitive_zone"
            )

            priority += sensitive_adjustment

        waste_type_adjustment = self.get_waste_type_adjustment(bin_id)
        priority += waste_type_adjustment

        return {
            "bin_id": bin_id,
            "base_priority": self.base_priority,
            "waste_type_adjustment": waste_type_adjustment,
            "market_active": market_active,
            "market_adjustment": market_adjustment,
            "sensitive_zone": sensitive_zone,
            "sensitive_adjustment": sensitive_adjustment,
            "priority": priority
        }

    # ==========================================
    # HORAIRES DE COLLECTE
    # ==========================================

    def get_all_collection_schedules(self):
        """
        Recupere les horaires de collecte de tous
        les quartiers depuis l'ontologie.
        """

        schedules = []

        rules = self.onto.CollectionRule.instances()

        for rule in rules:

            condition = self._first_value(
                rule.hasConditionType
            )

            # Garder uniquement les regles horaires
            if condition != "collection_schedule":
                continue

            districts = self._property_values(
                rule.appliesToDistrict
            )

            schedule_individuals = self._property_values(
                rule.hasSchedule
            )

            if not districts:
                continue

            if not schedule_individuals:
                continue

            for district in districts:

                schedule = schedule_individuals[0]

                start_hour = self._first_value(
                    schedule.hasAuthorizedStartHour
                )

                end_hour = self._first_value(
                    schedule.hasAuthorizedEndHour
                )

                if start_hour is None or end_hour is None:
                    raise ValueError(
                        f"Incomplete schedule for "
                        f"{district.name}."
                    )

                schedules.append({
                    "district_id": district.name,
                    "start_hour": str(start_hour),
                    "end_hour": str(end_hour)
                })

        schedules.sort(
            key=lambda item: item["district_id"]
        )

        return schedules

    def get_collection_schedule(self, district_id):
        """
        Recupere l'horaire d'un seul quartier.
        """

        schedules = self.get_all_collection_schedules()

        for schedule in schedules:

            if schedule["district_id"] == district_id:
                return schedule

        raise ValueError(
            f"No collection schedule found for {district_id}."
        )

    def is_collection_time_allowed(
        self,
        district_id,
        current_time=None,
        fill_level=None,
        emergency_threshold=95.0
    ):
        """
        Verifie si l'heure est autorisee pour un quartier.
        Gere aussi les horaires qui passent minuit.

        Derogation d'urgence : si fill_level (en %) atteint
        emergency_threshold, la collecte est autorisee meme hors
        horaire, pour eviter un debordement.
        """

        schedule = self.get_collection_schedule(
            district_id
        )

        if (
            fill_level is not None
            and fill_level >= emergency_threshold
        ):
            return True

        start = datetime.strptime(
            schedule["start_hour"],
            "%H:%M"
        ).time()

        end = datetime.strptime(
            schedule["end_hour"],
            "%H:%M"
        ).time()

        if current_time is None:

            current = datetime.now().time()

        elif isinstance(current_time, str):

            current = datetime.strptime(
                current_time,
                "%H:%M"
            ).time()

        elif isinstance(current_time, time):

            current = current_time

        else:

            raise TypeError(
                "current_time must be a string HH:MM "
                "or datetime.time."
            )

        # Horaire normal : exemple 03:30 - 09:00
        if start <= end:

            allowed = start <= current <= end

        # Horaire passant minuit : exemple 17:00 - 02:00
        else:

            allowed = current >= start or current <= end

        return allowed


# ==========================================
# TEST DE LA KNOWLEDGE BASE
# ==========================================

if __name__ == "__main__":

    knowledge_base = KnowledgeBase()

    print("\n======================================")
    print("TEST : PRIORITES DES POUBELLES")
    print("======================================")

    test_cases = [
        ("B001", "Saturday"),
        ("B002", "Saturday"),
        ("B003", "Saturday")
    ]

    for bin_id, day in test_cases:

        print(f"\n--- {bin_id} ({day}) ---")

        info = knowledge_base.get_bin_info(bin_id)

        priority = knowledge_base.calculate_bin_priority(
            bin_id,
            day
        )

        print(f"Quartier : {info['district']}")
        print(f"Type de déchets : {info['waste_type']}")
        print(f"Marché actif : {priority['market_active']}")
        print(f"Zone sensible : {priority['sensitive_zone']}")
        print(f"Priorité : {priority['priority']}")

    print("\n======================================")
    print("TEST : TOUS LES HORAIRES")
    print("======================================")

    schedules = (
        knowledge_base.get_all_collection_schedules()
    )

    for schedule in schedules:

        print(
            f"{schedule['district_id']} : "
            f"{schedule['start_hour']} - "
            f"{schedule['end_hour']}"
        )

    print("\n======================================")
    print("TEST : VERIFICATION DES HORAIRES")
    print("======================================")

    schedule_tests = [
        ("D01", "04:00"),
        ("D01", "12:00"),
        ("D03", "18:00"),
        ("D03", "01:00"),
        ("D03", "12:00")
    ]

    for district_id, test_time in schedule_tests:

        allowed = (
            knowledge_base.is_collection_time_allowed(
                district_id,
                test_time
            )
        )

        print(
            f"{district_id} | "
            f"{test_time} | "
            f"{'Autorisee' if allowed else 'Non autorisee'}"
        )

import random


# B001, B002 et B003 sont réservées aux capteurs Wokwi.
PHYSICAL_BINS = ["B001", "B002", "B003"]


def initialize_virtual_bins(city):
    """
    Génère le niveau initial des 17 bacs virtuels.
    Les valeurs seront ensuite transmises par MQTT.
    Cette fonction ne modifie pas directement les objets Bin.
    """

    initial_levels = {}

    for bin_object in city.bins:
        if bin_object.bin_id not in PHYSICAL_BINS:
            initial_levels[bin_object.bin_id] = random.uniform(10, 70)

    print("\n--- Niveaux initiaux des poubelles virtuelles ---")

    for bin_id, level in initial_levels.items():
        print(f"{bin_id} : {level:.1f}%")

    return initial_levels


def update_virtual_bins(city):
    """
    Simule l'accumulation progressive des déchets.
    Retourne les nouveaux niveaux sans modifier directement les objets Bin.
    La mise à jour des objets Bin sera faite à la réception MQTT.
    """

    new_levels = {}

    for bin_object in city.bins:
        if bin_object.bin_id not in PHYSICAL_BINS:

            increase = random.uniform(0.5, 2.0)

            new_level = min(
                bin_object.fill_level + increase,
                100
            )

            new_levels[bin_object.bin_id] = new_level

    print("\n--- Evolution des poubelles virtuelles ---")

    for bin_id, level in new_levels.items():
        print(f"{bin_id} : {level:.1f}%")

    return new_levels

import random

from experiments import config as cfg


# B001, B002 et B003 sont réservées aux capteurs Wokwi.
PHYSICAL_BINS = ["B001", "B002", "B003"]

# Un capteur Wokwi est considéré silencieux après ce délai
# (secondes réelles) sans mesure : son bac est alors simulé
# comme les autres pour que la démonstration continue.
WOKWI_SILENCE_LIMIT_S = 30.0


def _district_ids_by_bin(city):
    """Associe chaque bac à l'identifiant de son quartier (D01...)."""

    return {
        bin_object.bin_id: district.district_id
        for district in city.districts
        for bin_object in district.bins
    }


def hourly_fill_rate(bin_object, district_id, day, knowledge_base,
                     base_rate=cfg.FILL_RATES["mqtt"]):
    """
    Vitesse moyenne de remplissage (%/h), même modèle que
    experiments/world.py : facteur du quartier, du week-end et
    du marché (règle de la base de connaissances).
    """

    rate = base_rate * cfg.DISTRICT_FACTOR.get(district_id, 1.0)

    if day in ("Saturday", "Sunday"):
        rate *= cfg.WEEKEND_FACTOR

    if knowledge_base is not None and knowledge_base.is_market_active(
        bin_object.bin_id, day
    ):
        rate *= cfg.MARKET_FACTOR

    return rate


def silent_physical_bins(last_seen, now, limit_s=WOKWI_SILENCE_LIMIT_S):
    """Bacs Wokwi sans mesure reçue depuis plus de limit_s secondes."""

    return [
        bin_id
        for bin_id in PHYSICAL_BINS
        if bin_id not in last_seen or now - last_seen[bin_id] > limit_s
    ]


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


def update_virtual_bins(city, day, knowledge_base, step_minutes,
                        simulated_physical_bins=()):
    """
    Simule l'accumulation des déchets pendant un pas de
    step_minutes minutes : vitesse du quartier et du jour
    multipliée par un bruit aléatoire (comme dans run_all).
    Les bacs Wokwi ne sont simulés que s'ils sont dans
    simulated_physical_bins (capteur silencieux).
    Retourne les nouveaux niveaux sans modifier directement
    les objets Bin : la mise à jour est faite à la réception MQTT.
    """

    district_ids = _district_ids_by_bin(city)
    simulated_physical_bins = set(simulated_physical_bins)
    new_levels = {}

    for bin_object in city.bins:
        if (
            bin_object.bin_id in PHYSICAL_BINS
            and bin_object.bin_id not in simulated_physical_bins
        ):
            continue

        rate = hourly_fill_rate(
            bin_object,
            district_ids.get(bin_object.bin_id),
            day,
            knowledge_base,
        )
        noise = random.uniform(*cfg.NOISE_RANGE)
        increase = rate * step_minutes / 60.0 * noise

        new_levels[bin_object.bin_id] = min(
            bin_object.fill_level + increase,
            100
        )

    print("\n--- Evolution des poubelles virtuelles ---")

    for bin_id, level in new_levels.items():
        marker = " (Wokwi silencieux)" if bin_id in PHYSICAL_BINS else ""
        print(f"{bin_id} : {level:.1f}%{marker}")

    return new_levels

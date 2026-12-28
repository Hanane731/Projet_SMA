
from pathlib import Path
from owlready2 import get_ontology


# ==========================================
# 1. CHARGEMENT DE L'ONTOLOGIE
# ==========================================

ontology_path = (
    Path(__file__).resolve().parent
    / "waste_collection.owl"
)

onto = get_ontology(str(ontology_path)).load()


def get_or_create(cls, individual_name):
    """Create an individual only if it does not exist."""

    individual = onto[individual_name]

    if individual is None:
        individual = cls(individual_name)

    return individual


def add_relation_once(individual, property_name, value):
    """Add a relation only if it does not already exist."""

    relation = getattr(individual, property_name)

    if value not in relation:
        relation.append(value)


# ==========================================
# 2. CREATION DE LA VILLE
# ==========================================

city = get_or_create(onto.City, "Smart_City")
city.hasName = "Smart City"


# ==========================================
# 3. CREATION DES QUARTIERS
# ==========================================

districts = {}

for number in range(1, 5):

    district_id = f"D{number:02d}"

    district = get_or_create(
        onto.District,
        district_id
    )

    district.hasName = f"District {number}"

    districts[district_id] = district

    add_relation_once(city, "hasDistrict", district)


# ==========================================
# 4. CREATION DES TYPES DE DECHETS
# ==========================================

waste_types = [
    "plastic",
    "paper",
    "glass",
    "organic",
    "metal",
    "general"
]

waste_type_individuals = {
    name: onto[name.capitalize()]
    for name in waste_types
}


# ==========================================
# 5. CREATION DES 20 POUBELLES
# ==========================================

for number in range(1, 21):

    bin_id = f"B{number:03d}"

    district_number = (number - 1) // 5 + 1
    district_id = f"D{district_number:02d}"

    waste_type = waste_types[
        (number - 1) % len(waste_types)
    ]

    bin_individual = get_or_create(
        onto.Bin,
        bin_id
    )

    bin_individual.hasBinId = bin_id
    bin_individual.hasName = bin_id

    district = districts[district_id]

    add_relation_once(
        bin_individual,
        "locatedIn",
        district
    )

    bin_individual.hasWasteType = (
        waste_type_individuals[waste_type]
    )


# ==========================================
# 6. CREATION D'UN MARCHE
# ==========================================

market = get_or_create(
    onto.Market,
    "Market_D01"
)

market.hasName = "Market District 1"

saturday = onto.Saturday

if saturday is None:
    raise ValueError(
        "Saturday does not exist in the ontology."
    )

add_relation_once(
    market,
    "hasMarketDay",
    saturday
)

bin_001 = onto.B001

add_relation_once(
    bin_001,
    "nearMarket",
    market
)


# ==========================================
# 7. CREATION D'UN HOPITAL
# ==========================================

hospital = get_or_create(
    onto.Hospital,
    "Hospital_D01"
)

hospital.hasName = "Hospital District 1"

bin_002 = onto.B002

add_relation_once(
    bin_002,
    "locatedInSensitiveZone",
    hospital
)


# ==========================================
# 7b. CREATION D'UNE ECOLE (zone sensible)
# ==========================================

school = get_or_create(
    onto.School,
    "School_D03"
)

school.hasName = "School District 3"

bin_012 = onto.B012

add_relation_once(
    bin_012,
    "locatedInSensitiveZone",
    school
)

# ==========================================
# 8. REGLES DE PRIORITE
# ==========================================

market_rule = get_or_create(
    onto.CollectionRule,
    "MarketPriorityRule"
)

market_rule.hasConditionType = "market_active"
market_rule.hasPriorityAdjustment = 0.5
market_rule.hasDescription = (
    "Increase bin priority when a nearby market is active."
)

sensitive_rule = get_or_create(
    onto.CollectionRule,
    "SensitiveZonePriorityRule"
)

sensitive_rule.hasConditionType = "sensitive_zone"
sensitive_rule.hasPriorityAdjustment = 0.7
sensitive_rule.hasDescription = (
    "Increase bin priority in a sensitive zone."
)


# Type de dechets : les dechets organiques se degradent vite
# (odeurs, insectes), leur bac est plus prioritaire.
organic_rule = get_or_create(
    onto.CollectionRule,
    "OrganicWastePriorityRule"
)
organic_rule.hasConditionType = "waste_type"
organic_rule.hasPriorityAdjustment = 0.3
organic_rule.hasDescription = (
    "Increase bin priority for organic waste (fast decay)."
)
add_relation_once(
    organic_rule,
    "appliesToWasteType",
    onto.Organic
)

# ==========================================
# 9. HORAIRES DE COLLECTE PAR QUARTIER
# ==========================================

collection_schedules = {
    "D01": ("03:30", "09:00"),
    "D02": ("03:30", "09:00"),
    "D03": ("17:00", "02:00"),
    "D04": ("17:00", "02:00")
}

for district_id, hours in collection_schedules.items():

    start_hour, end_hour = hours
    district = districts[district_id]

    # Creation de l'horaire
    schedule = get_or_create(
        onto.CollectionSchedule,
        f"Schedule_{district_id}"
    )

    schedule.hasName = f"Collection schedule {district_id}"
    schedule.hasAuthorizedStartHour = start_hour
    schedule.hasAuthorizedEndHour = end_hour

    # Creation de la regle associee au quartier
    rule = get_or_create(
        onto.CollectionRule,
        f"CollectionScheduleRule_{district_id}"
    )

    rule.hasConditionType = "collection_schedule"
    rule.hasDescription = (
        f"Authorized collection hours for {district_id}."
    )

    add_relation_once(
        rule,
        "appliesToDistrict",
        district
    )

    add_relation_once(
        rule,
        "hasSchedule",
        schedule
    )


# ==========================================
# 10. SAUVEGARDE DE L'ONTOLOGIE
# ==========================================

onto.save(
    file=str(ontology_path),
    format="rdfxml"
)


# ==========================================
# 11. AFFICHAGE DU RESULTAT
# ==========================================

print("======================================")
print("Ontologie mise a jour avec succes !")
print("======================================")

print("\nVille :")
print(f"- {city.hasName}")

print("\nQuartiers et horaires de collecte :")

for district_id, hours in collection_schedules.items():

    print(
        f"- {district_id} : "
        f"{hours[0]} - {hours[1]}"
    )

print("\nPoubelles :")
print("- Nombre total : 20")
print("- B001 : pres du marche")
print("- B002 : dans une zone sensible (hopital)")
print("- B012 : dans une zone sensible (ecole)")
print("- B004, B010, B016 : dechets organiques")

print("\nRegles de priorite :")
print("- Marche actif : +0.5")
print("- Zone sensible : +0.7")
print("- Dechets organiques : +0.3")

print("\nNombre de regles horaires :")
print(len(collection_schedules))

print("\nFichier sauvegarde :")
print(ontology_path)

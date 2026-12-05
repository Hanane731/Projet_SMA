
from pathlib import Path
from owlready2 import *

# =====================================================
# 1. Creation de l'ontologie
# =====================================================

onto = get_ontology(
    "http://www.example.org/waste_collection.owl"
)

with onto:

    # =================================================
    # 2. Classes principales
    # =================================================

    class City(Thing):
        pass

    class District(Thing):
        pass

    class Bin(Thing):
        pass

    class WasteType(Thing):
        pass

    class SensitiveZone(Thing):
        pass

    class Hospital(SensitiveZone):
        pass

    class School(SensitiveZone):
        pass

    class Market(Thing):
        pass

    class MarketDay(Thing):
        pass

    class CollectionRule(Thing):
        pass

    class CollectionSchedule(Thing):
        pass

    # =================================================
    # 3. Relations entre les classes (ObjectProperty)
    # =================================================

    class hasDistrict(ObjectProperty):
        domain = [City]
        range = [District]

    class locatedIn(ObjectProperty):
        domain = [Bin]
        range = [District]

    class hasWasteType(ObjectProperty, FunctionalProperty):
        domain = [Bin]
        range = [WasteType]

    class nearMarket(ObjectProperty):
        domain = [Bin]
        range = [Market]

    class hasMarketDay(ObjectProperty):
        domain = [Market]
        range = [MarketDay]

    class locatedInSensitiveZone(ObjectProperty):
        domain = [Bin]
        range = [SensitiveZone]

    class appliesToDistrict(ObjectProperty):
        domain = [CollectionRule]
        range = [District]

    class appliesToWasteType(ObjectProperty):
        domain = [CollectionRule]
        range = [WasteType]

    class hasSchedule(ObjectProperty):
        domain = [CollectionRule]
        range = [CollectionSchedule]

    # =================================================
    # 4. Proprietes de donnees (DataProperty)
    # =================================================

    class hasName(DataProperty, FunctionalProperty):
        range = [str]

    class hasBinId(DataProperty, FunctionalProperty):
        domain = [Bin]
        range = [str]

    class hasPriorityAdjustment(DataProperty, FunctionalProperty):
        domain = [CollectionRule]
        range = [float]

    class hasConditionType(DataProperty, FunctionalProperty):
        domain = [CollectionRule]
        range = [str]

    class hasDescription(DataProperty, FunctionalProperty):
        domain = [CollectionRule]
        range = [str]

    class hasAuthorizedStartHour(DataProperty, FunctionalProperty):
        domain = [CollectionSchedule]
        range = [str]

    class hasAuthorizedEndHour(DataProperty, FunctionalProperty):
        domain = [CollectionSchedule]
        range = [str]

    # =================================================
    # 5. Types de dechets
    # =================================================

    waste_types = [
        "Plastic",
        "Paper",
        "Glass",
        "Organic",
        "Metal",
        "General"
    ]

    for waste_name in waste_types:
        WasteType(waste_name)

    # =================================================
    # 6. Jours de la semaine
    # =================================================

    days = [
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday"
    ]

    for day_name in days:
        MarketDay(day_name)

    # =================================================
    # 7. Regles de priorite
    # =================================================

    market_rule = CollectionRule("MarketPriorityRule")
    market_rule.hasConditionType = "market_active"
    market_rule.hasPriorityAdjustment = 0.5
    market_rule.hasDescription = (
        "Increase bin priority when a nearby market is active."
    )

    sensitive_rule = CollectionRule("SensitiveZonePriorityRule")
    sensitive_rule.hasConditionType = "sensitive_zone"
    sensitive_rule.hasPriorityAdjustment = 0.7
    sensitive_rule.hasDescription = (
        "Increase bin priority when it is located in a sensitive zone."
    )

# =====================================================
# 8. Enregistrement du fichier OWL
# =====================================================

output_file = Path(__file__).resolve().parent / "waste_collection.owl"

onto.save(
    file=str(output_file),
    format="rdfxml"
)

# =====================================================
# 9. Affichage des informations
# =====================================================

print("======================================")
print("Creation de l'ontologie terminee !")
print("======================================")

print("\nClasses creees :")
for cls in onto.classes():
    print("-", cls.name)

print("\nNombre de classes :", len(list(onto.classes())))
print("Nombre de relations :", len(list(onto.object_properties())))
print("Nombre de proprietes de donnees :",
      len(list(onto.data_properties())))

print("\nFichier OWL enregistre ici :")
print(output_file)

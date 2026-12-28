# Base de connaissances OWL : `waste_collection.owl`

L'ontologie décrit la ville, les quartiers, les bacs et les règles de collecte.
Le programme la lit avec **owlready2**, sans raisonneur : il lit seulement les
individus et leurs propriétés, donc Java n'est pas nécessaire.

| Fichier | Rôle |
|---|---|
| `create_ontology.py` | crée le schéma : classes, propriétés, types de déchets, jours, règles de priorité |
| `populate_ontology.py` | ajoute les individus : ville, quartiers, 20 bacs, marché, hôpital, école, règle sur les déchets organiques, horaires |
| `knowledge_base.py` | classe `KnowledgeBase`, utilisée par les agents et par le mode expériences |
| `waste_collection.owl` | le fichier produit (RDF/XML), IRI `http://www.example.org/waste_collection.owl` |

Pour recréer le fichier OWL :

```bash
python knowledge/create_ontology.py
python knowledge/populate_ontology.py
python knowledge/knowledge_base.py     # affiche les priorités et les horaires
```

## 1. Classes

| Classe | Parent | Individus dans le fichier |
|---|---|---|
| `City` | Thing | `Smart_City` |
| `District` | Thing | `D01`, `D02`, `D03`, `D04` |
| `Bin` | Thing | `B001` … `B020` (5 bacs par quartier : B001–B005 dans D01, …, B016–B020 dans D04) |
| `WasteType` | Thing | `Plastic`, `Paper`, `Glass`, `Organic`, `Metal`, `General` |
| `Market` | Thing | `Market_D01` |
| `MarketDay` | Thing | les 7 jours, de `Monday` à `Sunday` |
| `SensitiveZone` | Thing | (classe mère) |
| `Hospital` | SensitiveZone | `Hospital_D01` |
| `School` | SensitiveZone | `School_D03` |
| `CollectionRule` | Thing | 3 règles de priorité et 4 règles d'horaire (voir plus bas) |
| `CollectionSchedule` | Thing | `Schedule_D01` … `Schedule_D04` |

## 2. Propriétés objet (relations)

| Propriété | Domaine → Portée | Utilisation |
|---|---|---|
| `hasDistrict` | City → District | la ville et ses 4 quartiers |
| `locatedIn` | Bin → District | quartier du bac (`get_bin_info`) |
| `hasWasteType` | Bin → WasteType (fonctionnelle) | type de déchets du bac |
| `nearMarket` | Bin → Market | B001 → Market_D01 |
| `hasMarketDay` | Market → MarketDay | Market_D01 → Saturday |
| `locatedInSensitiveZone` | Bin → SensitiveZone | B002 → Hospital_D01, B012 → School_D03 |
| `appliesToDistrict` | CollectionRule → District | règle d'horaire → quartier |
| `hasSchedule` | CollectionRule → CollectionSchedule | règle d'horaire → plage horaire |
| `appliesToWasteType` | CollectionRule → WasteType | OrganicWastePriorityRule → Organic |

## 3. Propriétés de données

| Propriété | Domaine | Type | Exemple |
|---|---|---|---|
| `hasName` | tous | str | `"District 1"` |
| `hasBinId` | Bin | str | `"B001"` |
| `hasConditionType` | CollectionRule | str | `market_active`, `sensitive_zone`, `waste_type`, `collection_schedule` |
| `hasPriorityAdjustment` | CollectionRule | float | 0.5, 0.7 ou 0.3 |
| `hasDescription` | CollectionRule | str | texte de la règle |
| `hasAuthorizedStartHour` | CollectionSchedule | str `HH:MM` | `"03:30"` |
| `hasAuthorizedEndHour` | CollectionSchedule | str `HH:MM` | `"09:00"` |

## 4. Règles de priorité et poids w_b

| Règle (individu) | `hasConditionType` | `hasPriorityAdjustment` | Condition |
|---|---|---|---|
| `MarketPriorityRule` | `market_active` | +0.5 | le bac est près d'un marché (`nearMarket`) et le jour simulé est un jour de ce marché (`hasMarketDay`) |
| `SensitiveZonePriorityRule` | `sensitive_zone` | +0.7 | le bac est dans une zone sensible (`locatedInSensitiveZone`) : hôpital ou école |
| `OrganicWastePriorityRule` | `waste_type` | +0.3 | le type de déchets du bac (`hasWasteType`) est visé par la règle (`appliesToWasteType` = Organic) : les déchets organiques se dégradent vite (odeurs, insectes) |

`KnowledgeBase.calculate_bin_priority(bin_id, jour)` calcule le poids w_b :

```
w_b = 1.0 (priorité de base)
      + 0.5 si un marché proche est actif ce jour-là
      + 0.7 si le bac est dans une zone sensible
      + 0.3 si son type de déchets est organique
```

La valeur de chaque bonus est lue dans l'ontologie avec
`get_rule_adjustment(condition_type)` et `get_waste_type_adjustment(bin_id)`. Pour changer un bonus, il suffit de
modifier le fichier OWL, sans toucher au code. On obtient ces valeurs (vérifiées
avec `knowledge_base.py`) :

| Bac | Lundi | Samedi | Raison |
|---|---|---|---|
| B001 | 1.0 | **1.5** | marché du samedi |
| B002 | **1.7** | **1.7** | hôpital (tous les jours) |
| B012 | **1.7** | **1.7** | école (tous les jours) |
| B004, B010, B016 | **1.3** | **1.3** | déchets organiques |
| autres bacs | 1.0 | 1.0 | aucune règle |

w_b entre dans l'utilité d'un camion c :
U_c = Σ_b w_b · f_b − c · δ, où f_b est le remplissage du bac (de 0 à 1) prévu à l'arrivée du camion et δ la
distance de la tournée, retour au dépôt compris. Un bac prioritaire
rapporte donc plus. Il est servi plus tôt, ou par un camion plus loin.
Le calcul est fait dans `TruckAgent.calculate_request_utility`, dans les
offres CBBA, et dans `experiments/world.py` (mode expériences).

## 5. Horaires de collecte

Chaque quartier a une règle `CollectionScheduleRule_Dxx`
(`hasConditionType = collection_schedule`) reliée à son quartier
(`appliesToDistrict`) et à sa plage horaire (`hasSchedule`) :

| Quartier | Début | Fin | Remarque |
|---|---|---|---|
| D01 | 03:30 | 09:00 | centre, collecte tôt le matin |
| D02 | 03:30 | 09:00 | |
| D03 | 17:00 | 02:00 | la plage passe minuit |
| D04 | 17:00 | 02:00 | la plage passe minuit |

`is_collection_time_allowed(quartier, heure, fill_level)` gère les plages qui
passent minuit : si début > fin, l'heure est autorisée quand
heure ≥ début **ou** heure ≤ fin.

Pour une offre CBBA, l'horaire est vérifié à l'**heure d'arrivée** prévue au
bac (`check_route_feasibility`, qui appelle `game/utility.is_feasible`), et pas
à l'heure actuelle. Un camion peut donc proposer à 03:00 un bac de D01 s'il
arrive après 03:30.

## 6. Dérogation d'urgence à 95 %

Un bac rempli à **95 % ou plus** peut être collecté **hors horaire**, pour
éviter un débordement. Cette règle est appliquée à deux endroits, avec le
même seuil :

- `KnowledgeBase.is_collection_time_allowed(..., fill_level, emergency_threshold=95.0)`
  autorise la collecte si `fill_level ≥ 95` (en %) ;
- `game/utility.is_feasible` : la tâche est faisable à toute heure si
  `fill ≥ emergency_fill` (0.95). La valeur vient de
  `TruckAgent.EMERGENCY_FILL` et de `experiments/config.py`.

Le seuil de 95 % est un paramètre du code. Il n'est **pas** stocké dans le
fichier OWL. Les horaires et les bonus de priorité, eux, sont bien dans
l'ontologie.

## 7. Limites connues

Ces limites ne sont pas des erreurs : le programme fonctionne. Ce sont des
améliorations possibles, mais facultatives.

- Les deux règles de priorité sont écrites dans `create_ontology.py` **et**
  dans `populate_ontology.py`. Ce n'est pas grave, car `get_or_create`
  évite les doublons.
- Le jour de marché est représenté par l'individu `Saturday` de la classe
  `MarketDay`. Les 7 jours de la semaine sont des `MarketDay`, même si un
  seul est un vrai jour de marché.

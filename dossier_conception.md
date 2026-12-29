---
title: "Dossier de conception — Collecte dynamique des déchets (sujet 13)"
subtitle: "Diagramme de classes UML, diagrammes de séquence et protocole MQTT"
lang: fr
---

# 1. Objet et périmètre

Ce dossier répond à la section 6 du cahier des charges (« Conception exigée : UML et protocole MQTT »). Il décrit le système **tel qu'il est codé** dans `Projet_SMA` (version du 27/12/2026) : les noms de classes, d'attributs, de méthodes et de topics sont ceux du code. Quand un diagramme regroupe ou nomme quelque chose qui n'existe pas tel quel dans le code, c'est signalé (section 2.3).

Les libellés des diagrammes sont en anglais, pour être repris directement dans l'article IEEE. Chaque diagramme existe en deux versions :

| Diagramme | Version complète (dossier) | Version compacte (article) |
|---|---|---|
| Classes | `figures/class_diagram.*` | `figures/class_diagram_article.*` |
| Séquence : cycle de décision | `figures/sequence_decision_cycle.*` | `figures/sequence_decision_cycle_article.*` |
| Séquence : panne d'un camion | `figures/sequence_truck_failure.*` | `figures/sequence_truck_failure_article.*` |

Chaque figure est fournie en PNG (300 dpi), SVG et PDF vectoriel (à utiliser dans LaTeX). Les sources PlantUML sont dans `uml/`.

Contenu du dossier :

```
conception/
├── dossier_conception.md / .docx   ce document
├── uml/                            sources PlantUML (.puml)
├── figures/                        PNG, SVG, PDF
└── mqtt/
    ├── specification_mqtt.md       spécification complète du protocole
    ├── message.schema.json         schéma JSON commun des messages
    └── securite/                   mosquitto.conf, acl, creer_comptes.sh (bonus)
```

# 2. Diagramme de classes

![Diagramme de classes complet](figures/class_diagram.png)

La version compacte pour l'article garde les mêmes classes et relations principales, avec seulement les attributs et méthodes clés :

![Diagramme de classes, version article](figures/class_diagram_article.png)

## 2.1 Classes demandées par le cahier des charges

| Exigence (section 6.1) | Classe(s) du code | Fichier |
|---|---|---|
| Classe abstraite `Agent` | `Agent` (ABC) : `perceive()`, `decide()` abstraites | `agents/base_agent.py` |
| `UtilityAgent` avec la décision $a^* = \arg\max_a U(a)$ | `UtilityAgent.select_best_action(actions)` = `max(actions, key=calculate_utility)` | `agents/base_agent.py` |
| Agents spécialisés par héritage | `BinAgent`, `DepotAgent`, `CityAgent` héritent de `Agent` ; `TruckAgent` hérite de `UtilityAgent` | `agents/*.py` |
| `UtilityFunction` avec ses paramètres | `UtilityFunction(distance_cost=λ)`, `calculate(w_b, f_b, d)` | `agents/utility_function.py` |
| Base de connaissances et interrogation | `KnowledgeBase` (Owlready2) sur `waste_collection.owl` ; classe OWL `CollectionRule` (`hasConditionType`, `hasPriorityAdjustment`) | `knowledge/` |
| `Sensor`, `Actuator` | `Sensor.measure_fill_level()`, `Actuator.activate()/deactivate()` | `models/sensor.py`, `models/actuator.py` |
| `MqttClient` et `Message` | `MqttClient` (LWT, boîte de réception), `TruckPresence` (client d'un camion), `Message` (dataclass) | `mqtt/client.py`, `mqtt/truck_presence.py`, `mqtt/message.py` |
| `ConsensusAlgorithm`, `Game`, `Strategy` | `Strategy` + 5 stratégies concrètes (patron Strategy) ; CBBA dans `TruckAgent` + observateur `CBBAConsensus` ; jeu dans `game/` | `experiments/strategies.py`, `simulation/cbba_consensus.py`, `game/` |

**Patron Strategy.** `Strategy.plan(world, minute, task_ids, truck_ids) -> Plan` est la seule interface que le simulateur appelle. Les quatre scénarios de comparaison sont des sous-classes interchangeables : `SelfishStrategy` (1, égoïstes), `NashStrategy` (2, équilibre de Nash par meilleure réponse), `CBBAStrategy` (3, consensus distribué, qui fait tourner de vrais `TruckAgent`), `OptimumStrategy` (4, optimum centralisé exact) ; `FixedRoutesStrategy` sert de référence pour la question 3. Le même choix est disponible en direct avec `main_cbba.py --scenario`.

## 2.2 Relations et multiplicités

| Relation | Type | Multiplicités | Justification dans le code |
|---|---|---|---|
| `Agent` ← `UtilityAgent`, `BinAgent`, `DepotAgent`, `CityAgent` | héritage | — | `class BinAgent(Agent)` … |
| `UtilityAgent` ← `TruckAgent` | héritage | — | `class TruckAgent(UtilityAgent)` |
| `MqttClient` ← `TruckPresence` | héritage | — | `class TruckPresence(MqttClient)` |
| `Strategy` ← 5 stratégies | héritage | — | `experiments/strategies.py` |
| `BinAgent` ◆— `Sensor` | composition | 1 — 1 | le capteur est créé dans `BinAgent.__init__` et vit avec lui |
| `TruckAgent` ◆— `Actuator` | composition | 1 — 1 | créé dans `TruckAgent.__init__` |
| `KnowledgeBase` ◆— `Ontology` | composition | 1 — 1 | `self.onto = get_ontology(...).load()` |
| `Ontology` ◆— `CollectionRule` | composition | 1 — * | individus OWL de l'ontologie |
| `City` ◆— `District` | composition | 1 — * | `City.add_district` |
| `TruckAgent` ◇— `UtilityFunction` | agrégation | * — 1 | injectée (`utility_function=`) ou créée par défaut |
| `CityAgent` ◇— `BinAgent`, `TruckAgent` | agrégation | 1 — * | listes reçues au constructeur, pas créées par la ville |
| `DepotAgent` ◇— `TruckAgent` | agrégation | 1 — 1..* | flotte gérée par le dépôt |
| `City` ◇— `Bin`, `Truck` | agrégation | 1 — * | `add_bin`, `add_truck` |
| `BinAgent` → `Bin`, `Sensor` → `Bin`, `TruckAgent` → `Truck` | association | 1 — 1 | attributs `bin`, `truck` |
| `TruckAgent`, `CityAgent` → `KnowledgeBase` | association | * — 1 | une base partagée, interrogée (`calculate_bin_priority`, `get_bin_info`, horaires) |
| `TruckAgent` — `TruckPresence` | association | 1 — 1 | chaque camion a sa connexion MQTT |
| `TruckAgent` — `TruckAgent` | association réflexive | * — * | pairs CBBA (`active_peers`, `peer_states`), via MQTT |
| `MqttClient`, `mqtt_client`, `CBBAConsensus` ⇢ `Message` | dépendance | — | sérialisation / lecture du format commun |
| `CBBAStrategy` ⇢ `TruckAgent` | dépendance | — | le scénario CBBA exécute les vrais agents |

**Interrogation de la base de connaissances par un agent.** `TruckAgent.calculate_request_utility(b)` appelle `KnowledgeBase.calculate_bin_priority(b, day)`, qui combine `is_market_active` (marché le jour courant), `is_in_sensitive_zone` (hôpital, école), `get_waste_type_adjustment` et les ajustements des règles `CollectionRule`. Le résultat est le poids $w_b$ de la fonction d'utilité. `is_collection_time_allowed` donne la fenêtre horaire du quartier, avec dérogation d'urgence à 95 %.

## 2.3 Abstractions propres au diagramme (à signaler dans l'article)

Ces éléments sont des choix de présentation ; ils ne correspondent pas à une classe Python du même nom :

1. **`game «modules»`** : les fonctions de `game/utility.py`, `game/nash.py`, `game/subsets.py`, `game/coalition.py` (utilité de tournée $U_c(B_c)$, équilibres de Nash, prix de l'anarchie, optimum par programmation dynamique, valeurs de Shapley) sont regroupées dans une seule boîte. Le code n'a pas de classe `Game`.
2. **`mqtt_client «module»`** : les fonctions de publication (`publish_virtual_levels`, `publish_bin_alert`, `publish_truck_route`…) et `start_mqtt` sont des fonctions de module, pas une classe.
3. **ConsensusAlgorithm** : il n'y a pas de classe dédiée. CBBA est réparti entre les méthodes de `TruckAgent` (`build_cbba_bundle`, `merge_cbba_states`, `consensus_step`, `remove_peer`), ce qui est cohérent avec un algorithme **distribué** (chaque camion décide seul), et l'observateur passif `CBBAConsensus`, qui ne commande rien et mesure la convergence.
4. **`Ontology`** représente l'objet Owlready2 (`KnowledgeBase.onto`) ; ses classes OWL sont listées dans la boîte.
5. **Association `TruckAgent — TruckPresence`** : elle est tenue par `main_cbba.py` (dictionnaire `truck_presences[truck_id]`), pas par un attribut de `TruckAgent`.
6. **`Sensor` et `Actuator` ne publient pas eux-mêmes** sur MQTT : le niveau mesuré est publié par les fonctions de `mqtt_client`, et l'état de l'actionneur par `TruckPresence.publish_status()`. Le diagramme le montre par des dépendances.
7. **`UtilityFunction` calcule l'offre par bac** $U(b) = w_b f_b - \lambda\,d_b$ (utilisée par CBBA pour les insertions). L'utilité de tournée $U_c(B_c) = \sum_{b \in B_c} w_b f_b - \lambda\,\delta(B_c)$ est calculée par `game.utility.route_utility`. Une petite modification du code (faire porter $U_c(B_c)$ par `UtilityFunction` ou la faire déléguer à `game.utility`) alignerait exactement le code et le diagramme.
8. Dans la version article, les cinq stratégies concrètes sont dans une seule boîte pour gagner de la place ; la version complète les montre séparément.
9. Les adaptateurs Mesa (`WasteCollectionModel`, `BinAgentAdapter`, `TruckAgentAdapter`…, `simulation/waste_collection_model.py`) ne sont pas dessinés : ils n'ajoutent pas de concept de conception.

# 3. Diagramme de séquence : un cycle de décision complet

![Cycle de décision](figures/sequence_decision_cycle.png)

Le diagramme suit une étape de `main_cbba.py` (scénario `cbba`). Correspondance avec les 7 points exigés (section 6.2) :

| Point exigé | Messages | Ce qui se passe dans le code |
|---|---|---|
| 1. Mesure publiée par un capteur, reçue par l'agent via le broker | 1–5 | Wokwi publie `{"POU_01": 87}` ; le superviseur la convertit et la republie au format commun sur `city/{q}/bin/B001/level` (QoS 0) ; abonné à `city/#`, il met à jour le bac, lu par `BinAgent.perceive()` via `Sensor` |
| 2. Mise à jour de l'état interne $S_t = Model(S_{t-1}, O_t, A_{t-1})$ | 6–7 | `update_fill_model` : vitesse de remplissage lissée (α = 0,3) ; une baisse due à une collecte ($A_{t-1}$) n'est pas comptée ; `decide()` : demande si ≥ 80 % ; alerte QoS 1 (8–11) |
| 3. Interrogation de la base de connaissances | 10, 12–16 | district du bac ; `calculate_bin_priority` (marché, zone sensible, type de déchet) → $w_b$ ; fenêtre horaire |
| 4. Calcul des utilités | 17–21 | remplissage prévu à l'arrivée ; `UtilityFunction.calculate` ; faisabilité (capacité, $T_{max}$ = 240 min) ; construction du *bundle* |
| 5. Itérations du consensus (fragment `loop`) | 22–33 | publication des états CBBA (QoS 1), réception des pairs, `consensus_step()` |
| 6. Fragment `alt` : convergence ou délai maximal | 28–31 | (6a) tous les camions annoncent la convergence avec les mêmes gagnants ; (6b) 20 itérations par épisode ou 5 s par tour : seules les tâches sur lesquelles tous les pairs sont d'accord sont confirmées |
| 7. Commande à l'actionneur et réception de son état réel | 34–40 | route publiée (QoS 1, retenue) ; `Actuator.activate()` ; état réel publié sur `fleet/truck/i/status` ; le superviseur vérifie que l'état est conforme à la route |

Version compacte pour l'article :

![Cycle de décision, version article](figures/sequence_decision_cycle_article.png)

# 4. Diagramme de séquence : panne d'un camion pendant le consensus

![Panne d'un camion](figures/sequence_truck_failure.png)

Ce diagramme correspond à `python main_cbba.py --scenario cbba --failure T002:20`, exécuté le 13/12 avec Mosquitto : le LWT est reçu par les 3 autres camions, le dépôt efface la route retenue de T002, et B010 est réattribué à T004 en 1 itération.

Points clés :

- **Détection sans message du camion en panne** : le testament est déclaré à la connexion ; c'est le broker qui publie `offline` après environ 1,5 × keepalive (15 s).
- **Fragment `alt`** : si le LWT arrive pendant un tour CBBA, les pairs retirent T002 de `active_peers` et n'attendent plus son état ; si le tour attendait déjà l'état de T002, il se termine au délai de 5 s et la panne est traitée au début de l'étape suivante (`check_truck_failures`).
- **Réattribution distribuée** : chaque camion restant libère lui-même les bacs de T002 (`remove_peer`) et ouvre un nouvel épisode. L'observateur et le dépôt ne choisissent pas le nouveau camion.
- **Nettoyage** : le `DepotAgent` remplace la route retenue de T002 par une route vide.

Version compacte pour l'article :

![Panne, version article](figures/sequence_truck_failure_article.png)

# 5. Protocole MQTT

La spécification complète est dans `mqtt/specification_mqtt.md`. Résumé :

| Topic | Rôle | QoS | Retenu |
|---|---|---|---|
| `city/{quartier}/bin/{id}/level` | taux de remplissage du bac | 0 | non |
| `city/{quartier}/bin/{id}/alert` | demande de collecte (≥ 80 %) | 1 | non |
| `fleet/truck/{id}/position` | position du camion (prévu, voir section 8) | 0 | non |
| `fleet/consensus/state/{camion}` | état CBBA (remplace `fleet/task/{bac}/bid/{camion}`) | 1 | non |
| `fleet/truck/{id}/route` | commande de tournée (actionneur) | 1 | oui |
| `fleet/truck/{id}/status` | état réel de l'actionneur | 1 | oui |
| `sma/agent/{id}/statut` | présence online/offline, LWT | 1 | oui |
| `sma/poubelles/test/Projet13/mesures` | entrée brute Wokwi | 0 | non |

- **Jokers** : `city/#` (tous les bacs, tous les quartiers), `fleet/consensus/state/+`, `sma/agent/+/statut`, `fleet/truck/+/route|status|position`.
- **QoS 2 n'est pas utilisé** : tous les messages QoS 1 sont idempotents (états complets, doublons filtrés par horodatage et émetteur, états retenus réécrits).
- **LWT** : `sma/agent/{id}/statut = offline`, QoS 1, retenu, keepalive 10 s ; un `offline` retenu d'une exécution précédente est ignoré.
- **Format commun** : `timestamp`, `sender_id`, `value`, `unit` (classe `Message`, schéma `mqtt/message.schema.json`). Correspondance avec le cahier : horodatage = `timestamp`, identifiant de l'émetteur = `sender_id`, valeur = `value`, unité = `unit`.
- **Sécurité (bonus)** : proposition pour Mosquitto (authentification et ACL par camion avec `%u`, testées sur la version 2.0.18 ; TLS sur 8883, non testé), non encore branchée dans le code.

# 6. Intégration dans l'article IEEE

Dans un article IEEE à deux colonnes, utiliser les **PDF vectoriels** des versions compactes, sur toute la largeur de la page (`figure*`) :

```latex
\begin{figure*}[t]
  \centering
  \includegraphics[width=\textwidth]{figures/class_diagram_article.pdf}
  \caption{UML class diagram of the multi-agent system (main attributes and
  methods; the full diagram is in the design dossier).}
  \label{fig:class}
\end{figure*}

\begin{figure*}[t]
  \centering
  \includegraphics[width=0.92\textwidth]{figures/sequence_decision_cycle_article.pdf}
  \caption{Sequence of one decision cycle, from the bin sensor to the truck
  actuator, with the CBBA consensus loop and its convergence / timeout
  alternative.}
  \label{fig:seq-cycle}
\end{figure*}

\begin{figure*}[t]
  \centering
  \includegraphics[width=0.72\textwidth]{figures/sequence_truck_failure_article.pdf}
  \caption{Truck failure during the consensus: detection by the MQTT Last
  Will and Testament and re-assignment of its bins.}
  \label{fig:seq-failure}
\end{figure*}
```

Les deux diagrammes de séquence compacts sont placés en pleine largeur (`figure*`), comme ci-dessus. Notation : le coût par kilomètre est noté λ (paramètre `distance_cost` du code) ; `c` désigne un camion. Les versions complètes sont destinées au dossier (format A4 paysage ou A3).

# 7. Régénérer les figures

```bash
# PlantUML (Java) + Graphviz
java -DPLANTUML_LIMIT_SIZE=16384 -jar plantuml.jar -tpng uml/*.puml
java -DPLANTUML_LIMIT_SIZE=16384 -jar plantuml.jar -tsvg uml/*.puml
# PDF vectoriel depuis le SVG
python -c "import cairosvg,glob; [cairosvg.svg2pdf(url=f, write_to=f[:-4]+'.pdf') for f in glob.glob('uml/*.svg')]"
```

On peut aussi coller une source `.puml` sur le serveur en ligne de PlantUML ou utiliser l'extension PlantUML de VS Code.

# 8. Limites et perspectives

Le prototype couvre le cycle complet, de la mesure du capteur à la commande du camion. Cinq limites sont connues ; chacune est suivie de l'évolution envisagée :

1. **Utilité de tournée.** `UtilityFunction` calcule l'utilité d'un bac ; l'utilité d'une tournée $U_c(B_c)$ est calculée séparément, par `game.utility.route_utility` (section 2.3, point 7). Perspective : regrouper les deux calculs dans `UtilityFunction`.
2. **Adresse du broker.** Elle est définie par une constante du code (`MQTT_BROKER = "broker.hivemq.com"`). Perspective : la lire dans une variable d'environnement ou une option `--broker`.
3. **Sécurité.** Le code n'utilise ni authentification, ni TLS, ni ACL. Une configuration Mosquitto est proposée dans `mqtt/securite/` ; l'authentification et les ACL ont été testées, mais pas TLS. Perspective : la brancher dans `MqttClient` et `start_mqtt`.
4. **Horodatage du LWT.** Le testament est préparé à la connexion : son `timestamp` est donc celui de la connexion, pas celui de la panne. Perspective : enregistrer aussi l'heure de réception, qui donne le moment de la détection.
5. **Positions des camions.** Le topic `fleet/truck/{id}/position` est prévu : la fonction `publish_truck_position` existe et le superviseur est abonné, mais la simulation (`main_cbba.py`) ne publie pas encore les positions. Perspective : appeler cette fonction à chaque déplacement d'un camion.

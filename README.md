# Collecte dynamique des déchets : bacs connectés et camions coopératifs

Sujet n°13 : formation de coalitions et répartition par consensus.

Un système multi-agents (Mesa) gère 20 bacs connectés et 4 camions. Les bacs
publient leur niveau en MQTT. Les camions se répartissent les bacs pleins avec
un consensus distribué (CBBA) : chaque camion a son propre client MQTT et
décide seul, à partir des états reçus des autres camions. La base de
connaissances OWL donne les horaires de collecte et les priorités des bacs.
Le mode expériences compare quatre scénarios du cahier des charges, plus des
tournées fixes, avec la théorie des jeux (Nash, PoA, Shapley).

## 1. Installation

Il faut Python 3.10 ou une version plus récente (testé avec Python 3.13).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` installe : paho-mqtt (≥ 2.0), mesa (≥ 3.0), owlready2,
matplotlib et pytest. Le projet n'utilise pas de raisonneur OWL, donc Java
n'est pas nécessaire.

## 2. Broker MQTT

Par défaut, le programme se connecte au broker public **HiveMQ**
(`broker.hivemq.com`, port 1883). Aucun réglage n'est nécessaire, mais il faut
un accès à Internet.

Pour travailler hors ligne, ou pour éviter les messages d'autres utilisateurs
du broker public, utilisez un broker local :

```bash
# Mosquitto
mosquitto -p 1883
# ou amqtt (en Python) : pip install amqtt, puis
amqtt
```

Ensuite, remplacez la ligne suivante dans `mqtt/mqtt_client.py` :

```python
MQTT_BROKER = "broker.hivemq.com"   # devient "127.0.0.1"
```

Les topics principaux sont les suivants :

| Topic | QoS | Retenu | Rôle |
|---|---|---|---|
| `city/{quartier}/bin/{id}/level` | 0 | non | niveau du bac (mesure fréquente, une perte n'est pas grave) |
| `city/{quartier}/bin/{id}/alert` | 1 | non | alerte de remplissage (≥ 80 %) |
| `fleet/consensus/state/{camion}` | 1 | non | état CBBA d'un camion (bundle, path, gagnants, offres) |
| `fleet/truck/{camion}/route` | 1 | oui | commande de tournée publiée après la convergence |
| `fleet/truck/{camion}/status` | 1 | oui | état réel du camion : parti, bac vidé, retour, vidage, panne |
| `sma/agent/{id}/statut` | 1 | oui | présence `online` / `offline` ; `offline` est le LWT, envoyé par le broker en cas de panne |
| `sma/poubelles/test/Projet13/mesures` | 0 | non | mesures des capteurs Wokwi |

Le programme principal s'abonne aux bacs avec le joker `city/#`
(QoS 1) : un seul abonnement reçoit les topics `level` et `alert` de
tous les quartiers. Tous les messages ont le même en-tête JSON,
défini par la classe `Message` (`mqtt/message.py`) :
`timestamp`, `sender_id`, `value`, `unit`.

## 3. Capteurs Wokwi

Les trois capteurs simulés dans Wokwi (ESP32) envoient leurs mesures sur le
topic `sma/poubelles/test/Projet13/mesures` du broker HiveMQ, sous la forme
d'un message JSON :

```json
{"POU_01": 72.5, "POU_02": 40.0, "POU_03": 91.0}
```

Le programme associe `POU_01` → `B001`, `POU_02` → `B002` et `POU_03` → `B003`
(dans `start_mqtt`, fichier `mqtt/mqtt_client.py`). Chaque niveau doit être
compris entre 0 et 100. Le programme le republie ensuite sur le topic `level`
du bac. Les 17 autres bacs sont des bacs virtuels qui se remplissent dans la
simulation, avec le même modèle que `run_all` : 7,5 %/h multiplié par le
facteur du quartier, du week-end et du jour de marché, avec un bruit
aléatoire (`simulation/bin_simulator.py`). Si un capteur Wokwi n'envoie
rien pendant 30 secondes, son bac est simulé de la même façon ; dès
qu'une mesure arrive, la vraie valeur est reprise.

Pour tester sans Wokwi, publiez le même message à la main, par exemple :

```bash
mosquitto_pub -h broker.hivemq.com -t sma/poubelles/test/Projet13/mesures \
  -m '{"POU_01": 85}'
```

Avec un broker local, le simulateur Wokwi en ligne ne peut pas joindre
`127.0.0.1`. Dans ce cas, utilisez `mosquitto_pub` comme ci-dessus.

## 4. Simulation en temps réel : `main_cbba.py`

```bash
python main_cbba.py                                   # graine 42, samedi
python main_cbba.py --seed 7 --day Monday             # autre graine, autre jour
python main_cbba.py --seed 42 --failure T002:30       # panne de T002 à l'étape 30
```

| Option | Défaut | Rôle |
|---|---|---|
| `--seed` | 42 | graine des niveaux de départ et du remplissage des bacs virtuels |
| `--day` | `Saturday` | jour simulé, en anglais (`Monday` … `Sunday`) ; il change les priorités, par exemple le jour de marché |
| `--failure` | aucune | panne simulée `CAMION:ÉTAPE` : le client MQTT du camion se coupe, le broker envoie le LWT, le dépôt efface la route retenue du camion et les autres camions refont un consensus |
| `--scenario` | `cbba` | règle d'attribution des bacs : `cbba`, `egoiste`, `nash`, `optimum` ou `fixe` (voir 4.1) |

Une étape dure 5 secondes réelles (`SIMULATION_INTERVAL` dans `main_cbba.py`).
Elle correspond à 10 minutes simulées. Arrêtez la simulation avec Ctrl+C.

À chaque étape, le programme fait ceci :

1. les bacs se remplissent et publient leur niveau. Chaque BinAgent met à
   jour sa vitesse de remplissage (moyenne lissée), qui sert à prédire le
   remplissage à l'arrivée du camion dans l'utilité. Le CityAgent applique
   la règle de collecte groupée : les bacs ≥ 60 % d'un quartier où un bac
   est urgent (≥ 80 %) peuvent être vidés en même temps ;
2. les camions échangent leurs états CBBA jusqu'à la convergence ;
3. chaque camion publie sa route confirmée (la commande) ;
4. les camions avancent, puis publient leur état réel ;
5. l'actionneur de chaque camion (`models/actuator.py`) suit la commande :
   actif pendant la tournée, inactif au dépôt. Le superviseur vérifie que
   chaque départ fait partie de la route commandée (ligne
   `Retour actionneur … conforme`).

### 4.1 Montrer chaque scénario en direct (`--scenario`)

On garde la même ville, les mêmes bacs, les mêmes camions et le même MQTT.
Seule la règle qui attribue les bacs change. Elle vient des mêmes classes
`Strategy` que le mode expériences (`experiments/strategies.py`).
L'adaptateur `experiments/live_world.py` leur donne l'état réel des agents.

```bash
python main_cbba.py --scenario cbba      # (3) consensus distribué (par défaut)
python main_cbba.py --scenario egoiste   # (1) chaque camion pour soi, sans coordination
python main_cbba.py --scenario nash      # (2) équilibre de Nash (meilleures réponses), affiche le PoA
python main_cbba.py --scenario optimum   # (4) planificateur central exact (référence)
python main_cbba.py --scenario fixe      # tournées fixes : chaque camion passe dans son quartier
                                         # à l'ouverture de l'horaire, sur tous les bacs
```

Les options `--seed`, `--day` et `--failure` marchent avec tous les scénarios,
par exemple : `python main_cbba.py --scenario nash --failure T002:30`.

À savoir :

- Seul `cbba` négocie entre camions (états CBBA sur `fleet/consensus/state/+`).
  Dans les autres scénarios, un planificateur calcule les tournées. Ensuite,
  chaque camion publie sa route (`fleet/truck/{id}/route`) et son état réel
  (`fleet/truck/{id}/status`) avec sa propre connexion, comme en CBBA.
- Hors CBBA, une tournée part du dépôt et y revient, comme dans le mode
  expériences. Un camion reçoit donc une nouvelle tournée seulement quand il
  est revenu au dépôt et vide.
- En scénario `egoiste`, plusieurs camions peuvent viser le même bac. En
  direct, le bac n'accepte qu'une seule réservation : le second camion
  l'apprend au départ, et il ne fait pas tout le trajet pour rien comme dans
  le mode expériences.
- La simulation en direct sert à **montrer** le fonctionnement (messages MQTT,
  pannes, routes). Pour **comparer** les scénarios avec des chiffres (20
  graines × 7 jours), on utilise `python -m experiments.run_all` (section 5).
- Il n'y a pas de scénario « coalition » à part. Le jeu de coalitions sert à
  partager le gain de la coopération (valeur de Shapley, cœur), et il est
  calculé dans `run_all` (`coalitions.csv`, `fig_shapley.png`). La grande
  coalition fait la même répartition que l'optimum (`--scenario optimum`).

## 5. Expériences et figures : `experiments.run_all`

Ce mode simule rapidement les scénarios, sans MQTT et sans attente réelle :
égoïstes, Nash, CBBA, optimum centralisé, tournées fixes 1, 2 ou 3 fois par jour.

```bash
python -m experiments.run_all            # 20 graines x 7 jours (environ 5 min)
python -m experiments.run_all --quick    # vérification rapide (quelques secondes)
```

| Option | Défaut | Rôle |
|---|---|---|
| `--quick` | non | peu de graines et de jours, pour vérifier que tout marche |
| `--seeds` | 20 | nombre de graines |
| `--days` | 7 | nombre de jours simulés |
| `--out` | `results` | dossier de sortie |
| `--workers` | nombre de cœurs | nombre de processus en parallèle |

Les tableaux sont écrits dans `results/*.csv`, et les figures dans
`results/figures/*.png` (300 dpi). Les mêmes graines donnent toujours les mêmes
chiffres. Pour **reproduire les figures**, il suffit de relancer la commande
sans `--quick`. Les figures sont recréées à la fin, à partir des CSV.

Le détail des scénarios, des choix de modélisation et des fichiers produits
se trouve dans [`experiments/README.md`](experiments/README.md).

## 6. Tests

```bash
python -m pytest
```

Les tests ne demandent pas de broker : la partie MQTT est remplacée par de
faux clients. Les tests principaux sont les suivants :

| Fichier | Ce qui est testé |
|---|---|
| `test_cbba_consensus.py` | consensus distribué, convergence locale, panne et LWT, route retenue effacée par le dépôt |
| `test_truck_constraints.py` | horaires à l'arrivée, urgence à 95 %, T_max, retour au dépôt, ordre de visite par urgence, retour d'état du camion |
| `test_game.py` | utilité, optimum, Nash, Shapley, cœur |
| `test_experiments.py` | simulateur, stratégies et métriques du mode expériences |
| `test_grouped_collection.py` | collecte groupée : seuil 60 %, même quartier qu'un bac urgent, avant / après ; remplissage prédit ; type de déchet et école dans w_b |
| `test_mqtt_message.py` | classe `Message` : en-tête commun, lecture d'un message invalide |
| `test_bin_simulator.py` | remplissage de la démo : quartier, week-end, marché ; bacs Wokwi simulés seulement si le capteur est silencieux |
| `test_live_scenarios.py` | `--scenario` : mêmes tournées qu'en mode expériences, exécution par les vrais camions, tournée fixe |

## 7. Base de connaissances

L'ontologie `knowledge/waste_collection.owl` contient :

- les quartiers et leurs horaires de collecte ;
- les bacs et leurs priorités w_b ;
- les règles de jour de marché, de zone sensible (hôpital, école) et de
  type de déchet (organique) ;
- la dérogation d'urgence à 95 %.

Elle est décrite dans [`knowledge/KNOWLEDGE_BASE.md`](knowledge/KNOWLEDGE_BASE.md).

## 8. Organisation du code

| Dossier | Contenu |
|---|---|
| `agents/` | BinAgent, TruckAgent (CBBA), DepotAgent, CityAgent |
| `models/` | objets du domaine : bac, camion, quartier, ville, dépôt, capteur, actionneur |
| `mqtt/` | client MQTT, classe `Message`, classe `MqttClient` (connexion d'un agent avec LWT) et sa sous-classe `TruckPresence` pour chaque camion |
| `simulation/` | modèle Mesa, observateur passif du consensus, distances et déplacements |
| `knowledge/` | création, remplissage et lecture de l'ontologie OWL |
| `game/` | théorie des jeux : utilité, optimum exact, Nash, PoA, coalitions, Shapley, Jain |
| `experiments/` | mode expériences (patron Strategy) et figures |
| `results/` | résultats CSV et figures de l'article |
## 9.Application visuelle (démonstration)

Tableau de bord qui montre la simulation en direct : carte, camions, bacs, consensus CBBA et pannes. Elle utilise le même simulateur que les expériences, en mémoire, sans broker MQTT.

    python -m app_visuelle

Puis ouvrir http://127.0.0.1:8050 dans le navigateur.
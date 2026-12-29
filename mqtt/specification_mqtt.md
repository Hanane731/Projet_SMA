# Spécification du protocole MQTT

Projet_SMA, sujet 13 (collecte dynamique des déchets). Cette spécification décrit ce que fait **le code actuel** (`mqtt/mqtt_client.py`, `mqtt/client.py`, `mqtt/truck_presence.py`, `mqtt/message.py`, `main_cbba.py`). Deux éléments ne sont pas encore actifs : la publication des positions des camions (fonction prête, mais non appelée par `main_cbba.py`) et la sécurité (section 9), qui est une proposition.

## 1. Clients MQTT

Le système utilise plusieurs connexions au broker, chacune avec son identifiant unique (`Projet13_{agent}_{uuid}`) :

| Client | Code | Rôle |
|---|---|---|
| Capteurs Wokwi (ESP32) | sketch Wokwi | publient les mesures brutes de 3 bacs physiques |
| `python_app` (superviseur) | `start_mqtt()` | passerelle capteurs → format commun, publie niveaux virtuels et alertes des `BinAgent`, observe le consensus (`CBBAConsensus`), relaie le LWT au `DepotAgent` |
| Un `TruckPresence` par camion | `MqttClient` → `TruckPresence` | connexion propre de chaque `TruckAgent` : états CBBA, route, état réel, présence, LWT |

Chaque camion a **sa propre connexion** : c'est indispensable pour que le broker détecte la panne d'un camion précis et publie son testament (LWT).

## 2. Arborescence des topics

```
city/                                   ← données de la ville (bacs)
└── {quartier}/                           ex. D01
    └── bin/
        └── {bac}/                        ex. B004
            ├── level                     niveau de remplissage (%)
            └── alert                     demande de collecte (≥ 80 %)
fleet/                                  ← flotte de camions
├── truck/
│   └── {camion}/                         ex. T002
│       ├── position                      position GPS
│       ├── route                         commande de tournée (actionneur)
│       └── status                        état réel de l'actionneur
└── consensus/
    └── state/
        └── {camion}                      état CBBA du camion
sma/                                    ← supervision du système multi-agent
├── agent/
│   └── {agent}/
│       └── statut                        présence online / offline (LWT)
└── poubelles/test/Projet13/mesures     ← entrée brute Wokwi (hors format commun)
```

Principes de la hiérarchie :

- **du général au particulier** : domaine (`city`, `fleet`, `sma`) → entité → identifiant → grandeur. Un abonnement peut ainsi viser une grandeur pour toutes les entités (`+`) ou tout un sous-arbre (`#`) ;
- **le quartier est dans le topic des bacs** (`city/{quartier}/bin/...`) : un camion ou un tableau de bord peut s'abonner à un seul quartier (`city/D03/#`) sans filtrer dans le code ;
- **l'identifiant de l'émetteur est dans le topic** pour `consensus/state`, `truck/{id}/...` et `agent/{id}/statut` : le récepteur vérifie que `sender_id` du message est égal à ce niveau du topic (`TruckPresence.handle_message`, `on_message` de `start_mqtt`), et une ACL peut limiter chaque camion à ses propres topics (section 9).

## 3. Tableau des topics

| Topic | Émetteur | Abonnés | QoS | Retenu | `value` / `unit` |
|---|---|---|---|---|---|
| `sma/poubelles/test/Projet13/mesures` | Wokwi (ESP32) | `python_app` | 0 | non | brut `{"POU_01": 72.5, ...}` (pas d'en-tête) |
| `city/{q}/bin/{b}/level` | `python_app` (capteur converti ou bac virtuel) | `python_app` via `city/#` | 0 | non | nombre 0–100 / `"%"` |
| `city/{q}/bin/{b}/alert` | `python_app` pour le `BinAgent` (`sender_id = Agent_Bxxx`) | `python_app` via `city/#` → `CityAgent`, `TruckAgent` | 1 | non | `"COLLECTION_REQUIRED"` / `"event"` |
| `fleet/truck/{c}/position` | camion (prévu : `publish_truck_position` existe, mais `main_cbba.py` ne l'appelle pas) | `python_app` | 0 | non | `{latitude, longitude}` / `"degrees"` |
| `fleet/consensus/state/{c}` | `TruckPresence` du camion c | tous les camions + `python_app` (`fleet/consensus/state/+`) | 1 | non | état CBBA / `"cbba_state"` |
| `fleet/truck/{c}/route` | `TruckPresence` du camion c ; `DepotAgent` (route vide) après une panne | `python_app` | 1 | **oui** | liste de bacs / `"bin_ids"` |
| `fleet/truck/{c}/status` | `TruckPresence` du camion c | `python_app` | 1 | **oui** | état de l'actionneur / `"truck_status"` |
| `sma/agent/{a}/statut` | chaque `MqttClient` (online, offline) ; **le broker** (LWT) | tous les camions + `python_app` (`sma/agent/+/statut`) | 1 | **oui** | `"online"` ou `"offline"` / `"status"` |

### Justification du topic de consensus

Le cahier des charges propose `fleet/task/{bac}/bid/{camion}`. Le code utilise à la place **`fleet/consensus/state/{camion}`**, pour trois raisons liées à CBBA :

1. **CBBA échange des états, pas des offres isolées.** À chaque itération, un camion diffuse ses vecteurs complets (`bundle`, `path`, `winners`, `winning_bids`). La règle de fusion compare les gagnants et les offres de *tous* les bacs à la fois ; une offre seule ne suffit pas à résoudre un conflit.
2. **Cohérence atomique.** Un seul message par camion et par itération garantit que le récepteur voit un état cohérent. Avec un topic par bac, une itération serait éclatée en M messages qui peuvent arriver dans le désordre, mélangés avec ceux de l'itération suivante.
3. **Moins de messages.** N camions publient N messages par itération, au lieu de N × M offres (M bacs).

Le schéma proposé reste utilisable pour un protocole Contract Net (un appel d'offres par bac), qui n'est pas implémenté.

## 4. Jokers (wildcards)

| Abonnement | Joker | Qui | Pourquoi |
|---|---|---|---|
| `city/#` | `#` (plusieurs niveaux) | `python_app`, QoS 1 | un seul abonnement reçoit `level` et `alert` de tous les quartiers et de tous les bacs, et tout sous-topic ajouté plus tard sous `city/` |
| `fleet/consensus/state/+` | `+` (un niveau) | chaque camion, `python_app` | états CBBA de tous les camions, sans connaître la liste à l'avance |
| `sma/agent/+/statut` | `+` | chaque camion, `python_app` | présence et LWT de tous les agents |
| `fleet/truck/+/route`, `fleet/truck/+/status` | `+` | `python_app` | commandes et retours d'état de toute la flotte |
| `fleet/truck/+/position` | `+` | `python_app`, QoS 0 | positions de toute la flotte (abonnement actif, topic pas encore publié) |

QoS effectif : le broker livre chaque message avec `min(QoS de publication, QoS d'abonnement)`. L'abonnement `city/#` en QoS 1 ne « monte » donc pas les niveaux : ils restent livrés en QoS 0, et les alertes en QoS 1.

Un camion ne s'abonne pas à `city/#` : il reçoit les demandes de collecte par le superviseur, et n'a pas besoin du flux de mesures (QoS 0, fréquent).

## 5. Niveaux de QoS

| QoS | Topics | Justification |
|---|---|---|
| **0** (au plus une fois) | `level`, `position`, mesures Wokwi | mesures périodiques : la valeur suivante remplace la précédente quelques secondes plus tard. Une perte n'a pas d'effet durable, et le coût réseau reste minimal pour des capteurs nombreux |
| **1** (au moins une fois) | `alert`, `consensus/state`, `route`, `status`, `statut` | une perte serait grave : alerte de débordement manquée, itération de consensus bloquée jusqu'au délai, commande ou panne non vue. Les doublons possibles du QoS 1 sont sans danger (voir ci-dessous) |
| **2** (exactement une fois) | aucun | inutile ici, car tous les messages QoS 1 sont **idempotents** |

Pourquoi QoS 1 suffit partout (pas de QoS 2) :

- `consensus/state` : chaque message est un **état complet** ; le recevoir deux fois ne change rien à la fusion. Le superviseur élimine en plus les doublons par la clé `(camion, timestamp)` ;
- `alert` : les doublons sont filtrés par la clé `(bac, timestamp, sender_id, value)` (`CityAgent.receive_alert`, `start_mqtt`) ;
- `route`, `status`, `statut` : un doublon réécrit la même valeur (dernier état connu).

QoS 2 coûterait une poignée de main en 4 paquets (PUBLISH, PUBREC, PUBREL, PUBCOMP) par message et une latence plus forte pendant les itérations du consensus, sans gain.

## 6. Messages retenus (retained)

| Topic | Retenu | Raison |
|---|---|---|
| `fleet/truck/{c}/route` | oui | **dernière commande** de l'actionneur. Un abonné qui arrive plus tard (tableau de bord, camion qui redémarre) reçoit tout de suite la tournée en cours |
| `fleet/truck/{c}/status` | oui | **dernier état réel connu** de l'actionneur (parti, bac vidé, retour, vidage, panne) |
| `sma/agent/{a}/statut` | oui | **présence** : un nouvel abonné sait tout de suite quels agents sont en ligne |
| `level`, `position` | non | une ancienne mesure retenue serait prise pour une mesure actuelle |
| `alert` | non | c'est un événement, pas un état |
| `consensus/state` | non | un ancien état retenu serait réutilisé au début d'une nouvelle simulation (commentaire de `publish_cbba_state`) |

Nettoyage d'un message retenu : après la panne d'un camion, le `DepotAgent` publie une **route vide** `[]` (QoS 1, retenue) sur `fleet/truck/{c}/route` (`DepotAgent.handle_truck_offline`). Sans cela, l'ancienne route resterait sur le broker et serait donnée à tout nouvel abonné comme si elle était valable. Le code publie une liste vide au format commun plutôt qu'un message vide (la méthode MQTT standard pour supprimer un message retenu) : les abonnés voient ainsi une commande explicite « aucune tournée ».

Les statuts retenus d'une exécution précédente sont ignorés pour la détection des pannes : seul un `offline` reçu **sans** le drapeau `retain` compte comme une nouvelle panne (`deliver_truck_messages`, `check_truck_failures`). En effet, le broker livre un message aux abonnés déjà présents sans ce drapeau, et ne le met qu'aux copies envoyées aux nouveaux abonnés.

## 7. Last Will and Testament (LWT)

Configuration (`mqtt/client.py`, `MqttClient.__init__` et `connect`) :

| Paramètre | Valeur |
|---|---|
| Topic du testament | `sma/agent/{id}/statut` |
| Contenu | `Message(sender_id=id, value="offline", unit="status")` |
| QoS / retenu | 1 / oui |
| Keepalive | 10 s (`KEEPALIVE_S`) |
| Déclaration | `will_set()` **avant** `connect()` (obligatoire en MQTT) |
| Après connexion | publication de `online` (QoS 1, retenu) sur le même topic |

Déroulement :

1. **Arrêt normal** (`disconnect()`) : l'agent publie lui-même `offline`, puis envoie DISCONNECT. Le broker supprime le testament et ne le publie pas.
2. **Panne** (`simulate_crash()` ferme la socket sans DISCONNECT, ou perte réseau) : le broker ne reçoit plus de paquet pendant 1,5 × keepalive, soit environ 15 s. Il publie alors le testament `offline` à la place du camion.
3. **Détection par les autres agents** : chaque camion, abonné à `sma/agent/+/statut`, appelle `remove_peer()` : il oublie les offres du camion en panne, libère ses bacs et ouvre un nouvel épisode CBBA. Le superviseur appelle `CBBAConsensus.record_failure()` et `DepotAgent.handle_truck_offline()`, qui efface la route retenue.
4. **Résultat mesuré** (exécution du 13/12, `--failure T002:20`) : le LWT est reçu par les 3 autres camions, et le bac B010 est réattribué à T004 en 1 itération.

Le superviseur `python_app` a aussi un testament sur `sma/agent/python_app/statut`.

Limite : l'horodatage du message LWT est celui de la **connexion** (le message est construit au moment de `will_set`), pas celui de la panne. L'heure réelle de détection est l'heure de réception.

## 8. Format des messages (schéma JSON commun)

Tous les messages, sauf l'entrée brute Wokwi, ont le même en-tête, défini par la classe `Message` (`mqtt/message.py`). Le schéma JSON complet, avec la forme de `value` pour chaque `unit`, est dans [`message.schema.json`](message.schema.json) (JSON Schema 2020-12, vérifié sur des messages valides et invalides).

| Champ demandé (cahier des charges) | Champ JSON | Type |
|---|---|---|
| horodatage | `timestamp` | chaîne ISO 8601, UTC |
| identifiant de l'émetteur | `sender_id` | chaîne non vide |
| valeur | `value` | nombre, chaîne, liste ou objet selon `unit` |
| unité | `unit` | `%`, `event`, `degrees`, `cbba_state`, `bin_ids`, `truck_status`, `status` |

Exemples (format réel du code, valeurs d'illustration) :

```json
{"timestamp": "2026-10-09T05:00:00+00:00", "sender_id": "sensor-POU_01", "value": 87.0, "unit": "%"}
{"timestamp": "...", "sender_id": "Agent_B004", "value": "COLLECTION_REQUIRED", "unit": "event"}
{"timestamp": "...", "sender_id": "T001", "unit": "cbba_state",
 "value": {"iteration": 3, "bundle": ["B004", "B007"], "path": ["B004", "B007"],
           "winners": {"B004": "T001", "B007": "T001", "B010": "T002"},
           "winning_bids": {"B004": 1.42, "B007": 0.88, "B010": 1.10},
           "converged": true, "episode_iterations": 3, "max_iterations_reached": false,
           "confirmed": ["B004", "B007"]}}
{"timestamp": "...", "sender_id": "T001", "value": ["B004", "B007"], "unit": "bin_ids"}
{"timestamp": "...", "sender_id": "T001", "unit": "truck_status",
 "value": {"events": ["departed"], "mission_status": "moving", "target": "B004",
           "departed_to": ["B004"], "actuator_active": true, "bin_id": null,
           "load_l": 0.0, "route": ["B004", "B007"]}}
{"timestamp": "...", "sender_id": "T002", "value": "offline", "unit": "status"}
```

Validation à la réception : `Message.from_json()` rejette un en-tête incomplet ; chaque topic vérifie ensuite sa valeur (`validate_cbba_state`, `validate_truck_status`, niveau entre 0 et 100, `sender_id` égal à l'identifiant du topic). Un message invalide est ignoré et signalé dans la console.

Exception Wokwi : l'ESP32 envoie `{"POU_01": 72.5, "POU_02": 40.0, "POU_03": 91.0}` sur `sma/poubelles/test/Projet13/mesures`, sans en-tête (format compact pour le microcontrôleur). Le superviseur associe `POU_01 → B001`, `POU_02 → B002`, `POU_03 → B003`, vérifie chaque valeur et la republie au format commun sur `city/{q}/bin/{b}/level` avec `sender_id = "sensor-POU_0x"`. Tous les agents ne voient donc que le format commun.

## 9. Sécurité (bonus) — proposition, non codée

**État actuel** : broker public `broker.hivemq.com:1883`, sans authentification, sans TLS ni ACL (adresse écrite en dur dans `MQTT_BROKER`). N'importe quel client peut lire les topics ou publier un faux état CBBA, une fausse route ou un faux `offline`. La seule protection actuelle est applicative : validation du schéma et contrôle `sender_id` = identifiant du topic, ce qui ne protège pas contre une usurpation volontaire.

**Proposition** (fichiers dans [`securite/`](securite/)) pour un broker Mosquitto local :

1. **Authentification** : `allow_anonymous false` et `password_file` ; un compte par rôle (`python_app`, `wokwi`) et un compte par camion, dont le nom d'utilisateur est l'identifiant (`T001`…). Script `creer_comptes.sh`.
2. **Chiffrement TLS** : écoute sur le port 8883 avec certificat serveur (`cafile`, `certfile`, `keyfile`, TLS 1.2 minimum) ; port 1883 limité à `127.0.0.1` pour les tests.
3. **ACL par topic** (`acl`) avec le motif `%u` (nom d'utilisateur) :
   - un camion ne peut **écrire** que `fleet/consensus/state/{lui}`, `fleet/truck/{lui}/#` et `sma/agent/{lui}/statut` ; il **lit** `fleet/consensus/state/+` et `sma/agent/+/statut` ;
   - `wokwi` ne peut qu'écrire sur le topic des mesures ;
   - `python_app` lit et écrit `city/#`, lit la flotte, et peut écrire `fleet/truck/+/route` (effacement de route par le `DepotAgent`).

   Le testament est aussi contrôlé : le broker ne publie un LWT que si le client a le droit d'écrire sur son topic, ce qui est le cas avec `pattern write sma/agent/%u/statut`.
4. **Côté code** (à ajouter dans `MqttClient` et `start_mqtt`) : `client.username_pw_set(user, password)` et `client.tls_set(ca_certs="ca.crt")` avant `connect()`, avec le port 8883, et un broker lu dans une variable d'environnement (`MQTT_BROKER`) au lieu d'une constante.

**Test effectué** (Mosquitto 2.0.18, sans TLS, avec ces `acl` et un fichier de mots de passe) : un client anonyme est refusé (*not authorised*) ; T002 publie son propre état, mais sa publication sur `fleet/consensus/state/T001` et sur `fleet/truck/T001/route` est refusée (*Denied PUBLISH*) ; T001 ne reçoit rien sur `city/#` (pas de droit de lecture). Pour le testament : quand T001 et T002 tombent en panne (keepalive dépassé), le LWT de T001 sur `sma/agent/T001/statut` est bien publié, alors qu'un faux testament déclaré par T002 sur ce même topic est supprimé par le broker.

Le passage au broker public HiveMQ reste possible pour la démonstration Wokwi, car le simulateur en ligne ne peut pas joindre un broker local. Dans ce cas, le préfixe `sma/poubelles/test/Projet13` sert seulement à éviter les collisions, pas à protéger.

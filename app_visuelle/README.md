# Application visuelle de la simulation

Une page web locale qui montre la simulation en direct : la ville, les 4 quartiers,
le dépôt, les 20 bacs (couleur selon le remplissage) et les 4 camions qui roulent
sur leurs tournées. Elle utilise **le vrai simulateur des expériences**
(`experiments/simulator.py`) et les **vraies stratégies** (`experiments/strategies.py`,
dont les `TruckAgent` réels pour CBBA). Ce n'est pas une animation inventée :
avec la même graine, les chiffres affichés sont exactement ceux de
`python -m experiments.run_all` (c'est vérifié par `test_app_visuelle.py`).

![Simulation](capture_simulation.png)

## Lancer (une commande)

Depuis le dossier `Projet_SMA` (celui qui contient `experiments/`) :

```bash
python -m app_visuelle
```

Le navigateur s'ouvre sur <http://127.0.0.1:8050/>. Pour arrêter : `Ctrl+C` dans le terminal.

- Aucune bibliothèque en plus : la page n'utilise que la bibliothèque standard de Python, et
  le projet a déjà `owlready2` (ontologie) et `mesa` (agents) dans `requirements.txt`.
- Si le port 8050 est pris : `python -m app_visuelle --port 8060`.
- Sans ouvrir le navigateur : `python -m app_visuelle --no-browser`.
- Aucun broker MQTT n'est nécessaire (les échanges CBBA se font en mémoire, comme dans
  `experiments/`).

## Ce que l'on voit

**Onglet Simulation**

| Élément | Signification |
|---|---|
| Bacs (camemberts) | vert < 60 %, jaune 60–80 % (collecte groupée), orange ≥ 80 % (demande de collecte), rouge = débordement (halo qui clignote) |
| Contour coloré d'un bac | bac réservé par le camion de cette couleur |
| Quartier vert | quartier ouvert à la collecte (horaire lu dans l'ontologie OWL) |
| Camions | position minute par minute ; jauge blanche = chargement ; pointillés = reste de la tournée |
| Indicateurs | débordements, km, collectes, trajets inutiles, itérations CBBA, PoA, indice de Jain, utilité totale |
| Journal des agents | décisions (avec le nombre d'itérations CBBA), collectes, débordements, panne, réparation |
| Graphiques | km cumulés et débordements cumulés sur la semaine |

Commandes : choix du scénario, graine, rythme de remplissage, collecte groupée,
**Lecture / Pause** (ou barre espace), **+10 min**, vitesse (de 2 min à 10 h de simulation par seconde),
et un bouton **Panne** / **Réparer** par camion.

**Onglet Comparer les scénarios** : les 7 scénarios sur la même ville (même graine),
sur 1 ou 7 jours, avec ou sans la panne de T003 du mardi 18h10 (celle de l'article).
On obtient un tableau (meilleure valeur en vert, pire en rouge) et deux graphiques en barres.

![Comparaison](capture_comparaison.png)

## Scénarios

| Choix dans la liste | Classe | Scénario du cahier des charges |
|---|---|---|
| (1) Agents égoïstes | `SelfishStrategy` | sans coordination |
| (2) Équilibre de Nash | `NashStrategy` | meilleure réponse |
| (3) Consensus CBBA | `CBBAStrategy` | consensus distribué (vrais `TruckAgent`) |
| (4) Optimum centralisé | `OptimumStrategy` | référence exacte |
| Tournées fixes 1×, 2×, 3×/jour | `FixedRoutesStrategy` | pratique actuelle (question 3) |

## Démo conseillée pour la soutenance (2–3 minutes)

1. Scénario **(3) Consensus CBBA**, vitesse « ×6 (1 h/s) ». Lancer : les bacs se remplissent,
   les quartiers D01/D02 s'ouvrent à 03:30, les camions partent.
2. Vers 17:00, passer en vitesse « lente (5 min/s) » : D03/D04 s'ouvrent.
   Quand un camion est en tournée, cliquer **Panne** : ses bacs sont libérés
   (journal en rouge) et un autre camion les reprend à l'époque suivante (10 min plus tard).
3. **Recommencer** avec **(1) Agents égoïstes** : plusieurs camions vont au même bac,
   le compteur « trajets inutiles » monte et le PoA devient très grand.
4. **Tournées fixes 1×/jour** : peu de km, mais les bacs débordent (halos rouges).
5. Onglet **Comparer les scénarios**, 7 jours, avec la panne : le tableau résume tout.

## Précisions sur les indicateurs

- **PoA = U_opt / U_plan** : à chaque époque de décision, on calcule aussi l'optimum
  (`optimal_allocation_dp`) sur la même instance, puis on fait le rapport des sommes depuis le début.
  1 = optimal. Pour les égoïstes, l'utilité est celle réellement obtenue
  (un bac ne rapporte qu'au premier camion arrivé ; tous paient leurs km). Si elle est ≤ 0, on affiche ∞.
  Ce calcul ne change pas la décision (il ne tire aucun nombre au hasard).
- **Itérations** : nombre d'itérations CBBA vu par l'observateur `CBBAConsensus`
  (ou tours de meilleure réponse pour Nash), à la dernière époque, en moyenne et au maximum.
- **Jain** : sur les camions en service (km et volume collecté).
- **Panne** : comme dans `experiments/simulator.py`, elle s'applique au prochain pas de 10 min.
  Le camion s'arrête où il est ; ses bacs non visités redeviennent libres. **Réparer** le renvoie au dépôt.
- La carte agrandit les quartiers ×3 (les bacs sont à 400 m du centre, les quartiers à 3–8 km du dépôt).

## Fichiers

```
app_visuelle/
  __main__.py      python -m app_visuelle
  server.py        petit serveur HTTP + API JSON (bibliothèque standard)
  engine.py        LiveSimulation : le Simulator des expériences, pas à pas
  static/index.html  la page (canvas, sans dépendance externe, fonctionne hors ligne)
test_app_visuelle.py  12 tests (dont : mêmes chiffres que Simulator.run pour les 7 scénarios)
```

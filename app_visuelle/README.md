# Application visuelle de la simulation

Un tableau de bord web local qui montre la simulation en direct : la carte de la ville
(4 quartiers, dépôt, 20 bacs colorés selon leur remplissage, 4 camions qui roulent sur
leurs tournées), l'état du consensus CBBA, les indicateurs et les résultats.
Elle utilise **le vrai simulateur des expériences** (`experiments/simulator.py`) et les
**vraies stratégies** (`experiments/strategies.py`, dont les `TruckAgent` réels pour CBBA).
Avec la même graine, les chiffres affichés sont exactement ceux de
`python -m experiments.run_all` (vérifié par `test_app_visuelle.py`).

![Tableau de bord](capture_tableau_de_bord.png)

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

En haut de chaque page, la **barre des scénarios** : (1) Égoïstes, (2) Nash, (3) CBBA, (4) Optimum centralisé,
Fixes 1×, 2×, 3×/jour. Un clic relance la simulation avec ce scénario (même graine). Le scénario actif est en bleu.

Le menu de gauche donne 7 pages :

| Page | Contenu |
|---|---|
| Tableau de bord | 4 indicateurs (poubelles, collectes, débordements, camions actifs), carte, état du consensus CBBA (convergé ou non, itérations sur 20, allocation actuelle), métriques de performance de la semaine (débordements, km, équité de Jain, chacun avec sa propre échelle), poubelles les plus pleines, activité récente, informations système |
| Carte de la ville | la carte en grand, avec zoom (molette, + / −) et déplacement (glisser) |
| Camions | une fiche par camion avec les boutons **Panne** et **Réparer**, km et volume par camion, indice de Jain |
| Poubelles | les 20 bacs (type, niveau, statut, priorité w_b, école, marché, prochaine action), tri par colonne |
| Résultats | km et débordements cumulés de la simulation en cours, comparaison des 7 scénarios |
| Journal | tous les événements des agents, avec filtres |
| Paramètres | scénario, graine, rythme de remplissage, collecte groupée, constantes du modèle |

En haut : état (en cours / en pause / terminée), heure simulée, **Lecture / Pause** (ou barre espace),
**+10 min** et la vitesse.

« Informations système » affiche ce qui est vrai : les agents échangent **en mémoire, sans broker
MQTT** (nombre réel de messages CBBA, temps réel de calcul d'une décision). La démo avec le broker
reste `python main_cbba.py`.

Couleurs des bacs : vert < 60 %, jaune 60–80 % (collecte groupée), orange ≥ 80 % (demande de collecte),
rouge ≥ 95 % (urgence) ou débordement (halo qui clignote). Contour coloré = bac réservé par ce camion.

L'ancienne interface est toujours là : <http://127.0.0.1:8050/classique>.

![Ancienne interface](capture_simulation.png)

**Page Résultats** : les 7 scénarios sur la même ville (même graine),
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

1. Tableau de bord, scénario **(3) Consensus CBBA** (par défaut), vitesse « 1 h/s », **Lecture** :
   les bacs se remplissent, D01/D02 s'ouvrent à 03:30, les camions partent, la carte CBBA affiche
   « Convergé » et l'allocation de chaque camion.
2. Vers 17:00, vitesse « 5 min/s » : D03/D04 s'ouvrent. Page **Camions**, cliquer **Panne** sur un camion
   en tournée, puis revenir au tableau de bord : ses bacs sont libérés (activité récente en rouge)
   et un autre camion les reprend à la décision suivante (10 min plus tard).
3. Dans la barre des scénarios, cliquer **(1) Égoïstes** : plusieurs camions
   vont au même bac (« trajets inutiles » dans la page Camions) et le PoA devient très grand
   (Informations système).
4. Même chose avec **Tournées fixes 1×/jour** : peu de km, mais les bacs débordent (halos rouges).
5. Page **Résultats**, 7 jours, avec la panne : le tableau résume tout.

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
  static/index.html      le tableau de bord (sans dépendance externe, fonctionne hors ligne)
  static/classique.html  la première interface (/classique)
test_app_visuelle.py  14 tests (dont : mêmes chiffres que Simulator.run pour les 7 scénarios)
```

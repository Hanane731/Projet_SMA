# Mode expériences (étapes 4 et 5)

Simulation rapide des quatre scénarios du cahier des charges (section 5.c)
et des tournées fixes (question 3), sans MQTT et sans attente réelle.
Le code réutilise `game/` (utilité, faisabilité, optimum, Nash, Shapley,
PoA, Jain) et la base de connaissances OWL (priorités w_b, horaires).

## Reproduire toutes les figures et tous les tableaux

```bash
pip install -r requirements.txt
python -m experiments.run_all            # 20 graines x 7 jours, environ 5 min
python -m experiments.run_all --quick    # vérification rapide (quelques secondes)
python -m pytest test_experiments.py     # tests du mode expériences
```

Les résultats sont écrits dans `results/` (CSV) et `results/figures/` (PNG, 300 dpi).
Les mêmes graines donnent toujours les mêmes chiffres.

## Patron Strategy (section 6.1)

`experiments/strategies.py` : chaque scénario est une `Strategy` interchangeable
(`plan(world, minute, bacs, camions) -> Plan`).

| Strategy | Scénario |
|---|---|
| `SelfishStrategy` | (1) égoïstes sans coordination : chaque camion prend sa meilleure tournée sur tous les bacs |
| `NashStrategy` | (2) équilibre de Nash par dynamique de meilleure réponse (jeu de potentiel exact) |
| `CBBAStrategy` | (3) consensus distribué : les vrais `TruckAgent` et l'observateur `CBBAConsensus` |
| `OptimumStrategy` | (4) optimum centralisé exact (programmation dynamique, `game/subsets.py`) |
| `FixedRoutesStrategy` | tournées fixes : 1, 2 ou 3 passages par jour, par quartier |

## Choix de modélisation

- Ville identique à `main_cbba.py` : 4 quartiers à 3 ; 4,5 ; 6 et 8 km du dépôt,
  20 bacs de 1000 L, 4 camions (3000, 4000, 5000 et 3500 L), c = 0,04 par km,
  30 km/h, 3 min par bac, T_max = 240 min, urgence à 95 %, demande à 80 %.
- Remplissage selon le quartier et le jour : 7,5 %/h en moyenne, comme le
  simulateur MQTT. Le centre (D01) se remplit plus vite (×1,2) et la périphérie
  (D04) moins vite (×0,8). Le week-end compte ×1,2, et un bac de marché le jour du
  marché ×1,5 (lu dans l'ontologie). Le rythme lent (3,5 %/h) sert d'analyse de sensibilité.
- Époque de décision : toutes les 10 minutes, les camions libres au dépôt et les
  bacs ≥ 80 % non réservés sont répartis par la Strategy. Une tournée part du
  dépôt et y revient pour vider le camion.
- Ordre de visite (étape 5) : quand deux ordres de la même tournée ont
  exactement la même distance, le camion visite d'abord le bac le plus plein
  (`TruckAgent._order_path_by_urgency`). La même règle (`game.utility.urgency_order`)
  est appliquée à toutes les stratégies, pour que la comparaison reste juste.
  Ce choix ne change ni les bacs choisis ni les km. Il réduit seulement les débordements.
- Coût par km c (étape 5) : `run_all` fait aussi un balayage
  c ∈ {0,04 ; 0,05 ; 0,06 ; 0,08 ; 0,10 ; 0,15 ; 0,20} pour CBBA et l'optimum.
  On garde c = 0,04 : c'est la plus grande valeur pour laquelle un bac seul
  à 80 % dans le quartier le plus loin (8 km, aller-retour 16 km) reste
  rentable (0,8 − 16c > 0, avec une marge de 20 %). Dès c = 0,05, ce bac
  n'est plus rentable, et à partir de c = 0,06 les débordements augmentent fortement
  (voir `fig_c_tradeoff.png`).
- Collecte groupée : à chaque époque, les bacs ≥ 60 % d'un quartier où un
  bac est urgent (≥ 80 %) sont proposés en plus aux stratégies. Un camion
  qui va dans ce quartier peut les vider en passant, si son utilité le
  justifie, au lieu de revenir quelques heures plus tard. La même liste est
  donnée à toutes les stratégies. Dans la démo en direct, c'est la règle de
  `CityAgent.apply_grouped_collection`. Sur la semaine (rythme MQTT), CBBA
  passe de 2687 à 2141 km (−20 %), avec 1,4 ± 1,0 puis 2,7 ± 1,3
  débordements : un peu plus, mais l'écart reste proche du bruit entre
  graines. Au rythme lent, on passe de 1268 à 852 km (−33 %), proche des
  tournées fixes 1x/jour (812 km), mais avec 0 débordement au lieu de 17,5.
  `run_all` refait aussi les mêmes semaines sans la règle
  (`grouping.csv`, `fig_grouping.png`). La valeur `None` dans
  `config.GROUPED_THRESHOLD` désactive la règle.
- Remplissage prédit : l'utilité d'un bac utilise le remplissage prévu à
  l'arrivée du camion, f_b + vitesse × temps de trajet (depuis le dépôt).
  Dans la démo en direct, la vitesse est apprise par le BinAgent (moyenne
  lissée, α = 0,3) ; ici elle vient du modèle de remplissage du jour. Avec
  cette prédiction et le nouveau w_b (type de déchet, école), au
  rythme MQTT CBBA passe de 6,15 à 2,7 débordements par semaine pour
  presque les mêmes km (2134 → 2141). Au rythme lent : 0,05 → 0
  débordement, 828 → 852 km.
- Type de déchet : w_b ajoute +0,3 pour les déchets organiques (règle de
  l'ontologie) ; une école dans D03 rend B012 prioritaire (zone sensible).
- Tournées fixes 1x, 2x et 3x par jour : le 1er passage part à l'ouverture
  de l'horaire du quartier. Les suivants sont espacés de 3 h au plus, et
  assez peu pour partir tous dans l'horaire (D01/D02 03:30–09:00 : 2x à
  03:30 et 06:10, 3x à 03:30, 05:20 et 07:10 ; D03/D04 : toutes les 3 h
  depuis 17:00). `fig_front.png` place chaque scénario selon ses km et ses
  débordements, et relie les tournées fixes 1x, 2x et 3x.
- PoA = optimum / **pire** équilibre trouvé (8 relances de la dynamique de
  meilleure réponse, avec des ordres et des départs aléatoires).
- Coalitions (coopération horizontale) : chaque camion a son quartier, et une
  coalition S met en commun les demandes de ses quartiers. v(S) = meilleure
  utilité des camions de S sur ces bacs. La valeur de Shapley partage le gain,
  et on vérifie aussi le cœur.

## Fichiers produits

| Fichier | Contenu |
|---|---|
| `runs.csv` / `summary.csv` | une ligne par simulation, puis moyenne ± écart-type par scénario |
| `poa_epochs.csv` | optimum, Nash joué et pire Nash à chaque époque (scénario 2) |
| `cbba_epochs.csv` | itérations, tours et messages de CBBA à chaque époque |
| `convergence_failure.csv` | question 2 : itérations avant et après la panne d'un camion |
| `poa_snapshots.csv` | question 1 sur des instances figées (4 à 20 bacs) |
| `coalitions.csv` | v(S), Shapley, cœur, gain de coopération, transferts |
| `grouping_runs.csv` / `grouping.csv` | mêmes semaines avec et sans collecte groupée (avant / après) |
| `c_sweep_runs.csv` / `c_sweep.csv` | balayage du coût c : une ligne par simulation, puis moyenne ± écart-type |
| `figures/*.png` | débordements, km, remplissage, Jain, convergence, PoA, Shapley, panne, compromis selon c (`fig_c_tradeoff.png`), collecte groupée (`fig_grouping.png`), front km / débordements (`fig_front.png`) |

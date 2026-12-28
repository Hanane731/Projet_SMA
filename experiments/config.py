"""
Parametres des experiences.

La ville est la meme que celle de main_cbba.py (points H et I) :
4 quartiers de 5 bacs, centres a 3 ; 4,5 ; 6 et 8 km du depot,
4 camions de 3000, 4000, 5000 et 3500 L, c = 0,04 par km.
"""

BASE_LATITUDE = 33.5731
BASE_LONGITUDE = -7.5898

DISTRICT_LAYOUT = {
    "D01": (3.0, 0),
    "D02": (4.5, 90),
    "D03": (6.0, 180),
    "D04": (8.0, 270),
}
DISTRICT_RADIUS_KM = 0.4
BINS_PER_DISTRICT = 5
BIN_CAPACITY_L = 1000

TRUCKS = [("T001", 3000), ("T002", 4000), ("T003", 5000), ("T004", 3500)]

DISTANCE_COST = 0.04          # c (voir main_cbba.py)
SPEED_KMH = 30.0              # TruckAgent.SPEED_KMH
SERVICE_MIN = 3.0             # TruckAgent.DEFAULT_SERVICE_MIN
TMAX_MIN = 240.0              # TruckAgent.DEFAULT_TMAX_MIN
EMERGENCY_FILL = 0.95         # TruckAgent.EMERGENCY_FILL
REQUEST_THRESHOLD = 80.0      # BinAgent.COLLECTION_THRESHOLD (%)
# Collecte groupee : un bac >= 60 % est propose avec un bac urgent
# (>= 80 %) du meme quartier. None = desactivee.
GROUPED_THRESHOLD = 60.0      # BinAgent.GROUPED_THRESHOLD (%)
OVERFLOW_LEVEL = 100.0        # BinAgent.OVERFLOW_LEVEL (%)

STEP_MIN = 10                 # pas de temps (comme main_cbba.py)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday",
        "Friday", "Saturday", "Sunday"]

# ---------------- Modele de remplissage (section 5.a) --------------
# Vitesse moyenne (en % par heure) d'un bac ordinaire. Le rythme
# "mqtt" reprend le simulateur MQTT (0,5 a 2 % par pas de 10 min,
# soit 7,5 %/h en moyenne). Le rythme "lent" donne environ une
# collecte par bac et par jour (analyse de sensibilite).
FILL_RATES = {"mqtt": 7.5, "lent": 3.5}
DEFAULT_FILL_RATE = "mqtt"

# Facteurs simples par quartier, par jour et pour le marche :
# - D01 est le centre (plus de passage), D04 la peripherie ;
# - le week-end produit plus de dechets ;
# - un bac de marche se remplit plus vite le jour du marche
#   (information lue dans l'ontologie : is_market_active).
DISTRICT_FACTOR = {"D01": 1.2, "D02": 1.0, "D03": 0.9, "D04": 0.8}
WEEKEND_FACTOR = 1.2
MARKET_FACTOR = 1.5
# Bruit multiplicatif uniforme par pas (moyenne 1), comme le
# simulateur MQTT (0,5 a 2,0 autour de 1,25).
NOISE_RANGE = (0.4, 1.6)
INITIAL_FILL_RANGE = (10.0, 70.0)

# ---------------- Tournees fixes (question 3) ----------------------
# Chaque camion a son quartier et passe a heure fixe, a l'ouverture
# de l'horaire du quartier, sur tous ses bacs, pleins ou non.
FIXED_ASSIGNMENT = {"T001": "D01", "T002": "D02",
                    "T003": "D03", "T004": "D04"}
# Decalage (minutes) du second passage pour la variante 2 fois/jour.
FIXED_SECOND_PASS_OFFSET = 180

# ---------------- Campagne -----------------------------------------
DEFAULT_SEEDS = list(range(1, 21))
DEFAULT_N_DAYS = 7
NASH_RESTARTS = 8
CBBA_MAX_ITERATIONS = 20

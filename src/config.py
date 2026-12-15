import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARGUS_PATH = ROOT / "config" / "argus_occasion.json"
SEEN_PATH = ROOT / "data" / "vinted_seen.json"

VINTED_BASE = os.getenv("VINTED_BASE", "https://www.vinted.fr").rstrip("/")
WEBHOOK_MAIN = os.getenv("DISCORD_WEBHOOK_VINTED", "").strip()
WEBHOOK_LOGS = os.getenv("DISCORD_WEBHOOK_LOGS_VINTED", "").strip()
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"  # 1 = affiche en console, n'envoie rien
DEBUG_SAMPLE = os.getenv("DEBUG_SAMPLE", "0") == "1"  # envoie 1 annonce brute dans le salon de logs

# Seuils de rentabilité
MIN_DISCOUNT = float(os.getenv("MIN_DISCOUNT_PCT", "18")) / 100
MIN_SAVING_EUR = float(os.getenv("MIN_SAVING_EUR", "5"))
# Taux de change si Vinted renvoie des prix hors EUR (0 = non défini -> annonce ignorée)
FX_TO_EUR = {
    "USD": float(os.getenv("USD_TO_EUR", "0") or 0),
    "GBP": float(os.getenv("GBP_TO_EUR", "0") or 0),
}
SUSPECT_DISCOUNT = 0.65          # au-delà : annonce marquée ⚠️ à vérifier
SORT_BY = os.getenv("SORT_BY", "eur")  # "eur" ou "pct"

# Coûts acheteur Vinted (estimations)
SHIPPING_ESTIMATE = float(os.getenv("SHIPPING_ESTIMATE_EUR", "3.50"))
BUYER_FEE_FIXED = 0.70
BUYER_FEE_PCT = 0.05

# Vinted : 6 = Neuf avec étiquette, 1 = Neuf sans étiquette, 2 = Très bon état, 3 = Bon état
STATUS_IDS = [6, 1, 2, 3]
PER_PAGE = 96
PAUSE_RANGE = (2.5, 6.0)
MAX_CONSECUTIVE_BLOCKS = 6
MAX_DETAIL_FETCH = 25
SEEN_TTL_DAYS = 90
EMBED_CHUNK = 3800

# Mode proxy français gratuit (USE_PROXY=1 pour l'activer)
USE_PROXY = os.getenv("USE_PROXY", "0") == "1"
PROXY_BATCH = int(os.getenv("PROXY_BATCH", "12"))               # proxys testés en parallèle
PROXY_TIMEOUT = float(os.getenv("PROXY_TIMEOUT", "8"))          # secondes par requête de test
PROXY_BATCH_TIMEOUT = float(os.getenv("PROXY_BATCH_TIMEOUT", "25"))
MAX_PROXY_TESTS = int(os.getenv("MAX_PROXY_TESTS", "40"))       # total de proxys testés par exécution
PROXY_TIME_BUDGET = float(os.getenv("PROXY_TIME_BUDGET", "240"))  # secondes max de recherche de proxys

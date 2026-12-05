import re
import unicodedata


def normalize(text: str) -> str:
    """Minuscules, sans accents, ponctuation -> espaces, lettres/chiffres séparés."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[-_/|•·()\[\]{}:;!?\"'’`*]", " ", t)
    t = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# Mots-clés négatifs (appliqués sur du texte normalisé : sans accents)
NEGATIVE_RX = re.compile("|".join([
    r"\bboite vide\b", r"\bboite seule\b", r"\bemballage (seul|vide)\b", r"\bcarton seul\b",
    r"\bjuste (la |le )?(boite|carton|emballage)\b",
    r"\bhs\b", r"\bpour pieces?\b", r"\ben panne\b",
    r"\bne (demarre|marche|fonctionne) (pas|plus)\b",
    r"\bartefacts?\b", r"\bnon teste[es]?\b", r"\bpas teste[es]?\b",
    r"\bcasse[es]?\b", r"\bdefectueu(x|se)s?\b",
]))

# PC complets / portables (bruit)
SYSTEM_RX = re.compile(
    r"\b(pc (gamer|gaming|fixe|portable|complet|bureau)|ordinateur|laptop|macbook|imac|"
    r"tour (gamer|complete|pc)|unite centrale|setup complet|config(uration)? (complete|gamer))\b"
)

# Packs / bundles (sauf RAM où "kit" est normal)
PACK_RX = re.compile(r"\b(pack|bundle|combo|kit (upgrade|evolution|mise a niveau|complet))\b")

GOOD_STATES = {
    "neuf avec etiquette": "Neuf avec étiquette",
    "neuf sans etiquette": "Neuf sans étiquette",
    "tres bon etat": "Très bon état",
    "bon etat": "Bon état",
}


def reject_reason(text: str, category: str):
    t = normalize(text)
    if NEGATIVE_RX.search(t):
        return "mot-clé négatif"
    if SYSTEM_RX.search(t):
        return "système complet"
    if category != "RAM" and PACK_RX.search(t):
        return "pack/bundle"
    return None


def check_condition(raw_status):
    """Retourne (accepté, libellé). 'Satisfaisant' est rejeté strictement."""
    s = normalize(raw_status or "")
    if not s:
        return True, "État non précisé (filtre API)"
    if "satisfaisant" in s:
        return False, raw_status
    for key, label in GOOD_STATES.items():   # ordre : "tres bon etat" avant "bon etat"
        if key in s:
            return True, label
    return True, str(raw_status)

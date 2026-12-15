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
    r"^(pc|tour|desktop)\b|"
    r"\b((?<!pour )(?<!pour un )(?<!pour le )(?<!compatible )pc (gamer|gaming|fixe|portable|complet|bureau)|"
    r"ordinateur|laptop|notebook|macbook|imac|thinkpad|ideapad|zenbook|vivobook|inspiron|latitude|surface|omen|legion|"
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

STATUS_BY_ID = {6: "Neuf avec étiquette", 1: "Neuf sans étiquette", 2: "Très bon état",
                3: "Bon état", 4: "Satisfaisant"}


def reject_reason(text: str, category: str):
    t = normalize(text)
    if NEGATIVE_RX.search(t):
        return "mot-clé négatif"
    if SYSTEM_RX.search(t):
        return "système complet"
    if category != "RAM" and PACK_RX.search(t):
        return "pack/bundle"
    return None


def _label(item: dict) -> str:
    return str((item.get("item_box") or {}).get("accessibility_label") or "")


def item_title(item: dict) -> str:
    """Titre de l'annonce (champ title, sinon début du libellé d'accessibilité)."""
    t = item.get("title")
    if t:
        return str(t).strip()
    return re.split(r",\s*marque\s*:", _label(item))[0].strip()


def raw_status(item: dict):
    """Cherche l'état de l'annonce : champs directs, libellé 'état: ...', puis item_box."""
    for k in ("status", "condition", "item_condition"):
        v = item.get(k)
        if isinstance(v, dict):
            v = v.get("title") or v.get("name")
        if v:
            return str(v)
    for k in ("status_id", "condition_id"):
        try:
            return STATUS_BY_ID.get(int(item.get(k)))
        except (TypeError, ValueError):
            pass
    m = re.search(r"[ée]tat\s*:\s*([^,]+)", _label(item), re.I)
    if m:
        return m.group(1).strip()
    second = (item.get("item_box") or {}).get("second_line")
    return str(second) if second else None


def check_condition(raw):
    """Retourne (accepté, libellé). 'Satisfaisant' est rejeté strictement."""
    s = normalize(raw or "")
    if not s:
        return True, "⚠️ état non confirmé"
    if "satisfaisant" in s:
        return False, raw
    for key, label in GOOD_STATES.items():   # ordre : "tres bon etat" avant "bon etat"
        if key in s:
            return True, label
    return True, str(raw)

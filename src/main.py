import json
import random
import time
import traceback

from . import config as C
from . import pricing
from .extractor import ArgusEngine
from .filters import check_condition, item_title, raw_status, reject_reason
from .notifier import send_deals, send_logs
from .pricing import evaluate, sort_key
from .proxy_pool import ProxyPool
from .vinted_client import VintedClient, api_base, extract_items


def load_seen() -> dict:
    try:
        data = json.loads(C.SEEN_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    if isinstance(data, list):
        return {str(i): int(time.time()) for i in data}
    return {str(k): int(v) for k, v in data.items()}


def save_seen(seen: dict):
    limit = time.time() - C.SEEN_TTL_DAYS * 86400
    seen = {k: v for k, v in seen.items() if v >= limit}
    C.SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    C.SEEN_PATH.write_text(json.dumps(seen, indent=0, sort_keys=True), encoding="utf-8")


def run():
    alerts: list = []
    seen = load_seen()
    engine = ArgusEngine(C.ARGUS_PATH)
    pool = ProxyPool(C.VINTED_BASE, api_base(C.VINTED_BASE), alerts) if C.USE_PROXY else None
    client = VintedClient(C.VINTED_BASE, alerts, pool)
    if not client.start():
        # Aucun proxy français valide : on ne scanne PAS en direct (on verrait le catalogue américain)
        alerts.append(f"ℹ️ Aucun proxy français valide ce créneau ({pool.tested} testés) : scan ignoré.")
        send_logs(alerts)
        return

    candidates: dict = {}
    scanned = 0
    identified = 0
    sample_sent = False
    empty_logged = False
    per_query: list = []
    searches = engine.searches[:]
    random.shuffle(searches)

    for s in searches:
        if client.dead:
            break
        if client.consecutive_blocks >= C.MAX_CONSECUTIVE_BLOCKS:
            alerts.append("⛔ Trop de blocages consécutifs : scan interrompu (réessai au prochain créneau).")
            break
        time.sleep(random.uniform(*C.PAUSE_RANGE))
        data = client.search(s["q"])
        if not data:
            per_query.append(f"{s['q'][:20]}=ÉCHEC")
            continue
        items = extract_items(data)
        per_query.append(f"{s['q'][:20]}={len(items)}")
        if not items and not empty_logged:
            alerts.append(f"⚠️ Réponse sans annonce pour « {s['q']} » : "
                          + json.dumps(data, ensure_ascii=False)[:500])
            empty_logged = True
        if C.DEBUG_SAMPLE and items and not sample_sent:
            sample = {k: v for k, v in items[0].items() if k not in ("photo", "photos", "item_box")}
            alerts.append("🔬 Exemple : " + json.dumps(sample, ensure_ascii=False)[:400])
            sample_sent = True
        for it in items:
            scanned += 1
            iid = str(it.get("id"))
            if iid in seen or iid in candidates:
                continue
            ok, status_label = check_condition(raw_status(it))
            if not ok:
                continue
            title = item_title(it)
            if reject_reason(title, s["cat"]):
                continue
            match = engine.identify(s["cat"], title)
            if not match:
                continue
            identified += 1
            deal = evaluate(it, match, status_label)
            if deal:
                candidates[iid] = deal

    if pricing.SKIPPED_CURRENCIES:
        alerts.append("💱 Prix reçus en " + ", ".join(sorted(pricing.SKIPPED_CURRENCIES)) +
                      " : annonces ignorées (définis USD_TO_EUR / GBP_TO_EUR dans le workflow pour les convertir).")

    # Vérification de la description (mots interdits) sur les meilleures trouvailles
    deals = sorted(candidates.values(), key=sort_key)
    kept = []
    for n, d in enumerate(deals):
        if n < C.MAX_DETAIL_FETCH:
            time.sleep(random.uniform(1, 2.5))
            desc = client.fetch_description(d.id)
            if desc and reject_reason(desc, d.category):
                continue
        kept.append(d)

    if kept and send_deals(kept):
        now = int(time.time())
        for d in kept:
            seen[d.id] = now
        save_seen(seen)
    elif kept:
        alerts.append("⚠️ Envoi Discord échoué ou désactivé : annonces non marquées comme vues.")

    if pool and client.dead:
        alerts.append("⛔ Plus aucun proxy valide en cours de scan : arrêt propre.")
    if C.DEBUG_SAMPLE:
        alerts.append("📊 Par requête : " + " | ".join(per_query))
    if pool:
        alerts.append(f"🌐 Proxys testés : {pool.tested}, utilisés : {pool.rotations}")
    if alerts:
        alerts.append(f"ℹ️ {scanned} annonces scannées, {identified} modèles identifiés, {len(kept)} bonnes affaires.")
        send_logs(alerts)


if __name__ == "__main__":
    try:
        run()
    except Exception as e:  # ne jamais faire crasher le workflow
        send_logs([f"💥 Erreur inattendue : {type(e).__name__}: {e}", traceback.format_exc()[-1200:]])

import html
import random
import re
import time
from urllib.parse import urlencode

from . import config as C

try:
    from curl_cffi import requests as http
    HAS_CFFI = True
except ImportError:
    import requests as http
    HAS_CFFI = False

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]
IMPERSONATE = ["chrome120", "chrome124"]

CATALOG_PATH = "/svc-catalogue/items"   # servi par le host api.<domaine>


def api_base(base: str) -> str:
    """https://www.vinted.fr -> https://api.vinted.fr"""
    return re.sub(r"^(https?://)(www\.)?", r"\1api.", base)


def extract_items(data) -> list:
    """Trouve la liste d'annonces quelle que soit la structure du JSON."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if not isinstance(data, dict):
        return []
    for k in ("items", "catalog_items", "results"):
        if isinstance(data.get(k), list):
            return [x for x in data[k] if isinstance(x, dict)]
    for v in data.values():
        if isinstance(v, (dict, list)):
            found = extract_items(v)
            if found and "title" in found[0]:
                return found
    return []


class VintedClient:
    def __init__(self, base: str, alerts: list, pool=None):
        self.base = base
        self.api = api_base(base)
        self.alerts = alerts
        self.pool = pool                 # ProxyPool ou None (connexion directe)
        self.proxy = None
        self.consecutive_blocks = 0
        self.dead = False
        self.last_body = ""
        self.minimal_params = False      # passe à True si le serveur répond 400 aux filtres
        self.anon_id = None
        self.csrf = None
        self.session = None
        if not pool:
            self._new_session()

    # ------------------------------------------------------------ session
    def start(self) -> bool:
        """Prépare la session. Avec un pool : cherche un proxy français valide."""
        if self.pool:
            return self._adopt_next()
        self.warm_up()
        return True

    def _adopt_next(self) -> bool:
        res = self.pool.next_valid()
        if not res:
            self.dead = True
            return False
        self.proxy, self.session, self.anon_id, self.csrf = res
        self.consecutive_blocks = 0
        return True

    def _new_session(self):
        if HAS_CFFI:
            try:
                self.session = http.Session(impersonate=random.choice(IMPERSONATE))
            except Exception:
                self.session = http.Session(impersonate="chrome")
        else:
            self.session = http.Session()
            self.session.headers["User-Agent"] = random.choice(USER_AGENTS)
        self.session.headers.update({
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.7",
        })
        self.anon_id = None
        self.csrf = None

    def warm_up(self) -> bool:
        """Page d'accueil (host www) : cookie access_token_web + en-tête X-Anon-Id."""
        try:
            r = self.session.get(self.base + "/", timeout=25)
        except Exception as e:
            self.alerts.append(f"🌐 Init session Vinted : erreur réseau ({type(e).__name__})")
            return False
        if r.status_code in (403, 429):
            self.alerts.append(f"🚫 Init session Vinted bloquée (HTTP {r.status_code})")
            return False
        h = {k.lower(): v for k, v in r.headers.items()}
        self.anon_id = h.get("x-anon-id")
        self.csrf = h.get("x-csrf-token")
        if not self._token():
            self.alerts.append("⚠️ Cookie access_token_web introuvable après l'init de session.")
        return r.status_code < 400

    def _token(self):
        try:
            return self.session.cookies.get("access_token_web")
        except Exception:
            return None

    def _api_headers(self) -> dict:
        h = {"Referer": self.base + "/", "Origin": self.base}
        tok = self._token()
        if tok:
            h["Cookie"] = f"access_token_web={tok}"      # le cookie est posé sur www : on l'envoie à api.
        if self.anon_id:
            h["X-Anon-Id"] = self.anon_id
        if self.csrf:
            h["X-Csrf-Token"] = self.csrf
        return h

    def _renew(self) -> bool:
        """Nouvelle session : autre proxy (mode proxy) ou nouveaux cookies (mode direct)."""
        if self.pool:
            return self._adopt_next()
        self._new_session()
        time.sleep(random.uniform(2, 4))
        self.warm_up()
        return True

    # ------------------------------------------------------------ requêtes
    def _get_json(self, url: str, label: str, max_attempts: int = 3):
        """Retourne (json_ou_None, dernier_code_http)."""
        code = None
        for attempt in range(1, max_attempts + 1):
            if self.dead:
                return None, code
            try:
                r = self.session.get(url, timeout=25, headers=self._api_headers())
            except Exception as e:
                if self.pool:                      # proxy tombé : on passe au suivant
                    if self._renew():
                        continue
                    return None, code
                self.alerts.append(f"🌐 {label} : erreur réseau ({type(e).__name__})")
                time.sleep(random.uniform(3, 7))
                continue
            code = r.status_code
            if code == 200:
                self.consecutive_blocks = 0
                try:
                    return r.json(), 200
                except ValueError:
                    self.alerts.append(f"⚠️ {label} : réponse non JSON")
                    return None, 200
            if code in (400, 404):
                self.last_body = (r.text or "")[:200].replace("\n", " ")
                return None, code                # géré par search()
            if code == 401:
                if not self._renew():
                    return None, code
                continue
            if code in (403, 429):
                self.consecutive_blocks += 1
                if self.pool:                      # proxy grillé : suivant immédiatement
                    if self._renew():
                        continue
                    return None, code
                self.alerts.append(f"🚫 HTTP {code} sur {label} (tentative {attempt}/{max_attempts})")
                if attempt < max_attempts:
                    time.sleep(random.uniform(20, 45))
                    self._renew()
                    continue
                return None, code
            self.alerts.append(f"⚠️ HTTP {code} sur {label}")
            return None, code
        return None, code

    def search(self, query: str):
        full = [("search_text", query), ("currency", "EUR"), ("order", "newest_first"),
                ("per_page", C.PER_PAGE), ("page", 1)]
        full += [("status_ids[]", s) for s in C.STATUS_IDS]
        minimal = [("search_text", query), ("currency", "EUR"), ("order", "newest_first")]
        attempts = [minimal] if self.minimal_params else [full, minimal]
        label = f"recherche « {query} »"
        for params in attempts:
            url = f"{self.api}{CATALOG_PATH}?{urlencode(params)}"
            data, code = self._get_json(url, label)
            if code == 400 and params is full:
                self.minimal_params = True
                self.alerts.append("ℹ️ HTTP 400 avec les filtres complets : passage aux paramètres minimaux "
                                   "(l'état est alors vérifié côté code uniquement).")
                continue
            if code == 404:
                if not self.dead:
                    self.dead = True
                    self.alerts.append(f"❌ 404 sur {self.api}{CATALOG_PATH} : Vinted a encore changé son API.")
                return None
            if code == 400:
                self.alerts.append(f"⚠️ {label} : HTTP 400 {self.last_body}")
            return data
        return None

    def fetch_description(self, item_id: str):
        """Best effort : lit la balise og:description de la page publique."""
        if self.dead:
            return None
        try:
            r = self.session.get(f"{self.base}/items/{item_id}", timeout=20,
                                 headers={"Accept": "text/html,application/xhtml+xml"})
            if r.status_code != 200:
                return None
            m = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', r.text[:80000])
            return html.unescape(m.group(1)) if m else None
        except Exception:
            return None

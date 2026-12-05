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

# Ordre d'essai : nouvelle route, puis ancienne (retirée par Vinted, gardée en secours)
CATALOG_PATHS = ["/svc-catalogue/items", "/api/v2/catalog/items"]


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
    def __init__(self, base: str, alerts: list):
        self.base = base
        self.alerts = alerts
        self.consecutive_blocks = 0
        self.path_idx = 0
        self.dead = False
        self.session = None
        self._new_session()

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

    def warm_up(self) -> bool:
        try:
            r = self.session.get(self.base + "/", timeout=25)
        except Exception as e:
            self.alerts.append(f"🌐 Init session Vinted : erreur réseau ({type(e).__name__})")
            return False
        if r.status_code in (403, 429):
            self.alerts.append(f"🚫 Init session Vinted bloquée (HTTP {r.status_code})")
            return False
        return r.status_code < 400

    def _renew(self):
        self._new_session()
        time.sleep(random.uniform(2, 4))
        self.warm_up()

    def _get_json(self, url: str, label: str, max_attempts: int = 2):
        """Retourne (json_ou_None, dernier_code_http)."""
        code = None
        for attempt in range(1, max_attempts + 1):
            try:
                r = self.session.get(url, timeout=25, headers={"Referer": self.base + "/catalog"})
            except Exception as e:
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
            if code == 404:
                return None, 404                 # géré par search() (changement de route)
            if code == 401:
                self._renew()
                continue
            if code in (403, 429):
                self.consecutive_blocks += 1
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
        params = [("search_text", query), ("order", "newest_first"),
                  ("per_page", C.PER_PAGE), ("page", 1)]
        params += [("status_ids[]", s) for s in C.STATUS_IDS]
        qs = urlencode(params)
        while self.path_idx < len(CATALOG_PATHS):
            path = CATALOG_PATHS[self.path_idx]
            data, code = self._get_json(f"{self.base}{path}?{qs}", f"recherche « {query} »")
            if code == 404:
                self.path_idx += 1               # on passe à la route suivante
                continue
            return data
        if not self.dead:
            self.dead = True
            self.alerts.append("❌ Plus aucune route catalogue ne répond (404) : Vinted a encore changé son API.")
        return None

    def fetch_description(self, item_id: str):
        """Best effort : lit la balise og:description de la page publique."""
        try:
            r = self.session.get(f"{self.base}/items/{item_id}", timeout=20,
                                 headers={"Accept": "text/html,application/xhtml+xml"})
            if r.status_code != 200:
                return None
            m = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', r.text[:80000])
            return html.unescape(m.group(1)) if m else None
        except Exception:
            return None

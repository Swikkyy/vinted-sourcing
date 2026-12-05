import random
import time
from urllib.parse import urlencode

from . import config as C

try:
    from curl_cffi import requests as http   # empreinte TLS de navigateur : bien moins bloqué
    HAS_CFFI = True
except ImportError:                          # repli
    import requests as http
    HAS_CFFI = False

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
]
IMPERSONATE = ["chrome120", "chrome124"]


class VintedClient:
    def __init__(self, base: str, alerts: list):
        self.base = base
        self.alerts = alerts
        self.consecutive_blocks = 0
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
        """Page d'accueil -> cookies de session (nécessaires à l'API catalogue)."""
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
                    return r.json()
                except ValueError:
                    self.alerts.append(f"⚠️ {label} : réponse non JSON")
                    return None
            if code == 401:                      # cookies expirés
                self._renew()
                continue
            if code in (403, 429):
                self.consecutive_blocks += 1
                self.alerts.append(f"🚫 HTTP {code} sur {label} (tentative {attempt}/{max_attempts})")
                if attempt < max_attempts:
                    time.sleep(random.uniform(20, 45))
                    self._renew()
                    continue
                return None
            self.alerts.append(f"⚠️ HTTP {code} sur {label}")
            return None
        return None

    def search(self, query: str):
        params = [("search_text", query), ("order", "newest_first"),
                  ("per_page", C.PER_PAGE), ("page", 1)]
        params += [("status_ids[]", s) for s in C.STATUS_IDS]
        url = f"{self.base}/api/v2/catalog/items?{urlencode(params)}"
        return self._get_json(url, f"recherche « {query} »")

    def fetch_description(self, item_id: str):
        """Best effort : ne génère ni alerte ni blocage."""
        try:
            r = self.session.get(f"{self.base}/api/v2/items/{item_id}", timeout=20)
            if r.status_code != 200:
                return None
            return (r.json().get("item") or {}).get("description")
        except Exception:
            return None

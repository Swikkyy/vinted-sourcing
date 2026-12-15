"""Recherche de proxys français gratuits, testés en parallèle.

Garde-fous :
- seules les requêtes vers Vinted passent par le proxy (jamais Discord) ;
- la vérification TLS reste active ;
- un proxy n'est accepté que si Vinted lui renvoie des prix en EUR
  (preuve qu'il est bien vu comme européen), pas seulement un HTTP 200.
"""
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FutTimeout
from urllib.parse import urlencode

import requests

from . import config as C

try:
    from curl_cffi import requests as cffi
except ImportError:          # le mode proxy a besoin de curl_cffi
    cffi = None

IP_PORT = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d{2,5}$")
BLOCK_MARKERS = re.compile(r"datadome|captcha|access denied|are you a robot", re.I)

TEXT_SOURCES = [
    ("http", "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http"
             "&timeout=3000&country=FR&ssl=all&anonymity=all"),
    ("socks5", "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=socks5"
               "&timeout=3000&country=FR"),
]
GEONODE_URL = ("https://proxylist.geonode.com/api/proxy-list?limit=200&page=1"
               "&sort_by=lastChecked&sort_type=desc&country=FR")


def _from_text(scheme: str, url: str) -> list:
    r = requests.get(url, timeout=12)
    r.raise_for_status()
    return [f"{scheme}://{ln.strip()}" for ln in r.text.splitlines() if IP_PORT.match(ln.strip())]


def _from_geonode() -> list:
    r = requests.get(GEONODE_URL, timeout=12)
    r.raise_for_status()
    out = []
    for p in r.json().get("data", []):
        protos = [str(x).lower() for x in (p.get("protocols") or [])]
        scheme = "socks5" if "socks5" in protos else ("http" if ("http" in protos or "https" in protos) else None)
        ip, port = p.get("ip"), p.get("port")
        if scheme and ip and port:
            out.append(f"{scheme}://{ip}:{port}")
    return out


def fetch_candidates(alerts: list) -> list:
    found, failed = [], 0
    for scheme, url in TEXT_SOURCES:
        try:
            found += _from_text(scheme, url)
        except Exception:
            failed += 1
    try:
        found += _from_geonode()
    except Exception:
        failed += 1
    unique = list(dict.fromkeys(found))
    random.shuffle(unique)
    if failed:
        alerts.append(f"ℹ️ {failed} source(s) de proxys injoignable(s).")
    return unique


def probe(proxy_url: str, base: str, api: str):
    """Retourne (session, anon_id, csrf) si le proxy marche pour Vinted, sinon None."""
    if cffi is None:
        return None
    from .vinted_client import extract_items   # import tardif (évite l'import circulaire)
    try:
        s = cffi.Session(impersonate="chrome", proxies={"http": proxy_url, "https": proxy_url})
        s.headers.update({"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.7"})
        r = s.get(base + "/", timeout=C.PROXY_TIMEOUT)
        if r.status_code != 200 or BLOCK_MARKERS.search(r.text[:6000]):
            return None
        tok = s.cookies.get("access_token_web")
        if not tok:
            return None
        h = {k.lower(): v for k, v in r.headers.items()}
        anon, csrf = h.get("x-anon-id"), h.get("x-csrf-token")
        headers = {"Referer": base + "/", "Origin": base, "Cookie": f"access_token_web={tok}"}
        if anon:
            headers["X-Anon-Id"] = anon
        if csrf:
            headers["X-Csrf-Token"] = csrf
        url = f"{api}/svc-catalogue/items?" + urlencode(
            [("search_text", "ryzen 5"), ("currency", "EUR"), ("order", "newest_first")])
        r2 = s.get(url, timeout=C.PROXY_TIMEOUT, headers=headers)
        if r2.status_code != 200:
            return None
        items = extract_items(r2.json())
        if not items:
            return None
        price = items[0].get("price")
        cur = price.get("currency_code") if isinstance(price, dict) else None
        if cur != "EUR":                       # vue non européenne : proxy inutile
            return None
        return s, anon, csrf
    except Exception:
        return None


class ProxyPool:
    def __init__(self, base: str, api: str, alerts: list):
        self.base, self.api, self.alerts = base, api, alerts
        self.candidates: list = []
        self.loaded = False
        self.tested = 0
        self.rotations = 0
        self.deadline = time.time() + C.PROXY_TIME_BUDGET

    def next_valid(self):
        """Retourne (proxy_url, session, anon_id, csrf) ou None si rien ne passe."""
        if not self.loaded:
            self.candidates = fetch_candidates(self.alerts)
            self.loaded = True
        while self.candidates and self.tested < C.MAX_PROXY_TESTS and time.time() < self.deadline:
            n = min(C.PROXY_BATCH, len(self.candidates), C.MAX_PROXY_TESTS - self.tested)
            batch = [self.candidates.pop() for _ in range(n)]
            self.tested += n
            ex = ThreadPoolExecutor(max_workers=n)
            futs = {ex.submit(probe, p, self.base, self.api): p for p in batch}
            winner = None
            try:
                for f in as_completed(futs, timeout=C.PROXY_BATCH_TIMEOUT):
                    try:
                        res = f.result()
                    except Exception:
                        res = None
                    if res:
                        winner = (futs[f],) + res
                        break
            except FutTimeout:
                pass
            ex.shutdown(wait=False, cancel_futures=True)
            if winner:
                self.rotations += 1
                return winner
        return None

import re
from dataclasses import dataclass

from . import config as C
from .filters import item_title

AMOUNT_RX = re.compile(r"(\d+(?:[.,]\d{1,2})?)\s?(€|\$|£)")
SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP"}

SKIPPED_CURRENCIES: set = set()   # devises rencontrées sans taux de change défini


@dataclass
class Deal:
    id: str
    category: str
    model: str
    title: str
    url: str
    status: str
    price: float
    total: float
    ref: float
    saving: float
    pct: float
    suspect: bool


def to_float(v):
    if isinstance(v, dict):
        v = v.get("amount")
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _currency(v):
    return v.get("currency_code") if isinstance(v, dict) else None


def price_info(item: dict):
    """Retourne (prix, total_avec_protection_ou_0, devise)."""
    p, t = item.get("price"), item.get("total_item_price")
    price, total = to_float(p), to_float(t)
    cur = _currency(p) or _currency(t)
    label = str((item.get("item_box") or {}).get("accessibility_label") or "")
    amts = [(float(a.replace(",", ".")), SYMBOLS[s]) for a, s in AMOUNT_RX.findall(label)]
    if not price and amts:
        price = amts[0][0]
    if not total and len(amts) > 1:
        total = amts[1][0]
    if not cur and amts:
        cur = amts[0][1]
    return price, total, (cur or "EUR")


def evaluate(item: dict, match, status_label: str):
    price, total_item, cur = price_info(item)
    if price <= 0:
        return None
    if cur != "EUR":
        rate = C.FX_TO_EUR.get(cur, 0)
        if not rate:
            SKIPPED_CURRENCIES.add(cur)
            return None
        price, total_item = price * rate, total_item * rate
    base = max(total_item, price) if total_item else price + C.BUYER_FEE_FIXED + C.BUYER_FEE_PCT * price
    total = base + C.SHIPPING_ESTIMATE
    saving = match.ref_price - total
    pct = saving / match.ref_price
    if pct < C.MIN_DISCOUNT or saving < C.MIN_SAVING_EUR:
        return None
    iid = str(item["id"])
    url = item.get("url") or f"{C.VINTED_BASE}/items/{iid}"
    if url.startswith("/"):
        url = C.VINTED_BASE + url
    return Deal(iid, match.category, match.model, item_title(item), url,
                status_label, price, total, match.ref_price, saving, pct,
                pct > C.SUSPECT_DISCOUNT)


def sort_key(d: Deal):
    return (-d.saving, -d.pct) if C.SORT_BY == "eur" else (-d.pct, -d.saving)

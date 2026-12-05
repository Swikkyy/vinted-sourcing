from dataclasses import dataclass

from . import config as C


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


def evaluate(item: dict, match, status_label: str):
    price = to_float(item.get("price"))
    if price <= 0:
        return None
    total_item = to_float(item.get("total_item_price"))  # inclut la protection acheteur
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
    return Deal(iid, match.category, match.model, item.get("title", "").strip(), url,
                status_label, price, total, match.ref_price, saving, pct,
                pct > C.SUSPECT_DISCOUNT)


def sort_key(d: Deal):
    return (-d.saving, -d.pct) if C.SORT_BY == "eur" else (-d.pct, -d.saving)

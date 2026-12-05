import json
import re
from dataclasses import dataclass

from .filters import normalize


@dataclass
class Match:
    category: str
    model: str
    ref_price: float


def _alias_regex(alias: str) -> re.Pattern:
    body = r"\s+".join(re.escape(x) for x in alias.split())
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")


def _bare_variants(alias: str, cfg: dict) -> set:
    """'rtx 3060 ti' -> '3060 ti' si autorisé par la catégorie."""
    out = set()
    tokens = alias.split()
    for i, tok in enumerate(tokens):
        if tok.isdigit() and len(tok) >= 4:
            rest = tokens[i:]
            ok = len(tok) >= cfg.get("bare_min_digits", 99) or (
                len(rest) > 1 and cfg.get("bare_suffix_ok", False))
            if ok and i > 0:
                out.add(" ".join(rest))
            break
    return out


class ArgusEngine:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.searches = data["searches"]
        self.cats = {name: self._prepare(cfg) for name, cfg in data["categories"].items()}

    @staticmethod
    def _prepare(cfg: dict) -> dict:
        cfg = dict(cfg)
        cfg["_exclude"] = [re.compile(p) for p in cfg.get("exclude_regex", [])]
        cfg["_include"] = [re.compile(p) for p in cfg.get("include_regex", [])]
        if cfg["type"] == "alias":
            entries = []
            for label, m in cfg["models"].items():
                aliases = set()
                for a in (m.get("aliases") or [label]):
                    a = normalize(a)
                    aliases.add(a)
                    aliases |= _bare_variants(a, cfg)
                for a in aliases:
                    entries.append((len(a), _alias_regex(a), label, float(m["price"])))
            entries.sort(key=lambda e: -e[0])  # alias le plus long = le plus précis
            cfg["_entries"] = entries
        return cfg

    def identify(self, category: str, title: str):
        cfg = self.cats.get(category)
        if not cfg:
            return None
        t = normalize(title)
        if any(r.search(t) for r in cfg["_exclude"]):
            return None
        if cfg["_include"] and not all(r.search(t) for r in cfg["_include"]):
            return None
        res = getattr(self, f"_id_{cfg['type']}")(cfg, t)
        if not res or not res[1]:
            return None
        return Match(category, res[0], float(res[1]))

    # --- types d'extracteurs -------------------------------------------------
    def _id_alias(self, cfg, t):
        for _, rx, label, price in cfg["_entries"]:
            if rx.search(t):
                return label, price
        return None

    def _id_ram(self, cfg, t):
        g = re.search(r"ddr ?([345])(?!\d)", t)
        if not g:
            return None
        gen = g.group(1)
        kit = re.search(r"(?<!\d)(\d{1,2}) ?x ?(\d{1,3}) ?(?:go|gb)\b", t)
        if kit:
            total = int(kit.group(1)) * int(kit.group(2))
        else:
            total = next((int(n) for n in re.findall(r"(?<!\d)(\d{1,3}) ?(?:go|gb)\b", t)
                          if int(n) in (4, 8, 16, 32, 64, 128)), None)
        if not total:
            return None
        price = cfg["prices"].get(f"ddr{gen}", {}).get(str(total))
        return (f"DDR{gen} {total} Go", price) if price else None

    def _id_psu(self, cfg, t):
        tier = re.search(r"\b(bronze|gold|platinum)\b", t)
        if not tier:
            return None
        w = (re.search(r"(?<!\d)(\d{3,4}) ?w(?:atts?)?(?![a-z])", t)
             or re.search(r"\b(?:rm|rmx|rme|cx|tx|hx|gx|gf|gm|mwe|ps)\s?(\d{3,4})(?!\d)", t))
        if not w:
            return None
        watt = int(w.group(1))
        table = cfg["prices"][tier.group(1)]
        key = min(table, key=lambda k: abs(int(k) - watt))
        if abs(int(key) - watt) > 100:
            return None
        return f"Alim 80+ {tier.group(1).capitalize()} {watt} W", table[key]

    def _id_storage(self, cfg, t):
        kind = "nvme" if re.search(r"nvme|(?<![a-z])m\.? ?2(?!\d)", t) else "sata"  # défaut prudent : SATA
        cap = re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?) ?(to|tb|go|gb)\b", t)
        if not cap:
            return None
        n = float(cap.group(1).replace(",", "."))
        gb = n * 1000 if cap.group(2) in ("to", "tb") else n
        bucket = min((120, 250, 500, 1000, 2000, 4000), key=lambda b: abs(gb - b) / b)
        if abs(gb - bucket) / bucket > 0.15:
            return None
        names = {120: "128 Go", 250: "256 Go", 500: "512 Go", 1000: "1 To", 2000: "2 To", 4000: "4 To"}
        price = cfg["prices"].get(kind, {}).get(str(bucket))
        return (f"SSD {kind.upper()} {names[bucket]}", price) if price else None

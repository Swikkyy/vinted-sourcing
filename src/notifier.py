import re
import time
from datetime import datetime, timezone

import requests

from . import config as C


def eur(x: float) -> str:
    return f"{x:.2f}".replace(".", ",") + " €"


def esc(s: str) -> str:
    return re.sub(r"([\\*_`~|\[\]()>])", r"\\\1", s)


def format_line(i: int, d) -> str:
    title = esc(d.title[:90] + ("…" if len(d.title) > 90 else ""))
    warn = "⚠️ " if d.suspect else ""
    return (f"{i}. {warn}**[{d.category}]** {title} — **{eur(d.price)}** (≈ {eur(d.total)} livré) "
            f"(vs ~{d.ref:.0f} € | -{d.pct * 100:.0f} % | éco. ≈ {d.saving:.0f} €) — {d.status} "
            f"— [Lien direct]({d.url})")


def _post(url: str, payload: dict, retries: int = 3) -> bool:
    for _ in range(retries):
        try:
            r = requests.post(url, json=payload, timeout=20)
        except requests.RequestException:
            time.sleep(3)
            continue
        if r.status_code in (200, 204):
            return True
        if r.status_code == 429:
            try:
                wait = float(r.json().get("retry_after", 2))
            except Exception:
                wait = 2
            time.sleep(wait + 0.5)
            continue
        break
    return False


def build_chunks(deals) -> list:
    chunks, cur = [], ""
    for i, d in enumerate(deals, 1):
        line = format_line(i, d)
        if cur and len(cur) + len(line) + 1 > C.EMBED_CHUNK:
            chunks.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line
    if cur:
        chunks.append(cur)
    return chunks


def send_deals(deals) -> bool:
    """Un seul embed si ça tient ; sinon découpage propre (1 embed par message)."""
    chunks = build_chunks(deals)
    if C.DRY_RUN or not C.WEBHOOK_MAIN:
        print("\n\n".join(chunks))
        return False                      # rien d'envoyé -> on ne marque pas "vu"
    ok_all = True
    for n, chunk in enumerate(chunks, 1):
        title = f"🛒 Vinted : {len(deals)} bonne(s) affaire(s)"
        if len(chunks) > 1:
            title += f" (partie {n}/{len(chunks)})"
        payload = {
            "allowed_mentions": {"parse": []},
            "embeds": [{
                "title": title, "description": chunk, "color": 0x09B1BA,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "footer": {"text": "Sourcing Vinted • toutes les 3 h"},
            }],
        }
        ok_all &= _post(C.WEBHOOK_MAIN, payload)
        time.sleep(1)
    return ok_all


def send_logs(lines: list):
    if not lines:
        return
    text = "**[Vinted bot]**\n" + "\n".join(lines)
    if C.DRY_RUN or not C.WEBHOOK_LOGS:
        print(text)
        return
    _post(C.WEBHOOK_LOGS, {"content": text[:1900], "allowed_mentions": {"parse": []}})

"""kepce.org açık API'si (https://kepce.org/api).

Şartları: ticari olmayan kullanım, tanımlı User-Agent ile saatte en fazla 30 istek ve
projede görünür kepce.org bağlantısı. Site bu bağlantıyı KYK menüsünün altında gösterir.
"""
from __future__ import annotations

import requests

from .common import clean_text

BASE_URL = "https://kepce.org"
SOURCE_NAME = "kepce"
USER_AGENT = "OgrenciYemek/1.0 (+https://ogrenciyemek.com)"
MEALS = ("breakfast", "dinner")


def _get(path: str, params: dict | None = None):
    response = requests.get(
        f"{BASE_URL}{path}", params=params, timeout=20,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    response.raise_for_status()
    return response.json()


def latest_by_city() -> dict[str, str]:
    """{il_slug: onaylı son menü tarihi}"""
    data = _get("/api/v1/public/menus/latest-by-city")
    return {k: str(v)[:10] for k, v in data.items() if v}


def parse_menus(rows: list[dict]) -> list[dict]:
    """Aynı sıradaki seçenekler tek satırda birleşir: "Ezogelin Çorbası / Brokoli Çorbası"."""
    records = []
    for row in rows or []:
        meal = row.get("meal_type")
        if meal not in MEALS or row.get("status", "approved") != "approved":
            continue
        slots: dict[int, list[tuple[bool, str]]] = {}
        for pos, item in enumerate(row.get("items") or []):
            name = clean_text(item.get("name") or "")
            if not name:
                continue
            order = item.get("order_index")
            slots.setdefault(order if isinstance(order, int) else 1000 + pos, []).append((bool(item.get("is_alternative")), name))
        items = [" / ".join(name for _, name in sorted(slots[k], key=lambda x: x[0])) for k in sorted(slots)]
        if not items:
            continue
        lo, hi = row.get("calorie_range_min"), row.get("calorie_range_max")
        records.append({
            "meal": meal,
            "date": str(row.get("serve_date"))[:10],
            "items": items,
            "calories": lo if lo and lo == hi else None,
            "calorie_range": [lo, hi] if lo and hi and lo != hi else None,
        })
    return records


def fetch_city(slug: str, start: str, end: str) -> list[dict]:
    return parse_menus(_get("/api/v1/menus/range", {
        "city": slug, "start_date": start, "end_date": end, "dietary_type": "normal",
    }))

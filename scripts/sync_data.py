#!/usr/bin/env python3
"""
KYK Yemek Menüleri - Bağımsız Veri Senkronizasyon Motoru
Bu script GitHub Actions tarafından periyodik olarak çalıştırılır:
1. kepce.org açık API'sinden menüsü olan illerin onaylı menülerini alır.
2. kykyurtmenu.com üzerinden birkaç ek ili tarar.
3. Çıktıları data/kyk_today.json, data/kyk_menus.json ve data/cities.json olarak depolar.
Menüsü bulunamayan ile uydurma ya da başka ilin menüsü YAZILMAZ; kaynak o an yanıt
vermezse daha önce alınmış gerçek menü korunur.
"""

from __future__ import annotations
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.cities import CITY_NAMES, slugify_city, canonical_city
from app.scrapers import kepce, kykyurtmenu

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("kyk_sync")

TZ_ISTANBUL = ZoneInfo("Europe/Istanbul")
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

TODAY_FILE = DATA_DIR / "kyk_today.json"
ARCHIVE_FILE = DATA_DIR / "kyk_menus.json"
CITIES_FILE = DATA_DIR / "cities.json"

REAL_SOURCES = {"kepce", "kykyurtmenu", "kykyemek", "manual"}
KEEP_DAYS = 7          # arşivde kalan geçmiş gün
AHEAD_DAYS = 31        # ileriye dönük alınan gün
REFRESH_HOURS = 20     # bir ilin menüsü bu süre dolmadan yeniden istenmez
MAX_REQUESTS = 25      # kepce.org sınırı: saatte 30 istek


def load_json(path: Path) -> dict:
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"{path.name} okunamadı, boş başlatılıyor: {e}")
    return {}


def save_json(path: Path, data: dict | list, compact: bool = False) -> None:
    temp_path = path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=None if compact else 2)
    temp_path.replace(path)
    logger.info(f"{path.name} kaydedildi ({path.stat().st_size} bayt).")


def real_only(entry: dict) -> dict | None:
    """Eski sürümün yazdığı yedek (gerçek olmayan) öğünleri ayıklar."""
    out = dict(entry)
    for meal in ("breakfast", "dinner"):
        if (out.get(meal) or {}).get("source") not in REAL_SOURCES:
            out[meal] = None
    return out if out.get("breakfast") or out.get("dinner") else None


def sync_kepce(by_date: dict, fetched: dict, now: datetime) -> None:
    today = now.date()
    try:
        latest = kepce.latest_by_city()
    except Exception as e:
        logger.warning(f"kepce.org il listesi alınamadı, eldeki menüler korunuyor: {e}")
        return
    names = {slugify_city(c): c for c in CITY_NAMES}
    stale_before = (now - timedelta(hours=REFRESH_HOURS)).isoformat()
    due = [s for s, last in latest.items() if s in names and last >= today.isoformat()
           and (fetched.get(s, "") < stale_before or s not in by_date.get(today.isoformat(), {}))]
    due.sort(key=lambda s: fetched.get(s, ""))
    logger.info(f"kepce.org: {len(due)} il güncellenecek.")
    errors = 0
    for slug in due[:MAX_REQUESTS]:
        try:
            records = kepce.fetch_city(slug, today.isoformat(), (today + timedelta(days=AHEAD_DAYS)).isoformat())
        except Exception as e:
            errors += 1
            logger.warning(f"{names[slug]} kepce.org hatası: {e}")
            if errors >= 3:
                logger.warning("kepce.org art arda yanıt vermedi, bu çalıştırmada bırakılıyor.")
                break
            continue
        for rec in records:
            entry = by_date.setdefault(rec["date"], {}).setdefault(slug, {
                "city": names[slug], "city_slug": slug, "date": rec["date"], "breakfast": None, "dinner": None,
            })
            entry[rec["meal"]] = {
                "items": rec["items"], "calories": rec["calories"], "calorie_range": rec["calorie_range"],
                "source": kepce.SOURCE_NAME, "source_url": kepce.BASE_URL,
            }
        if records:
            fetched[slug] = now.isoformat()
        time.sleep(1.0)


def main():
    now_istanbul = datetime.now(TZ_ISTANBUL)
    today_iso = now_istanbul.date().isoformat()
    logger.info(f"--- KYK Menü Senkronizasyonu: {today_iso} ({now_istanbul.strftime('%H:%M:%S')}) ---")

    archive = load_json(ARCHIVE_FILE)
    oldest = (now_istanbul.date() - timedelta(days=KEEP_DAYS)).isoformat()
    by_date: dict[str, dict] = {}
    for day, entries in (archive.get("by_date") or {}).items():
        kept = {s: e for s, e in ((s, real_only(e)) for s, e in entries.items()) if e}
        if day >= oldest and kept:
            by_date[day] = kept
    fetched = dict(archive.get("fetched") or {})

    # 1. Aşama: kepce.org (birincil kaynak)
    sync_kepce(by_date, fetched, now_istanbul)
    today_pool = by_date.setdefault(today_iso, {})

    # 2. Aşama: kykyurtmenu.com üzerinden ek iller (İkincil Kaynak)
    additional_cities = ["Bursa", "Samsun", "Kayseri", "Adana", "Kocaeli", "Denizli", "Muğla", "Balıkesir"]
    for city_name in additional_cities:
        slug = slugify_city(city_name)
        if slug not in today_pool or not today_pool[slug].get("dinner"):
            try:
                logger.info(f"{city_name} kykyurtmenu deneniyor...")
                records = kykyurtmenu.fetch_city(city_name, slug)
                if any(r["date"] == today_iso for r in records):
                    if slug not in today_pool:
                        today_pool[slug] = {
                            "city": city_name,
                            "city_slug": slug,
                            "date": today_iso,
                            "breakfast": None,
                            "dinner": None,
                        }
                    for rec in records:
                        if rec["date"] != today_iso:
                            continue  # sayfa başka günü gösteriyorsa bugüne yazma
                        meal_key = rec["meal"]
                        today_pool[slug][meal_key] = {
                            "items": rec["items"],
                            "calories": rec.get("calories"),
                            "source": "kykyurtmenu",
                            "source_url": rec.get("source_url"),
                        }
                time.sleep(1.0)
            except Exception as e:
                logger.debug(f"{city_name} kykyurtmenu atlandı: {e}")

    # 3. Aşama: Şehirler Listesi & İstatistik
    cities_list = []
    for c in CITY_NAMES:
        s = slugify_city(c)
        has_data = s in today_pool and (bool(today_pool[s].get("breakfast")) or bool(today_pool[s].get("dinner")))
        cities_list.append({"name": c, "slug": s, "has_today_menu": has_data})

    today_output = {
        "last_updated": now_istanbul.isoformat(),
        "date": today_iso,
        "total_cities_with_menu": sum(1 for c in cities_list if c["has_today_menu"]),
        "sources": ["kepce", "kykyurtmenu"],
        "menus": today_pool,
    }

    if not today_pool:
        by_date.pop(today_iso, None)
    archive = {"last_updated": now_istanbul.isoformat(), "fetched": fetched, "by_date": dict(sorted(by_date.items()))}

    save_json(TODAY_FILE, today_output)
    save_json(ARCHIVE_FILE, archive, compact=True)
    save_json(CITIES_FILE, cities_list)

    logger.info(f"--- Senkronizasyon Tamamlandı! {today_output['total_cities_with_menu']} ilde güncel menü hazır. ---")


if __name__ == "__main__":
    main()

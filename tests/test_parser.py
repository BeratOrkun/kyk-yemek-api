from app.scrapers.kepce import parse_menus
from app.scrapers.kykyemek import parse_menu_html
from app.scrapers.kykyurtmenu import parse_city_page
from app.scrapers.common import parse_turkish_date


def test_turkish_date():
    assert parse_turkish_date("5 Kasım 2026 Perşembe").isoformat() == "2026-11-05"


def test_kykyemek_parser():
    html = '''<div class="card cardStyle mainPageColor">
      <p class="date">5 Kasım 2026 Perşembe</p>
      <p style="color:#503C3C; font-weight:700">Mercimek Çorbası</p>
      <p style="color:#503C3C; font-weight:700">Tavuk Sote</p>
      <p class="text-end">740 kcal</p>
    </div>'''
    rows = parse_menu_html(html, "Ankara", "dinner", "https://example.test")
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-11-05"
    assert rows[0]["items"] == ["Mercimek Çorbası", "Tavuk Sote"]
    assert rows[0]["calories"] == 740


def test_kykyurtmenu_parser():
    html = '''<h1>Ankara KYK Kahvaltı Menüsü</h1>
    <p>5 Kasım 2026 - Kahvaltı Yemek Listesi</p>
    <div><p>Kahvaltı</p><p>650 kcal</p><p>1. Yemek</p>
    <p>Haşlanmış Yumurta</p><p>2. Yemek</p><p>Beyaz Peynir</p>
    <a>🏠 Ankara Ana Menü</a></div>'''
    rows = parse_city_page(html, "Ankara", "breakfast", "https://example.test/ankara/kahvalti")
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-11-05"
    assert "Haşlanmış Yumurta" in rows[0]["items"]


def test_kepce_parser():
    rows = parse_menus([{
        "serve_date": "2026-12-26", "meal_type": "dinner", "status": "approved",
        "calorie_range_min": 1100, "calorie_range_max": 1500,
        "items": [
            {"order_index": 0, "name": "Brokoli Çorbası", "is_alternative": True},
            {"order_index": 0, "name": "Ezogelin Çorbası", "is_alternative": False},
            {"order_index": 1, "name": "Mandalina", "is_alternative": False},
        ],
    }, {"serve_date": "2026-12-26", "meal_type": "breakfast", "status": "pending", "items": [{"name": "X"}]}])
    assert len(rows) == 1
    assert rows[0]["items"] == ["Ezogelin Çorbası / Brokoli Çorbası", "Mandalina"]
    assert rows[0]["calories"] is None and rows[0]["calorie_range"] == [1100, 1500]


def test_fallback_menus_are_dropped():
    from scripts.sync_data import real_only
    entry = {"breakfast": {"items": ["x"], "source": "standart_kyk"}, "dinner": {"items": ["y"], "source": "syrblo_yedek"}}
    assert real_only(entry) is None

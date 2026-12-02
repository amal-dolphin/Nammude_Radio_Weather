# Coverage-area place type-ahead (GET /api/places/suggest, HERE Autosuggest) + DMA save round-trip of chip fields
import pytest

HOU = {"lat": 29.76, "lng": -95.37}
TEST_DMA = "test-place-suggest"


class TestPlacesSuggest:
    def test_sugar_land(self, admin, base_url):
        r = admin.get(f"{base_url}/api/places/suggest", params={"q": "sugar", **HOU}, timeout=30)
        assert r.status_code == 200, r.text
        items = r.json()
        print(items)
        sl = [p for p in items if p["title"].startswith("Sugar Land")]
        assert sl, items
        p = sl[0]
        assert p["kind"] == "city" and p["radius_m"] == 15000 and p["title"] == "Sugar Land, TX"
        assert isinstance(p["lat"], float) and isinstance(p["lng"], float)
        assert p["distance_km"] < 50
        assert all(x["distance_km"] <= 250 for x in items)

    def test_midtown(self, admin, base_url):
        r = admin.get(f"{base_url}/api/places/suggest", params={"q": "midt", **HOU}, timeout=30)
        assert r.status_code == 200, r.text
        items = r.json()
        print(items)
        m = [p for p in items if p["name"] == "Midtown" and "Houston" in p["title"]]
        assert m, items
        assert m[0]["kind"] == "neighborhood" and m[0]["radius_m"] == 5000

    def test_far_places_excluded(self, admin, base_url):
        # Dallas is ~360 km from Houston -> must be excluded when lat/lng given
        r = admin.get(f"{base_url}/api/places/suggest", params={"q": "dallas", **HOU}, timeout=30)
        assert r.status_code == 200, r.text
        items = r.json()
        print(items)
        assert not any(p.get("city") == "Dallas" and p["kind"] == "city" for p in items)
        assert all(p["distance_km"] <= 250 for p in items)
        # without near -> Dallas is found
        r2 = admin.get(f"{base_url}/api/places/suggest", params={"q": "dallas"}, timeout=30)
        assert r2.status_code == 200
        assert any("Dallas" in p["title"] for p in r2.json()), r2.json()

    @pytest.mark.parametrize("params", [{"q": "s"}, {}, {"q": "ab", "lat": 200, "lng": 0}])
    def test_validation_422(self, admin, base_url, params):
        r = admin.get(f"{base_url}/api/places/suggest", params=params, timeout=30)
        assert r.status_code == 422, r.text

    def test_producer_forbidden(self, producer, base_url):
        r = producer.get(f"{base_url}/api/places/suggest", params={"q": "sugar", **HOU}, timeout=30)
        assert r.status_code == 403

    def test_anon_unauthorized(self, anon, base_url):
        r = anon.get(f"{base_url}/api/places/suggest", params={"q": "sugar", **HOU}, timeout=30)
        assert r.status_code == 401


class TestDmaChipRoundTrip:
    def test_create_get_delete(self, admin, base_url):
        if admin.get(f"{base_url}/api/dmas/{TEST_DMA}", timeout=30).status_code == 200:
            pytest.skip("test DMA already exists")
        body = {"dma_id": TEST_DMA, "name": "TEST_Place Suggest", "timezone": "America/Denver", "station_name": "TEST",
                "languages": ["en"], "units": "imperial", "default_duration": 30, "station_style": "", "pronunciation_notes": "",
                "sign_off": "", "voices": {"en": None, "ml": None},
                "coverage_areas": [{"id": None, "name": "Sugar Land area", "geometry": "circle", "lat": 29.6197, "lng": -95.6349,
                                    "radius_m": 15000, "bbox": None, "corridor_polyline": None, "corridor_width_m": 500,
                                    "roads": ["I-69", "TX-6"], "cities": ["Sugar Land"], "neighborhoods": [], "is_default": True}]}
        try:
            r = admin.post(f"{base_url}/api/dmas", json=body, timeout=30)
            assert r.status_code in (200, 201), r.text
            g = admin.get(f"{base_url}/api/dmas/{TEST_DMA}", timeout=30).json()
            assert g["timezone"] == "America/Denver"
            a = g["coverage_areas"][0]
            assert a["roads"] == ["I-69", "TX-6"] and a["cities"] == ["Sugar Land"] and a["radius_m"] == 15000
        finally:
            admin.delete(f"{base_url}/api/dmas/{TEST_DMA}", timeout=30)
            assert admin.get(f"{base_url}/api/dmas/{TEST_DMA}", timeout=30).status_code == 404

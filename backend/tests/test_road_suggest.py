# Coverage-area road suggestion (HERE flow) + starter DMA roads backfill + catalog setup roads
import pytest

CUSTOMER_DMAS = ["hartford-new-haven-ct", "houston-tx", "new-york-ny", "cleveland-akron-canton-oh"]
HOUSTON = {"name": "TEST_Houston", "geometry": "circle", "lat": 29.76078, "lng": -95.36952, "radius_m": 25000}
TEST_SLUG = "phoenix-prescott-az"


class TestSuggestRoads:
    def test_admin_houston(self, admin, base_url):
        r = admin.post(f"{base_url}/api/coverage/suggest-roads", json=HOUSTON, timeout=60)
        assert r.status_code == 200, r.text
        roads = r.json()["roads"]
        print("Houston roads:", roads)
        assert isinstance(roads, list) and roads
        for exp in ["I-610", "I-10", "I-45"]:
            assert exp in roads
        assert len(roads) == len(set(roads))

    def test_producer_forbidden(self, producer, base_url):
        r = producer.post(f"{base_url}/api/coverage/suggest-roads", json=HOUSTON, timeout=30)
        assert r.status_code == 403

    def test_anon_unauthorized(self, anon, base_url):
        r = anon.post(f"{base_url}/api/coverage/suggest-roads", json=HOUSTON, timeout=30)
        assert r.status_code == 401

    @pytest.mark.parametrize("body", [{}, {"name": "x", "geometry": "circle", "lat": "abc", "lng": 1},
                                      {"name": "x", "geometry": "bogus", "lat": 1, "lng": 1}])
    def test_invalid_body(self, admin, base_url, body):
        r = admin.post(f"{base_url}/api/coverage/suggest-roads", json=body, timeout=30)
        assert r.status_code == 422, r.text


class TestExistingDmasBackfilled:
    @pytest.mark.parametrize("dma_id", CUSTOMER_DMAS)
    def test_areas_have_roads(self, admin, base_url, dma_id):
        r = admin.get(f"{base_url}/api/dmas/{dma_id}", timeout=30)
        assert r.status_code == 200, r.text
        areas = r.json()["coverage_areas"]
        assert areas
        for a in areas:
            print(dma_id, a["name"], a["roads"])
            assert a["roads"], f"{dma_id}/{a['name']} has no roads"


class TestCatalogSetupRoads:
    def test_setup_new_market_has_roads(self, admin, base_url):
        pre = admin.get(f"{base_url}/api/dmas/{TEST_SLUG}", timeout=30)
        if pre.status_code == 200:
            pytest.skip("phoenix-prescott-az already exists (maybe a real user) - not touching")
        try:
            r = admin.post(f"{base_url}/api/dma-catalog/{TEST_SLUG}/setup", timeout=120)
            assert r.status_code in (200, 201), r.text
            areas = r.json()["coverage_areas"]
            for a in areas:
                print("phoenix", a["name"], a["roads"])
            assert areas and all(a["roads"] for a in areas)
            g = admin.get(f"{base_url}/api/dmas/{TEST_SLUG}", timeout=30).json()
            assert all(a["roads"] for a in g["coverage_areas"])
        finally:
            d = admin.delete(f"{base_url}/api/dmas/{TEST_SLUG}", timeout=30)
            assert d.status_code in (200, 204, 404)
            assert admin.get(f"{base_url}/api/dmas/{TEST_SLUG}", timeout=30).status_code == 404

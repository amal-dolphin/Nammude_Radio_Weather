# DMA catalog (209 Nielsen markets) + admin setup-from-catalog tests
import pytest

CREATED = []


@pytest.fixture(scope="module", autouse=True)
def cleanup(admin, base_url):
    yield
    for slug in CREATED:
        admin.delete(f"{base_url}/api/dmas/{slug}")


# Catalog listing + access control
class TestCatalog:
    def test_catalog_admin(self, admin, base_url):
        r = admin.get(f"{base_url}/api/dma-catalog")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 209
        assert {"slug", "rank", "name", "state", "principal_city", "timezone", "configured_id"} <= set(data[0])
        assert sorted(d["rank"] for d in data) == list(range(1, 210))
        assert len({d["slug"] for d in data}) == 209
        dfw = next(d for d in data if d["slug"] == "dallas-fort-worth-tx")
        assert dfw["configured_id"] == "dfw-sample"
        assert all(d["timezone"].startswith(("America/", "Pacific/")) for d in data)

    def test_catalog_producer(self, producer, base_url):
        r = producer.get(f"{base_url}/api/dma-catalog")
        assert r.status_code == 200 and len(r.json()) == 209

    def test_catalog_no_token(self, anon, base_url):
        assert anon.get(f"{base_url}/api/dma-catalog").status_code == 401

    def test_catalog_pending(self, pending, base_url):
        assert pending.get(f"{base_url}/api/dma-catalog").status_code == 403


# Setup from catalog
class TestSetup:
    def test_producer_forbidden(self, producer, base_url):
        assert producer.post(f"{base_url}/api/dma-catalog/houston-tx/setup").status_code == 403

    def test_unknown_slug(self, admin, base_url):
        assert admin.post(f"{base_url}/api/dma-catalog/nowhere-zz/setup").status_code == 404

    @pytest.mark.parametrize("slug,tz,cities", [
        ("tri-cities-tn-va-tn", "America/New_York", ["Johnson City", "Kingsport", "Bristol"]),
        ("washington-dc-hagerstown-dc", "America/New_York", ["Washington", "Hagerstown"]),
    ])
    def test_setup_creates_and_idempotent(self, admin, base_url, slug, tz, cities):
        pre = admin.get(f"{base_url}/api/dmas/{slug}")
        if pre.status_code == 200:
            pytest.skip(f"{slug} already exists (not created by test)")
        r = admin.post(f"{base_url}/api/dma-catalog/{slug}/setup")
        assert r.status_code == 201, r.text
        CREATED.append(slug)
        d = r.json()
        assert d["id"] == slug
        assert d["timezone"] == tz
        assert d["languages"] == ["en", "ml"]
        assert d.get("starter_setup") is True
        names = [a["cities"][0] for a in d["coverage_areas"]]
        print(slug, names)
        assert names == cities
        assert all(a["geometry"] == "circle" and a["radius_m"] == 25000 for a in d["coverage_areas"])
        # GET persisted
        g = admin.get(f"{base_url}/api/dmas/{slug}")
        assert g.status_code == 200 and g.json()["id"] == slug
        # catalog shows configured
        cat = admin.get(f"{base_url}/api/dma-catalog").json()
        assert next(c for c in cat if c["slug"] == slug)["configured_id"] == slug
        # idempotent
        r2 = admin.post(f"{base_url}/api/dma-catalog/{slug}/setup")
        assert r2.status_code in (200, 201)
        assert r2.json()["id"] == slug
        dmas = admin.get(f"{base_url}/api/dmas").json()
        assert sum(1 for x in dmas if x["id"] == slug) == 1

    def test_setup_dfw_returns_existing(self, admin, base_url):
        r = admin.post(f"{base_url}/api/dma-catalog/dallas-fort-worth-tx/setup")
        assert r.status_code in (200, 201)
        assert r.json()["id"] == "dfw-sample"

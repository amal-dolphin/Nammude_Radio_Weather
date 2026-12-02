# Iteration 6: script PDF download, audio disabled, DMA create with slug IDs (read-only on customer data)
import pytest
import requests
from conftest import BASE_URL

CUSTOMER_DMAS = {"houston-tx", "hartford-new-haven-ct", "new-york-ny", "cleveland-akron-canton-oh"}
created = []


def _scripts(admin):
    r = admin.get(f"{BASE_URL}/api/scripts")
    assert r.status_code == 200
    d = r.json()
    return d.get("items", d) if isinstance(d, dict) else d


@pytest.fixture(scope="module")
def script_ids(admin):
    items = [s for s in _scripts(admin) if s.get("status") != "generating"]
    if not items:
        pytest.skip("no scripts")
    return items


# PDF download
class TestPdf:
    def test_pdf_admin(self, admin, script_ids):
        s = script_ids[0]
        r = admin.get(f"{BASE_URL}/api/scripts/{s['id']}/pdf")
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/pdf")
        assert r.content[:4] == b"%PDF" and len(r.content) > 2000
        cd = r.headers.get("content-disposition", "")
        assert f'filename="{s["dma_id"]}_' in cd and cd.endswith(f'_{s["language"]}.pdf"')

    def test_pdf_malayalam(self, admin, script_ids):
        ml = [s for s in script_ids if s["language"] == "ml"]
        if not ml:
            pytest.skip("no ml script")
        r = admin.get(f"{BASE_URL}/api/scripts/{ml[0]['id']}/pdf")
        assert r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 2000

    def test_pdf_producer(self, producer, script_ids):
        r = producer.get(f"{BASE_URL}/api/scripts/{script_ids[0]['id']}/pdf")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"

    def test_pdf_no_token(self, script_ids):
        r = requests.get(f"{BASE_URL}/api/scripts/{script_ids[0]['id']}/pdf")
        assert r.status_code == 401

    def test_pdf_pending_forbidden(self, pending, script_ids):
        r = pending.get(f"{BASE_URL}/api/scripts/{script_ids[0]['id']}/pdf")
        assert r.status_code in (401, 403)

    def test_pdf_missing(self, admin):
        r = admin.get(f"{BASE_URL}/api/scripts/scr_doesnotexist/pdf")
        assert r.status_code == 404


# Audio disabled (no ElevenLabs key)
class TestAudio:
    def test_voices_unconfigured(self, admin):
        r = admin.get(f"{BASE_URL}/api/audio/voices")
        assert r.status_code == 200 and r.json() == {"configured": False, "voices": []}

    def test_voices_producer_forbidden(self, producer):
        assert producer.get(f"{BASE_URL}/api/audio/voices").status_code == 403

    def test_audio_request_400(self, admin, script_ids):
        r = admin.post(f"{BASE_URL}/api/scripts/{script_ids[0]['id']}/audio")
        assert r.status_code == 400

    def test_config_status_audio(self, admin):
        r = admin.get(f"{BASE_URL}/api/config/status")
        assert r.status_code == 200
        print(r.json())


# DMA creation with slug id + validation pattern
class TestDmaCreate:
    def _body(self, admin, dma_id):
        src = admin.get(f"{BASE_URL}/api/dmas/houston-tx").json()
        keep = ["name", "timezone", "station_name", "languages", "units", "default_duration", "station_style",
                "pronunciation_notes", "sign_off", "voices", "coverage_areas"]
        b = {k: src.get(k) for k in keep}
        b["name"] = "TEST Iter6 API"
        b["dma_id"] = dma_id
        return b

    def test_bad_pattern_422(self, admin):
        r = admin.post(f"{BASE_URL}/api/dmas", json=self._body(admin, "TEST Bad ID"))
        assert r.status_code == 422

    def test_create_get_delete(self, admin):
        r = admin.post(f"{BASE_URL}/api/dmas", json=self._body(admin, "test-iter6-api"))
        assert r.status_code == 201, r.text
        created.append("test-iter6-api")
        assert r.json()["id"] == "test-iter6-api"
        dup = admin.post(f"{BASE_URL}/api/dmas", json=self._body(admin, "test-iter6-api"))
        assert dup.status_code == 409
        assert admin.get(f"{BASE_URL}/api/dmas/test-iter6-api").json()["name"] == "TEST Iter6 API"
        assert admin.delete(f"{BASE_URL}/api/dmas/test-iter6-api").status_code in (200, 204)
        created.remove("test-iter6-api")
        assert admin.get(f"{BASE_URL}/api/dmas/test-iter6-api").status_code == 404


@pytest.fixture(scope="module", autouse=True)
def _cleanup(admin):
    yield
    for i in created:
        if i not in CUSTOMER_DMAS:
            admin.delete(f"{BASE_URL}/api/dmas/{i}")

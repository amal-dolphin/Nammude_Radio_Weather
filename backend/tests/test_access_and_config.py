# Auth/role gating, invites, role changes, validation, schedule, audio (no LLM calls)
import uuid
import pytest

DMA = "dfw-sample"


def sample_dma_payload(dma_id, **over):
    p = {"dma_id": dma_id, "name": "TEST_ DMA", "timezone": "America/New_York", "station_name": "TEST FM",
         "languages": ["en"], "coverage_areas": [{"name": "TEST Area", "geometry": "circle", "lat": 40.7, "lng": -74.0,
                                                  "radius_m": 10000}]}
    p.update(over)
    return p


class TestAuthGating:
    def test_no_token_401(self, anon, base_url):
        for p in ("/api/dmas", "/api/scripts"):
            r = anon.get(base_url + p)
            assert r.status_code == 401, (p, r.status_code, r.text)

    def test_pending_me_and_403(self, pending, base_url):
        r = pending.get(base_url + "/api/me")
        assert r.status_code == 200
        assert r.json()["role"] == "pending"
        for p in ("/api/dmas", "/api/scripts", "/api/dashboard"):
            assert pending.get(base_url + p).status_code == 403, p

    def test_producer_forbidden_admin_endpoints(self, producer, base_url):
        assert producer.get(base_url + "/api/me").json()["role"] == "producer"
        assert producer.get(base_url + "/api/users").status_code == 403
        assert producer.get(base_url + "/api/invites").status_code == 403
        assert producer.post(base_url + "/api/invites", json={"email": "TEST_x@example.com"}).status_code == 403
        assert producer.post(base_url + "/api/dmas", json=sample_dma_payload("test-prod")).status_code == 403
        dma = producer.get(base_url + f"/api/dmas/{DMA}").json()
        assert producer.put(base_url + f"/api/dmas/{DMA}", json={**dma, "dma_id": DMA}).status_code == 403
        assert producer.put(base_url + f"/api/dmas/{DMA}/schedule",
                            json={"enabled": False, "days": [0], "hours": [6]}).status_code == 403
        assert producer.get(base_url + "/api/dmas").status_code == 200
        assert producer.get(base_url + "/api/scripts").status_code == 200

    def test_admin_ok(self, admin, base_url):
        assert admin.get(base_url + "/api/me").json()["role"] == "admin"
        for p in ("/api/users", "/api/invites", "/api/dmas", "/api/scripts", "/api/dashboard", "/api/jobs"):
            assert admin.get(base_url + p).status_code == 200, p


class TestInvitesAndRoles:
    def test_invite_create_list_revoke(self, admin, base_url):
        email = f"TEST_inv_{uuid.uuid4().hex[:6]}@example.com"
        r = admin.post(base_url + "/api/invites", json={"email": email, "role": "producer"})
        assert r.status_code == 200, r.text
        inv = r.json()
        assert inv["status"] == "pending" and inv["role"] == "producer" and inv["email"] == email.lower()
        lst = admin.get(base_url + "/api/invites").json()
        assert any(i["id"] == inv["id"] for i in lst)
        assert admin.delete(base_url + f"/api/invites/{inv['id']}").status_code == 200
        lst = admin.get(base_url + "/api/invites").json()
        assert next(i for i in lst if i["id"] == inv["id"])["status"] == "revoked"
        assert admin.delete(base_url + f"/api/invites/{inv['id']}").status_code == 404

    def test_invite_invalid_role_422(self, admin, base_url):
        r = admin.post(base_url + "/api/invites", json={"email": "TEST_bad@example.com", "role": "superadmin"})
        assert r.status_code == 422

    def test_body_role_ignored_for_producer(self, producer, base_url):
        r = producer.get(base_url + "/api/users", json={"role": "admin"})
        assert r.status_code == 403

    def test_demote_only_admin_409(self, admin, base_url):
        users = admin.get(base_url + "/api/users").json()["users"]
        admins = [u for u in users if u["role"] == "admin"]
        me = admin.get(base_url + "/api/me").json()
        if len(admins) != 1:
            pytest.skip(f"{len(admins)} admins exist; cannot test only-admin guard safely")
        r = admin.patch(base_url + f"/api/users/{me['user_id']}/role", json={"role": "producer"})
        assert r.status_code == 409

    def test_role_patch_same_role(self, admin, base_url):
        users = admin.get(base_url + "/api/users").json()["users"]
        prod = next(u for u in users if u.get("email") == "producer+clerk_test@example.com")
        r = admin.patch(base_url + f"/api/users/{prod['user_id']}/role", json={"role": "producer"})
        assert r.status_code == 200 and r.json()["role"] == "producer"
        assert admin.patch(base_url + f"/api/users/{prod['user_id']}/role", json={"role": "god"}).status_code == 403
        assert admin.patch(base_url + "/api/users/nope/role", json={"role": "producer"}).status_code == 404


class TestValidation:
    def test_generate_validation(self, admin, base_url):
        g = lambda **b: admin.post(base_url + "/api/generate", json={"dma_id": DMA, "language": "en", "duration": 30,
                                                                       "coverage_area_ids": [], **b})
        assert g(duration=45).status_code == 422
        assert g(language="fr").status_code == 422
        assert g(coverage_area_ids=["area_nope"]).status_code == 400
        assert g(dma_id="nope-dma").status_code == 404

    def test_generate_language_not_enabled(self, admin, base_url):
        did = f"test-{uuid.uuid4().hex[:6]}"
        r = admin.post(base_url + "/api/dmas", json=sample_dma_payload(did))
        assert r.status_code == 201, r.text
        try:
            r = admin.post(base_url + "/api/generate", json={"dma_id": did, "language": "ml", "duration": 30})
            assert r.status_code == 400 and "not enabled" in r.text
        finally:
            assert admin.delete(base_url + f"/api/dmas/{did}").status_code == 200

    def test_dma_create_validation(self, admin, base_url):
        assert admin.post(base_url + "/api/dmas", json=sample_dma_payload("test-tz", timezone="Mars/Base")).status_code == 422
        assert admin.post(base_url + "/api/dmas", json=sample_dma_payload("Bad ID!")).status_code == 422
        bad_area = [{"name": "TEST bbox", "geometry": "bbox", "lat": 40.7, "lng": -74.0}]
        assert admin.post(base_url + "/api/dmas", json=sample_dma_payload("test-bbox", coverage_areas=bad_area)).status_code == 422

    def test_dma_crud(self, admin, base_url):
        did = f"test-{uuid.uuid4().hex[:6]}"
        r = admin.post(base_url + "/api/dmas", json=sample_dma_payload(did))
        assert r.status_code == 201
        assert admin.post(base_url + "/api/dmas", json=sample_dma_payload(did)).status_code == 409
        got = admin.get(base_url + f"/api/dmas/{did}").json()
        assert got["name"] == "TEST_ DMA" and got["coverage_areas"][0]["id"].startswith("area_")
        upd = sample_dma_payload(did, name="TEST_ Renamed")
        upd["coverage_areas"] = got["coverage_areas"]
        assert admin.put(base_url + f"/api/dmas/{did}", json=upd).status_code == 200
        assert admin.get(base_url + f"/api/dmas/{did}").json()["name"] == "TEST_ Renamed"
        assert admin.put(base_url + f"/api/dmas/{did}", json=sample_dma_payload("test-other")).status_code == 400
        assert admin.delete(base_url + f"/api/dmas/{did}").status_code == 200
        assert admin.get(base_url + f"/api/dmas/{did}").status_code == 404


class TestScheduleAndAudio:
    def test_schedule_put_not_configured(self, admin, base_url):
        before = admin.get(base_url + f"/api/dmas/{DMA}").json()["schedule"]
        try:
            r = admin.put(base_url + f"/api/dmas/{DMA}/schedule",
                          json={"enabled": True, "days": [0, 1, 2, 3, 4], "hours": [6, 7, 8], "lead_minutes": 15, "duration": 30})
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["schedule_status"]["state"] == "not_configured"
            assert "NOT active" in d["schedule_status"]["message"]
            runs = d["next_runs"]
            assert runs and all(x["slot_local"].endswith(("-06:00", "-05:00")) for x in runs)
            assert all(int(x["slot_local"][11:13]) in (6, 7, 8) for x in runs)
            assert all(x["run_local"][14:16] == "45" for x in runs)
        finally:
            admin.put(base_url + f"/api/dmas/{DMA}/schedule", json=before)

    def test_schedule_lead_validation(self, admin, base_url):
        for lead in (4, 56):
            r = admin.put(base_url + f"/api/dmas/{DMA}/schedule",
                          json={"enabled": False, "days": [0], "hours": [6], "lead_minutes": lead})
            assert r.status_code == 422

    def test_audio_disabled(self, admin, base_url):
        sid = admin.get(base_url + "/api/scripts").json()[0]["id"]
        r = admin.post(base_url + f"/api/scripts/{sid}/audio")
        assert r.status_code == 400 and "disabled" in r.json()["detail"].lower()

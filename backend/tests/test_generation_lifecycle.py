# Real generation (HERE + OpenAI), script lifecycle, regenerate, scheduled test-run idempotency
import re
import time
import pytest

DMA = "dfw-sample"
ML_RE = re.compile(r"[\u0D00-\u0D7F]")


def poll_job(s, base_url, job_id, timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        j = s.get(base_url + f"/api/jobs/{job_id}").json()
        if j["status"] in ("succeeded", "failed", "partial", "skipped"):
            return j
        time.sleep(4)
    pytest.fail(f"job {job_id} did not finish")


class TestGenerationLifecycle:
    state = {}

    def test_01_generate_en(self, producer, base_url):
        r = producer.post(base_url + "/api/generate", json={"dma_id": DMA, "language": "en", "duration": 15,
                                                             "coverage_area_ids": ["area_dallas"]})
        assert r.status_code == 202, r.text
        job = poll_job(producer, base_url, r.json()["id"])
        assert job["status"] == "succeeded", job
        assert job["provider_status"]
        sid = job["script_ids"][0]
        s = producer.get(base_url + f"/api/scripts/{sid}").json()
        assert s["status"] == "ready_for_review"
        assert s["original_text"] and s["facts"] and isinstance(s["included_fact_ids"], list)
        f = s["facts"][0]
        assert f["provider"] and f["source_time"] is not None and f["retrieved_at"]
        assert "producer_notes" in s and s["provider_status"]
        assert s["coverage_area_names"] == ["Dallas core"]
        self.__class__.state["sid"] = sid

    def test_02_existing_ml_script_is_malayalam(self, admin, base_url):
        ml = [x for x in admin.get(base_url + "/api/scripts?language=ml").json() if x["status"] != "failed"]
        assert ml
        s = admin.get(base_url + f"/api/scripts/{ml[0]['id']}").json()
        text = s.get("edited_text") or s["original_text"]
        assert len(ML_RE.findall(text)) > len(text) * 0.3

    def test_03_lifecycle(self, producer, admin, base_url):
        sid = self.state.get("sid") or pytest.skip("no script")
        u = lambda p: base_url + f"/api/scripts/{sid}{p}"
        assert producer.post(u("/read")).status_code == 409
        r = producer.patch(u(""), json={"edited_text": "TEST_ edited copy. Traffic is moving on I-35E."})
        assert r.status_code == 200
        d = r.json()
        assert d["edited_by"]["email"] == "producer+clerk_test@example.com" or d["edited_by"]
        assert d["edited_text"].startswith("TEST_")
        r = admin.post(u("/approve"))
        assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["approved_by"]
        assert admin.post(u("/approve")).status_code == 409
        r = producer.patch(u(""), json={"edited_text": "TEST_ edited again after approval."})
        assert r.json()["status"] == "ready_for_review" and r.json()["approved_by"] is None
        admin.post(u("/approve"))
        r = producer.post(u("/read"))
        assert r.status_code == 200 and r.json()["status"] == "read" and r.json()["read_by"]
        assert producer.patch(u(""), json={"edited_text": "x"}).status_code == 409
        actions = [h["action"] for h in admin.get(u("")).json()["history"]]
        for a in ("script.generated", "script.edited", "script.approved", "script.marked_read"):
            assert a in actions, actions

    def test_04_regenerate_supersedes(self, admin, base_url):
        en = [x for x in admin.get(base_url + "/api/scripts?language=en&status=ready_for_review").json()
              if x["trigger"] == "manual"]
        if not en:
            pytest.skip("no reusable script")
        old = en[0]["id"]
        r = admin.post(base_url + f"/api/scripts/{old}/regenerate")
        assert r.status_code == 202, r.text
        job = poll_job(admin, base_url, r.json()["id"])
        assert job["status"] == "succeeded", job
        assert job["regenerated_from"] == old
        assert admin.get(base_url + f"/api/scripts/{old}").json()["status"] == "superseded"
        new = admin.get(base_url + f"/api/scripts/{job['script_ids'][0]}").json()
        assert new["regenerated_from"] == old and new["status"] == "ready_for_review"
        assert admin.post(base_url + f"/api/scripts/{old}/regenerate").status_code == 409

    def test_05_scheduled_test_run_idempotent(self, admin, base_url):
        def scheduled_scripts():
            return [x for x in admin.get(base_url + f"/api/scripts?dma_id={DMA}&limit=500").json() if x["trigger"] == "scheduled"]
        before = scheduled_scripts()
        for _ in range(2):
            r = admin.post(base_url + f"/api/dmas/{DMA}/schedule/test-run")
            assert r.status_code == 200 and r.json()["ok"]
            time.sleep(3)
        deadline = time.time() + 150
        while time.time() < deadline:
            jobs = [j for j in admin.get(base_url + "/api/jobs?type=scheduled").json()]
            if jobs and all(j["status"] not in ("queued", "running") for j in jobs):
                break
            time.sleep(5)
        after = scheduled_scripts()
        keys = {}
        for s in after:
            k = (s["broadcast_time"], s["language"])
            keys[k] = keys.get(k, 0) + 1
        assert all(v == 1 for v in keys.values()), keys
        assert len(after) - len(before) <= 2

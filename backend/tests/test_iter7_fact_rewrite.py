# Iteration 7: POST /api/scripts/{id}/rewrite (producer-selected facts) — validation, job lifecycle, supersede, no fixed_facts leak
import json
import time
import pytest
import requests

STATE = "/tmp/iter7_state.json"


def _save(**kw):
    try:
        d = json.load(open(STATE))
    except Exception:
        d = {}
    d.update(kw)
    json.dump(d, open(STATE, "w"))


def _wait_job(c, base_url, job_id, timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"{base_url}/api/jobs/{job_id}").json()
        if j["status"] in ("succeeded", "failed", "partial", "skipped"):
            return j
        time.sleep(3)
    pytest.fail(f"job {job_id} did not finish")


class TestFactRewrite:
    ctx = {}

    # Setup: generate a TEST script for houston-tx as producer
    def test_00_generate_test_script(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": "en", "duration": 60})
        assert r.status_code == 202, r.text
        job = r.json()
        _save(gen_job=job["id"])
        j = _wait_job(producer, base_url, job["id"])
        assert j["status"] == "succeeded", j
        sid = j["script_ids"][0]
        s = producer.get(f"{base_url}/api/scripts/{sid}").json()
        assert s["status"] == "ready_for_review"
        assert len(s["facts"]) > len(s["included_fact_ids"]) >= 1
        self.ctx["A"] = s
        _save(script_a=sid)

    # Auth: no token -> 401
    def test_01_no_token(self, anon, base_url):
        sid = self.ctx["A"]["id"]
        r = anon.post(f"{base_url}/api/scripts/{sid}/rewrite", json={"fact_ids": ["x"]})
        assert r.status_code == 401

    # Validation: empty list -> 422
    def test_02_empty(self, producer, base_url):
        r = producer.post(f"{base_url}/api/scripts/{self.ctx['A']['id']}/rewrite", json={"fact_ids": []})
        assert r.status_code == 422

    # Validation: unknown fact -> 400
    def test_03_unknown(self, producer, base_url):
        A = self.ctx["A"]
        r = producer.post(f"{base_url}/api/scripts/{A['id']}/rewrite", json={"fact_ids": [A["included_fact_ids"][0], "ZZ99"]})
        assert r.status_code == 400
        assert "ZZ99" in r.json()["detail"]

    # Pending user -> 403
    def test_04_pending(self, pending, base_url):
        A = self.ctx["A"]
        r = pending.post(f"{base_url}/api/scripts/{A['id']}/rewrite", json={"fact_ids": A["included_fact_ids"]})
        assert r.status_code in (401, 403)

    # Status 'read' -> 409 (existing read script, no mutation since rejected)
    def test_05_read_409(self, admin, base_url):
        lst = admin.get(f"{base_url}/api/scripts", params={"status": "read", "limit": 5}).json()
        items = lst if isinstance(lst, list) else lst.get("items", lst.get("scripts", []))
        if not items:
            pytest.skip("no read script available")
        s = items[0]
        fid = (s.get("facts") or [{"id": "T1"}])[0]["id"]
        r = admin.post(f"{base_url}/api/scripts/{s['id']}/rewrite", json={"fact_ids": [fid]})
        assert r.status_code == 409

    # Valid rewrite: included facts + one unused -> new script includes all selected
    def test_06_valid_rewrite(self, producer, base_url):
        A = self.ctx["A"]
        unused = [f["id"] for f in A["facts"] if f["id"] not in A["included_fact_ids"]]
        sel = list(A["included_fact_ids"]) + [unused[-1]]
        r = producer.post(f"{base_url}/api/scripts/{A['id']}/rewrite", json={"fact_ids": sel})
        assert r.status_code == 202, r.text
        job = r.json()
        assert "fixed_facts" not in job
        assert job["regenerated_from"] == A["id"]
        _save(rewrite_job=job["id"])
        j = _wait_job(producer, base_url, job["id"])
        assert "fixed_facts" not in j
        assert j["status"] == "succeeded", j
        jobs = producer.get(f"{base_url}/api/jobs", params={"limit": 20}).json()
        jobs = jobs if isinstance(jobs, list) else jobs.get("items", [])
        assert all("fixed_facts" not in x for x in jobs)
        B = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        _save(script_b=B["id"])
        self.ctx["B"] = B
        self.ctx["sel"] = sel
        missing = set(sel) - set(B["included_fact_ids"])
        assert not missing, f"selected facts missing from included_fact_ids: {missing}; included={B['included_fact_ids']}"
        assert any("Rewritten from" in n and f"{len(sel)} producer-selected" in n for n in B["producer_notes"]), B["producer_notes"]
        assert {f["id"] for f in B["facts"]} == set(sel)

    # Original becomes superseded and further rewrite -> 409
    def test_07_superseded_409(self, producer, base_url):
        A = self.ctx["A"]
        s = producer.get(f"{base_url}/api/scripts/{A['id']}").json()
        assert s["status"] == "superseded"
        r = producer.post(f"{base_url}/api/scripts/{A['id']}/rewrite", json={"fact_ids": A["included_fact_ids"]})
        assert r.status_code == 409

# Iteration 12: duration-based content selection (15/30/60/90/120/150), fact priority/rank tiers,
# missed priority-1 producer note, DMA default_duration + schedule duration, rewrite regression.
# Spends 3 OpenAI generations (EN 15/90/150) + 1 rewrite. Cleanup in test_zz_cleanup (restores Hartford DMA doc).
# Run with: pytest tests/test_iter12_duration_selection.py -n 0 -v -s
import asyncio
import json
import os
import sys
import time
import types

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter12_state.json"
BACKUP = "/tmp/iter12_hartford_backup.json"


def _save(key, val):
    try:
        d = json.load(open(STATE))
    except Exception:
        d = {}
    d.setdefault(key, [])
    if val not in d[key]:
        d[key].append(val)
    json.dump(d, open(STATE, "w"))


def _load(key):
    try:
        return json.load(open(STATE)).get(key, [])
    except Exception:
        return []


def _wait_job(client, base_url, job_id, timeout=240):
    end = time.time() + timeout
    j = {}
    while time.time() < end:
        j = client.get(f"{base_url}/api/jobs/{job_id}").json()
        for sid in j.get("script_ids", []):
            _save("scripts", sid)
        if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
            return j
        time.sleep(4)
    return j


def _generate(client, base_url, lang, duration):
    t0 = time.time()
    r = client.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": lang, "duration": duration})
    assert r.status_code == 202, r.text
    _save("jobs", r.json()["id"])
    j = _wait_job(client, base_url, r.json()["id"])
    assert j["status"] == "succeeded", j
    s = client.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
    _save(f"d{duration}", s["id"])
    print(f"\n--- {lang} {duration}s took {time.time() - t0:.1f}s est={s.get('estimated_seconds')} used={s['included_fact_ids']}")
    print("TEXT:", s.get("original_text") or s.get("text"))
    print("NOTES:", s.get("producer_notes"))
    return s


def _check_priorities(s):
    facts = s["facts"]
    assert facts, "no facts"
    pr = [f.get("priority") for f in facts]
    assert all(p in (1, 2, 3, 4) for p in pr), pr
    assert pr == sorted(pr), f"facts not ordered by priority: {pr}"
    assert [f.get("rank") for f in facts] == list(range(1, len(facts) + 1))


# ---- unit: rank_facts / _priority (no LLM) ----
class TestRankUnit:
    def test_tiers_and_order(self):
        from facts import rank_facts
        facts = [
            {"id": "N1", "kind": "local_news", "data": {"headline": "Local bakery wins award"}},
            {"id": "N2", "kind": "local_news", "data": {"headline": "Boil water notice issued for Pasadena"}},
            {"id": "W1", "kind": "weather_observation", "data": {}},
            {"id": "F1", "kind": "traffic_flow", "data": {"jam_factor": 9}},
            {"id": "F2", "kind": "traffic_flow", "data": {"jam_factor": 3}},
            {"id": "T1", "kind": "traffic_incident", "data": {"type": "accident", "severity": "major"}},
            {"id": "T2", "kind": "traffic_incident", "data": {"type": "accident", "severity": "minor"}},
            {"id": "T3", "kind": "traffic_incident", "data": {"type": "roadClosure", "description": "Construction closure", "start_time": "2026-01-01T00:00:00Z"}},
            {"id": "A1", "kind": "weather_alert", "data": {"name": "Flood Warning", "severity": "severe"}},
            {"id": "D1", "kind": "weather_outlook", "data": {}},
        ]
        out = rank_facts(facts)
        p = {f["id"]: f["priority"] for f in out}
        print(p, [f["id"] for f in out])
        assert p["A1"] == 1 and p["T1"] == 1 and p["N2"] == 1
        assert p["T2"] == 2 and p["F1"] == 2 and p["T3"] == 2
        assert p["F2"] == 3 and p["W1"] == 3 and p["D1"] == 3
        assert p["N1"] == 4
        assert [f["priority"] for f in out] == sorted(f["priority"] for f in out)
        assert [f["rank"] for f in out] == list(range(1, 11))
        assert out[0]["id"] == "A1"  # alerts lead within tier 1

    def test_missed_priority_note_mocked(self, monkeypatch):
        """write_script adds 'High-priority items not included' when P1 facts unused (OpenAI mocked)."""
        import script_writer as sw
        facts = [{"id": "T1", "kind": "traffic_incident", "priority": 1, "rank": 1, "area": "A", "text": "x", "provider": "p", "retrieved_at": "now"},
                 {"id": "W1", "kind": "weather_observation", "priority": 3, "rank": 2, "area": "A", "text": "y", "provider": "p", "retrieved_at": "now"}]
        payload = {"headline": "h", "script": "Weather is seventy degrees.", "language": "en", "estimated_seconds": 3,
                   "included_fact_ids": ["W1"], "producer_notes": [], "source_timestamps": []}

        class FakeResp:
            status = "completed"; id = "r1"; output = []; output_text = json.dumps(payload)

        class FakeClient:
            def __init__(self, **kw):
                self.responses = types.SimpleNamespace(create=self._create)
            async def _create(self, **kw):
                return FakeResp()
            async def close(self):
                pass

        monkeypatch.setattr(sw.openai, "AsyncOpenAI", FakeClient)
        monkeypatch.setenv("OPENAI_API_KEY", "x"); monkeypatch.setenv("OPENAI_MODEL", "m")
        kw = dict(dma={"name": "D"}, areas=[], language="en", duration=60, slot_local="t", timezone_name="tz",
                  facts=facts, provider_notes=[])
        out = asyncio.run(sw.write_script(**kw))
        assert any("High-priority items not included" in n and "T1" in n for n in out["producer_notes"]), out["producer_notes"]
        out2 = asyncio.run(sw.write_script(**kw, must_include=["W1"]))
        assert not any("High-priority" in n for n in out2["producer_notes"])


# ---- API validation for durations ----
class TestDurationValidation:
    def test_generate_rejects_45(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": "en", "duration": 45})
        assert r.status_code == 422, r.text

    def test_dma_default_and_schedule_150(self, admin, base_url):
        doc = _db.dmas.find_one({"id": "hartford-new-haven-ct"}, {"_id": 0})
        if not os.path.exists(BACKUP):
            json.dump(doc, open(BACKUP, "w"))
        body = admin.get(f"{base_url}/api/dmas/hartford-new-haven-ct").json()
        body = {**body, "dma_id": body.get("dma_id") or body["id"], "default_duration": 150}
        r = admin.put(f"{base_url}/api/dmas/hartford-new-haven-ct", json=body)
        assert r.status_code == 200, r.text
        assert admin.get(f"{base_url}/api/dmas/hartford-new-haven-ct").json()["default_duration"] == 150
        bad = admin.put(f"{base_url}/api/dmas/hartford-new-haven-ct", json={**body, "default_duration": 45})
        assert bad.status_code == 422
        sch = {**doc["schedule"], "duration": 120, "enabled": False}
        r = admin.put(f"{base_url}/api/dmas/hartford-new-haven-ct/schedule", json=sch)
        assert r.status_code == 200, r.text
        assert r.json()["schedule"]["duration"] == 120
        assert admin.put(f"{base_url}/api/dmas/hartford-new-haven-ct/schedule", json={**sch, "duration": 45}).status_code == 422


# ---- Generation at several durations (3 OpenAI calls) ----
class TestDurations:
    def test_en_15(self, producer, base_url):
        s = _generate(producer, base_url, "en", 15)
        _check_priorities(s)
        assert s["estimated_seconds"] <= 15 * 1.25 + 0.5

    def test_en_90(self, producer, base_url):
        s = _generate(producer, base_url, "en", 90)
        _check_priorities(s)
        assert len(s["included_fact_ids"]) == len(set(s["included_fact_ids"]))
        assert s["estimated_seconds"] <= 90 * 1.25

    def test_en_150(self, producer, base_url):
        s = _generate(producer, base_url, "en", 150)
        _check_priorities(s)
        assert len(s["included_fact_ids"]) == len(set(s["included_fact_ids"]))
        assert s["estimated_seconds"] <= 150 * 1.25

    def test_compare_counts_and_missed_note(self, producer, base_url):
        got = {}
        for d in (15, 90, 150):
            ids = _load(f"d{d}")
            if not ids:
                pytest.skip(f"no d{d}")
            got[d] = producer.get(f"{base_url}/api/scripts/{ids[0]}").json()
        n = {d: len(s["included_fact_ids"]) for d, s in got.items()}
        est = {d: s["estimated_seconds"] for d, s in got.items()}
        print("COUNTS:", n, "EST:", est)
        assert n[15] <= n[90] <= n[150] and n[15] < n[150]
        assert est[15] < est[90] < est[150]
        for d, s in got.items():
            p1 = [f["id"] for f in s["facts"] if f["priority"] == 1]
            missed = [i for i in p1 if i not in s["included_fact_ids"]]
            note = any("High-priority items not included" in x for x in s["producer_notes"])
            print(d, "P1:", p1, "missed:", missed, "note:", note)
            assert bool(missed) == note


class TestRegression:
    def test_rewrite_selected(self, producer, base_url):
        sids = _load("d90")
        if not sids:
            pytest.skip("no d90")
        s = producer.get(f"{base_url}/api/scripts/{sids[0]}").json()
        t = [f["id"] for f in s["facts"] if f["kind"].startswith("traffic")][:1]
        w = [f["id"] for f in s["facts"] if f["kind"].startswith("weather")][:1]
        n = [f["id"] for f in s["facts"] if f["kind"].startswith("local")][-1:]
        pick = t + w + n
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/rewrite", json={"fact_ids": pick})
        assert r.status_code == 202, r.text
        _save("jobs", r.json()["id"])
        j = _wait_job(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        ns = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        print("Rewrite:", pick, ns.get("original_text"), ns["included_fact_ids"], ns["producer_notes"])
        assert set(ns["included_fact_ids"]) <= set(pick) and set(pick) <= set(ns["included_fact_ids"])
        assert not any("High-priority" in x for x in ns["producer_notes"])
        assert [f["id"] for f in ns["facts"]] == [f["id"] for f in s["facts"]]


def test_zz_cleanup():
    from gridfs import GridFS
    fs = GridFS(_db, collection="audio")
    sids = set(_load("scripts"))
    for jid in _load("jobs"):
        sids |= set((_db.generation_jobs.find_one({"id": jid}) or {}).get("script_ids", []))
    for sid in sids:
        for f in _db["audio.files"].find({"metadata.script_id": sid}, {"_id": 1}):
            fs.delete(f["_id"])
        _db.scripts.delete_one({"id": sid})
    for jid in _load("jobs"):
        _db.generation_jobs.delete_one({"id": jid})
    if os.path.exists(BACKUP):
        doc = json.load(open(BACKUP))
        _db.dmas.replace_one({"id": doc["id"]}, doc)
        assert _db.dmas.find_one({"id": doc["id"]})["default_duration"] == doc["default_duration"]

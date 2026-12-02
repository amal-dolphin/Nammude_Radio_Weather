# Iteration 13: OpenAI-based fact ranking (fact_ranker.ai_rank), ranking_facts job stage, rank fields on stored facts,
# NWS alert text format, no on-air data caveats, AI-ranking failure fallback, rewrite does not re-rank.
# Spends: 1 API generation (Houston EN 60) + 1 in-process generation with AI ranking forced to fail + 1 rewrite.
# Run with: pytest tests/test_iter13_ai_ranking.py -n 0 -v -s
import asyncio
import json
import os
import re
import sys
import time
import types

import httpx
import openai
import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter13_state.json"
CAVEATS = re.compile(r"(doesn'?t|does not|didn'?t|did not|not) (specify|say|state|mention|given|stated)|report (doesn|does not)|no details? (were|was) (given|provided)", re.I)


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


def _wait_job(client, base_url, job_id, timeout=300):
    end, j, stages = time.time() + timeout, {}, []
    while time.time() < end:
        j = client.get(f"{base_url}/api/jobs/{job_id}").json()
        for sid in j.get("script_ids", []):
            _save("scripts", sid)
        if j.get("stage") and (not stages or stages[-1] != j["stage"]):
            stages.append(j["stage"])
        if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
            return j, stages
        time.sleep(1)
    return j, stages


# ---- unit: ai_rank failure + success ordering (OpenAI mocked) ----
def _fake_openai(create):
    class C:
        def __init__(self, **kw):
            self.responses = types.SimpleNamespace(create=create)
        async def close(self):
            pass
    return types.SimpleNamespace(AsyncOpenAI=C, OpenAIError=openai.OpenAIError)


FACTS = [{"id": "W1", "kind": "weather_observation", "area": "A", "text": "70F", "priority": 3, "rank": 1},
         {"id": "T1", "kind": "traffic_incident", "area": "A", "text": "Crash I-45", "priority": 2, "rank": 2},
         {"id": "N1", "kind": "local_news", "area": "A", "text": "Fair", "priority": 4, "rank": 3}]


class TestAiRankUnit:
    def test_failure_returns_note_and_keeps_order(self, monkeypatch):
        import fact_ranker as fr
        async def boom(**kw):
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://x"))
        monkeypatch.setattr(fr, "openai", _fake_openai(boom))
        facts = [dict(f) for f in FACTS]
        out, note = asyncio.run(fr.ai_rank(facts, dma={"name": "D", "coverage_areas": []}, slot_local="t"))
        assert [f["id"] for f in out] == ["W1", "T1", "N1"]
        assert note and note.startswith("AI ranking unavailable") and "built-in priority rules were used" in note
        assert all("ranked_by" not in f for f in out)

    def test_success_orders_and_tags(self, monkeypatch):
        import fact_ranker as fr
        ranking = {"ranking": [{"id": "T1", "priority": 1, "score": 95, "reason": "Fresh crash on I-45"},
                               {"id": "W1", "priority": 3, "score": 150, "reason": "Current conditions"},
                               {"id": "N1", "priority": 3, "score": 40, "reason": "Event"}]}
        async def ok(**kw):
            return types.SimpleNamespace(output_text=json.dumps(ranking))
        monkeypatch.setattr(fr, "openai", _fake_openai(ok))
        out, note = asyncio.run(fr.ai_rank([dict(f) for f in FACTS], dma={"name": "D", "coverage_areas": []}, slot_local="t"))
        assert note is None
        assert [f["id"] for f in out] == ["T1", "W1", "N1"]
        assert [f["rank"] for f in out] == [1, 2, 3]
        assert out[1]["rank_score"] == 100  # clamped
        assert all(f["ranked_by"] == "ai" for f in out)

    def test_missing_id_falls_back_to_rules(self, monkeypatch):
        import fact_ranker as fr
        ranking = {"ranking": [{"id": "T1", "priority": 1, "score": 90, "reason": "r"}]}
        async def ok(**kw):
            return types.SimpleNamespace(output_text=json.dumps(ranking))
        monkeypatch.setattr(fr, "openai", _fake_openai(ok))
        out, note = asyncio.run(fr.ai_rank([dict(f) for f in FACTS], dma={"name": "D", "coverage_areas": []}, slot_local="t"))
        by = {f["id"]: f for f in out}
        assert by["W1"]["ranked_by"] == "rules" and by["T1"]["ranked_by"] == "ai"
        assert out[0]["id"] == "T1"

    def test_alert_text_format(self):
        from facts import _date
        txt = _date("2026-01-22T20:15:00-06:00", "America/Chicago")
        assert "T20" not in txt and "Jan" in txt, txt


# ---- live generation: Houston EN 60 (1 OpenAI rank + 1 write) ----
class TestLiveGeneration:
    def test_generate_houston_60(self, producer, base_url):
        t0 = time.time()
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": "en", "duration": 60})
        assert r.status_code == 202, r.text
        _save("jobs", r.json()["id"])
        j, stages = _wait_job(producer, base_url, r.json()["id"])
        print(f"\nstages={stages} took {time.time()-t0:.1f}s")
        assert j["status"] == "succeeded", j
        assert "ranking_facts" in stages, stages
        assert stages.index("ranking_facts") < stages.index("writing_script") if "writing_script" in stages else True
        s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        _save("d60", s["id"])
        print("TEXT:", s["original_text"]); print("NOTES:", s["producer_notes"]); print("USED:", s["included_fact_ids"])
        for f in s["facts"][:12]:
            print(f["rank"], f["id"], f["priority"], f.get("rank_score"), f.get("ranked_by"), "|", f.get("rank_reason"), "|", f["text"][:110])

    def _s(self, producer, base_url):
        ids = _load("d60")
        if not ids:
            pytest.skip("no d60")
        return producer.get(f"{base_url}/api/scripts/{ids[0]}").json()

    def test_rank_fields(self, producer, base_url):
        s = self._s(producer, base_url)
        facts = s["facts"]
        ai = [f for f in facts if f.get("ranked_by") == "ai"]
        assert len(ai) >= len(facts) * 0.9, f"{len(ai)}/{len(facts)} ai-ranked"
        for f in ai:
            assert f["priority"] in (1, 2, 3, 4) and 0 <= f["rank_score"] <= 100 and f["rank_reason"]
        assert [f["rank"] for f in facts] == list(range(1, len(facts) + 1))
        keys = [(f["priority"], -f.get("rank_score", -1)) for f in facts]
        assert keys == sorted(keys)
        assert not any("AI ranking unavailable" in n for n in s["producer_notes"])

    def test_script_follows_ranking_and_notes(self, producer, base_url):
        s = self._s(producer, base_url)
        used = s["included_fact_ids"]
        p1 = [f["id"] for f in s["facts"] if f["priority"] == 1]
        missed = [i for i in p1 if i not in used]
        note = [n for n in s["producer_notes"] if "High-priority items not included" in n]
        print("P1:", p1, "missed:", missed, "note:", note)
        assert bool(missed) == bool(note)
        for m in missed:
            assert m in note[0]
        short = s["estimated_seconds"] < 60 * 0.7
        assert short == any("not enough usable" in n for n in s["producer_notes"]), (s["estimated_seconds"], s["producer_notes"])
        if p1:
            assert any(i in used for i in p1[:2]), "top urgent items not used"

    def test_alert_text_and_no_caveats(self, producer, base_url):
        s = self._s(producer, base_url)
        for f in s["facts"]:
            if f["kind"] == "weather_alert":
                print("ALERT:", f["text"][:200])
                assert "watche)" not in f["text"] and "(NWS " in f["text"]
                assert not re.search(r"valid until \d{4}-\d{2}-\d{2}T", f["text"]), f["text"]
        assert not CAVEATS.search(s["original_text"]), s["original_text"]


# ---- AI ranking failure, in-process execute_job (1 OpenAI write) ----
class TestRankFailureFallback:
    def test_generation_succeeds_with_note(self, monkeypatch):
        import fact_ranker as fr
        import generation as gen
        from core import now_utc
        async def boom(**kw):
            raise openai.APITimeoutError(request=httpx.Request("POST", "https://x"))
        monkeypatch.setattr(fr, "openai", _fake_openai(boom))

        async def run():
            dma = await gen.db.dmas.find_one({"id": "houston-tx"}, {"_id": 0})
            job, _ = await gen.create_job(dma=dma, languages=["en"], area_ids=None, duration=30, trigger="manual",
                                          slot=gen.next_hour_slot(dma["timezone"], now_utc()),
                                          actor={"id": "TEST_iter13", "email": "TEST_iter13@example.com", "name": "TEST_iter13"})
            _save("jobs", job["id"])
            out = await gen.execute_job(job["id"])
            return out
        j = asyncio.run(run())
        for sid in j["script_ids"]:
            _save("scripts", sid)
        assert j["status"] == "succeeded", j
        s = _db.scripts.find_one({"id": j["script_ids"][0]}, {"_id": 0})
        print("FALLBACK NOTES:", s["producer_notes"])
        assert any(n.startswith("AI ranking unavailable (APITimeoutError)") and "built-in priority rules were used" in n for n in s["producer_notes"])
        assert all(f.get("ranked_by") is None for f in s["facts"])
        assert s["original_text"]


# ---- Rewrite must not re-rank ----
class TestRewrite:
    def test_rewrite_no_rerank(self, producer, base_url):
        ids = _load("d60")
        if not ids:
            pytest.skip("no d60")
        s = producer.get(f"{base_url}/api/scripts/{ids[0]}").json()
        pick = [s["facts"][0]["id"]] + [f["id"] for f in s["facts"] if f["kind"] == "weather_observation"][:1]
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/rewrite", json={"fact_ids": pick})
        assert r.status_code == 202, r.text
        _save("jobs", r.json()["id"])
        j, stages = _wait_job(producer, base_url, r.json()["id"])
        print("rewrite stages:", stages)
        assert j["status"] == "succeeded", j
        assert "ranking_facts" not in stages
        ns = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        _save("scripts", ns["id"])
        print("REWRITE:", ns["original_text"], ns["included_fact_ids"], ns["producer_notes"])
        assert set(ns["included_fact_ids"]) == set(pick)
        assert [(f["id"], f.get("rank"), f.get("rank_reason")) for f in ns["facts"]] == \
               [(f["id"], f.get("rank"), f.get("rank_reason")) for f in s["facts"]]
        assert not any("AI ranking" in n for n in ns["producer_notes"])


def test_zz_cleanup():
    if os.environ.get("KEEP_ITER13"):
        pytest.skip("keeping data for UI test")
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

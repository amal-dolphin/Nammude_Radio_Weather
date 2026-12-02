# Iteration 10: Local news (Google News) in scripts, Malayalam code-mixing, rewrite w/ news fact, audio voice settings.
# Spends: ~4 OpenAI generations + 2 ElevenLabs clips. All created scripts/jobs/DMA/GridFS cleaned in test_zz_cleanup.
# Run with: pytest tests/test_iter10_local_news.py -n 0 -v
import asyncio
import copy
import json
import os
import re
import sys
import time

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter10_state.json"
TEST_DMA = "test-iter10-nonews"
LATIN_WORDS = ["traffic", "update", "weather", "forecast", "news", "accident", "lane", "exit", "highway", "freeway",
               "delay", "rain", "degrees", "police", "Houston", "I-", "US-", "Loop", "Beltway"]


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


def _wait_job(client, base_url, job_id, timeout=180):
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


def _generate(client, base_url, dma_id, lang, duration=60):
    r = client.post(f"{base_url}/api/generate", json={"dma_id": dma_id, "language": lang, "duration": duration})
    assert r.status_code == 202, r.text
    _save("jobs", r.json()["id"])
    return _wait_job(client, base_url, r.json()["id"])


def _script(client, base_url, sid):
    return client.get(f"{base_url}/api/scripts/{sid}").json()


# ---- unit: provider / gather_facts no-news path (no LLM) ----
class TestNewsUnit:
    def test_no_news_note_unit(self):
        from facts import gather_facts
        houston = _db.dmas.find_one({"id": "houston-tx"}, {"_id": 0})
        areas = [a for a in houston["coverage_areas"] if a.get("is_default", True)][:1]
        g = asyncio.run(gather_facts(areas, "imperial", {"name": "Zzqxv Nowhereville, ZZ"}))
        assert not [f for f in g["facts"] if f["kind"] == "local_news"]
        assert g["provider_status"]["news"]["ok"] is True
        assert g["provider_status"]["news"]["item_count"] == 0
        assert any("No local news" in n for n in g["notes"]), g["notes"]
        assert any(f["kind"].startswith("traffic") or f["kind"].startswith("weather") for f in g["facts"])

    def test_news_error_note_unit(self, monkeypatch):
        import facts as facts_mod

        async def boom(*_a, **_k):
            return {"ok": False, "error": "Google News: HTTP 503", "items": [], "retrieved_at": "2026-01-01T00:00:00+00:00", "query": "x", "events": [], "approved_sources": []}
        monkeypatch.setattr(facts_mod, "fetch_news", boom)
        houston = _db.dmas.find_one({"id": "houston-tx"}, {"_id": 0})
        areas = [a for a in houston["coverage_areas"] if a.get("is_default", True)][:1]
        g = asyncio.run(facts_mod.gather_facts(areas, "imperial", {"name": "Houston, TX"}))
        assert any("Local news unavailable" in n for n in g["notes"])
        assert g["provider_status"]["news"]["ok"] is False


# ---- API: Generate Now Houston en + ml with news ----
class TestGenerateWithNews:
    def test_en_generate_has_news(self, producer, base_url):
        j = _generate(producer, base_url, "houston-tx", "en")
        assert j["status"] == "succeeded", j
        s = _script(producer, base_url, j["script_ids"][0])
        _save("en_script", s["id"])
        news = [f for f in s["facts"] if f["kind"] == "local_news"]
        assert 1 <= len(news) <= 8
        assert all(re.fullmatch(r"N\d", f["id"]) for f in news)
        assert s["provider_status"]["news"]["ok"] is True and s["provider_status"]["news"]["provider"] == "Google News"
        used = s["included_fact_ids"]
        used_news = [i for i in used if i.startswith("N")]
        print("EN script:", s["original_text"])
        print("EN used:", used, "notes:", s["producer_notes"])
        assert 1 <= len(used_news) <= 2, used
        assert any(i[0] in "TF" for i in used), "traffic missing"
        assert any(i[0] in "WHA" for i in used), "weather missing"
        # attribution of outlet
        outlets = [f["data"]["source"] for f in news if f["id"] in used_news]
        assert any(o.split(" ")[0].lower() in s["original_text"].lower() for o in outlets), outlets

    def test_ml_generate_codemixed(self, producer, base_url):
        j = _generate(producer, base_url, "houston-tx", "ml")
        assert j["status"] == "succeeded", j
        s = _script(producer, base_url, j["script_ids"][0])
        _save("ml_script", s["id"])
        text = s["original_text"]
        print("ML script:", text)
        print("ML used:", s["included_fact_ids"], "notes:", s["producer_notes"])
        latin = re.findall(r"[A-Za-z][A-Za-z\-]+", text)
        print("Latin words:", latin)
        assert len(re.findall(r"[\u0D00-\u0D7F]", text)) > 50
        assert len(latin) >= 3
        low = text.lower()
        assert sum(w.lower() in low for w in LATIN_WORDS) >= 2
        assert any(i.startswith("N") for i in s["included_fact_ids"])


# ---- Rewrite with a selected news fact ----
class TestRewriteWithNews:
    def test_rewrite_selected_news(self, producer, base_url):
        sids = _load("en_script")
        if not sids:
            pytest.skip("no en script")
        s = _script(producer, base_url, sids[0])
        news = [f for f in s["facts"] if f["kind"] == "local_news" and f["id"] not in s["included_fact_ids"]] or \
               [f for f in s["facts"] if f["kind"] == "local_news"]
        traffic = [f["id"] for f in s["facts"] if f["kind"].startswith("traffic")][:2]
        pick = traffic + [news[0]["id"]]
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/rewrite", json={"fact_ids": pick})
        assert r.status_code == 202, r.text
        _save("jobs", r.json()["id"])
        j = _wait_job(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        ns = _script(producer, base_url, j["script_ids"][0])
        _save("rewrite_script", ns["id"])
        print("Rewrite pick:", pick, "news headline:", news[0]["text"])
        print("Rewrite text:", ns["original_text"], ns["included_fact_ids"])
        assert news[0]["id"] in ns["included_fact_ids"]
        assert set(ns["included_fact_ids"]) <= set(pick)
        assert _script(producer, base_url, s["id"])["status"] == "superseded"


# ---- Audio: EN duo + ML solo with new voice settings ----
def _wait_audio(sid, timeout=180):
    end = time.time() + timeout
    a = {}
    while time.time() < end:
        a = (_db.scripts.find_one({"id": sid}, {"audio": 1}) or {}).get("audio") or {}
        if a.get("status") in ("ready", "failed"):
            return a
        time.sleep(3)
    return a


class TestAudio:
    def test_voice_settings(self):
        from audio import _voice_settings
        v2 = _voice_settings("eleven_multilingual_v2")
        assert v2.stability == 0.35 and v2.style == 0.35
        v3 = _voice_settings("eleven_v3")
        assert v3.stability == 0.5

    @pytest.mark.parametrize("key,body", [("rewrite_script", {"reader": "male", "format": "duo"}),
                                          ("ml_script", {"reader": "female", "format": "solo"})])
    def test_audio_and_download(self, producer, base_url, key, body):
        sids = _load(key)
        if not sids:
            pytest.skip(f"no {key}")
        sid = sids[0]
        r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json=body)
        assert r.status_code == 202, r.text
        a = _wait_audio(sid)
        assert a["status"] == "ready", a
        u = producer.get(f"{base_url}/api/scripts/{sid}/audio-url", params={"download": "true"}).json()
        assert u["filename"].endswith(".mp3")
        resp = requests.get(u["url"])
        assert resp.status_code == 200
        assert "attachment" in resp.headers.get("content-disposition", "").lower()
        assert len(resp.content) > 100_000


# ---- Manual generation on DMA where news has no items ----
class TestNoNewsGeneration:
    def test_generate_no_news_dma(self, producer, base_url):
        houston = _db.dmas.find_one({"id": "houston-tx"}, {"_id": 0})
        doc = copy.deepcopy(houston)
        doc.update({"id": TEST_DMA, "name": "TEST_Zzqxv Nowhereville, ZZ", "schedule": None})
        doc.pop("schedule_status", None)
        _db.dmas.delete_one({"id": TEST_DMA})
        _db.dmas.insert_one(doc)
        _save("dmas", TEST_DMA)
        j = _generate(producer, base_url, TEST_DMA, "en", 30)
        assert j["status"] == "succeeded", j
        s = _script(producer, base_url, j["script_ids"][0])
        print("NoNews text:", s["original_text"], s["producer_notes"])
        assert not [f for f in s["facts"] if f["kind"] == "local_news"]
        assert any("No local news" in n for n in s["producer_notes"])
        assert s["provider_status"]["news"]["item_count"] == 0


def test_zz_cleanup():
    from gridfs import GridFS
    fs = GridFS(_db, collection="audio")
    sids = set(_load("scripts"))
    for jid in _load("jobs"):
        j = _db.generation_jobs.find_one({"id": jid}) or {}
        sids |= set(j.get("script_ids", []))
    for sid in sids:
        for f in _db["audio.files"].find({"metadata.script_id": sid}, {"_id": 1}):
            fs.delete(f["_id"])
        _db.scripts.delete_one({"id": sid})
    for jid in _load("jobs"):
        _db.generation_jobs.delete_one({"id": jid})
    for did in _load("dmas"):
        _db.dmas.delete_one({"id": did})

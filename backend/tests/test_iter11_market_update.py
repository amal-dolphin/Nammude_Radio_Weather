# Iteration 11: market-update format (traffic -> weather -> news), weather outlook D facts, news/event N facts,
# 15/30/60 durations, DMA approved news_sources filter, rewrite + audio regression.
# Spends ~5 OpenAI generations + 1 rewrite + 1 ElevenLabs clip. Cleanup in test_zz_cleanup (restores Houston DMA).
# Run with: pytest tests/test_iter11_market_update.py -n 0 -v -s
import asyncio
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
STATE = "/tmp/iter11_state.json"
BACKUP = "/tmp/iter11_houston_backup.json"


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


def _wait_job(client, base_url, job_id, timeout=200):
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
    r = client.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": lang, "duration": duration})
    assert r.status_code == 202, r.text
    _save("jobs", r.json()["id"])
    j = _wait_job(client, base_url, r.json()["id"])
    assert j["status"] == "succeeded", j
    return client.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()


def _order_ok(text, lang):
    if lang != "en":
        return True
    low = text.lower()
    w, n = low.find("now, your weather"), low.find("in the news")
    return w > 0 and (n == -1 or n > w)


# ---- unit: outlook facts from HERE (no LLM) ----
class TestOutlookUnit:
    def test_outlook_and_news_facts(self):
        from facts import gather_facts
        houston = _db.dmas.find_one({"id": "houston-tx"}, {"_id": 0})
        houston = {**houston, "news_sources": []}
        areas = [a for a in houston["coverage_areas"] if a.get("is_default", True)]
        g = asyncio.run(gather_facts(areas, "imperial", houston))
        d = [f for f in g["facts"] if f["kind"] == "weather_outlook"]
        print("D facts:", [f["text"] for f in d])
        assert d, "no outlook facts"
        tonight = [f for f in d if f["data"]["period"] == "tonight"]
        tomorrow = [f for f in d if f["data"]["period"] == "tomorrow"]
        assert tonight and "Tonight (" in tonight[0]["text"] and "low" in tonight[0]["text"]
        assert tomorrow and "Tomorrow (" in tomorrow[0]["text"] and "high" in tomorrow[0]["text"]
        assert "forecast for" in d[0]["text"]
        h = [f for f in g["facts"] if f["kind"] == "weather_forecast"]
        assert h and h[0]["text"].startswith("Hourly forecast for ")
        n = [f for f in g["facts"] if f["kind"] in ("local_news", "local_event")]
        print("N facts:", [f["text"] for f in n])
        assert n and all("published" in f["text"] and "reported by" in f["text"] for f in n)
        assert all(re.fullmatch(r"N\d+", f["id"]) for f in n)


# ---- API: full 60s EN/ML, 15s, 30s ----
class TestDurations:
    def test_en_60(self, producer, base_url):
        s = _generate(producer, base_url, "en", 60)
        _save("en60", s["id"])
        print("EN60:", s["estimated_seconds"], s["original_text"], s["included_fact_ids"], s["producer_notes"])
        assert _order_ok(s["original_text"], "en"), "weather transition missing/out of order"
        used = s["included_fact_ids"]
        assert any(i[0] in "TF" for i in used) and any(i[0] in "WHAD" for i in used)
        assert any(i.startswith("D") for i in used), "outlook not used"
        assert 40 <= s["estimated_seconds"] <= 80

    def test_ml_60(self, producer, base_url):
        s = _generate(producer, base_url, "ml", 60)
        _save("ml60", s["id"])
        print("ML60:", s["estimated_seconds"], s["original_text"], s["included_fact_ids"], s["producer_notes"])
        assert len(re.findall(r"[\u0D00-\u0D7F]", s["original_text"])) > 50
        used = s["included_fact_ids"]
        assert any(i[0] in "TF" for i in used) and any(i[0] in "WHAD" for i in used)
        assert 35 <= s["estimated_seconds"] <= 85

    def test_en_15(self, producer, base_url):
        s = _generate(producer, base_url, "en", 15)
        print("EN15:", s["estimated_seconds"], s["original_text"], s["included_fact_ids"], s["producer_notes"])
        assert s["estimated_seconds"] <= 25
        assert not any(i.startswith("N") for i in s["included_fact_ids"])

    def test_en_30(self, producer, base_url):
        s = _generate(producer, base_url, "en", 30)
        print("EN30:", s["estimated_seconds"], s["original_text"], s["included_fact_ids"], s["producer_notes"])
        assert s["estimated_seconds"] <= 42
        assert sum(i.startswith("N") for i in s["included_fact_ids"]) <= 1


# ---- DMA news_sources filter ----
class TestNewsSources:
    def test_set_news_sources_and_generate(self, admin, producer, base_url):
        d = admin.get(f"{base_url}/api/dmas/houston-tx").json()
        if not os.path.exists(BACKUP):
            json.dump(_db.dmas.find_one({"id": "houston-tx"}, {"_id": 0}), open(BACKUP, "w"), default=str)
        body = {k: d.get(k) for k in ("name", "timezone", "station_name", "coverage_areas", "languages", "station_style",
                                       "pronunciation_notes", "sign_off", "units", "default_duration", "voices")}
        body = {k: v for k, v in body.items() if v is not None}
        body.update({"dma_id": "houston-tx", "news_sources": ["ABC13"]})
        r = admin.put(f"{base_url}/api/dmas/houston-tx", json=body)
        assert r.status_code == 200, r.text
        assert admin.get(f"{base_url}/api/dmas/houston-tx").json()["news_sources"] == ["ABC13"]
        s = _generate(producer, base_url, "en", 60)
        n = [f for f in s["facts"] if f["kind"] in ("local_news", "local_event")]
        print("Approved N:", [(f["id"], f["provider"]) for f in n], s["provider_status"].get("news"))
        assert s["provider_status"]["news"]["approved_sources"] == ["ABC13"]
        assert all("abc13" in f["data"]["source"].lower() for f in n), [f["data"]["source"] for f in n]
        body["news_sources"] = []
        r = admin.put(f"{base_url}/api/dmas/houston-tx", json=body)
        assert r.status_code == 200 and r.json()["news_sources"] == []


# ---- Regression: rewrite + audio ----
class TestRegression:
    def test_rewrite_and_audio(self, producer, base_url):
        sids = _load("en60")
        if not sids:
            pytest.skip("no en60")
        s = producer.get(f"{base_url}/api/scripts/{sids[0]}").json()
        t = [f["id"] for f in s["facts"] if f["kind"].startswith("traffic")][:1]
        d = [f["id"] for f in s["facts"] if f["kind"] == "weather_outlook"][:1]
        n = [f["id"] for f in s["facts"] if f["kind"].startswith("local")][-1:]
        pick = t + d + n
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/rewrite", json={"fact_ids": pick})
        assert r.status_code == 202, r.text
        _save("jobs", r.json()["id"])
        j = _wait_job(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        ns = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        print("Rewrite:", pick, ns["original_text"], ns["included_fact_ids"])
        assert set(ns["included_fact_ids"]) <= set(pick) and set(n) <= set(ns["included_fact_ids"])
        r = producer.post(f"{base_url}/api/scripts/{ns['id']}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        end, a = time.time() + 180, {}
        while time.time() < end:
            a = (_db.scripts.find_one({"id": ns["id"]}, {"audio": 1}) or {}).get("audio") or {}
            if a.get("status") in ("ready", "failed"):
                break
            time.sleep(3)
        assert a.get("status") == "ready", a
        u = producer.get(f"{base_url}/api/scripts/{ns['id']}/audio-url", params={"download": "true"}).json()
        resp = requests.get(u["url"])
        assert resp.status_code == 200 and "attachment" in resp.headers.get("content-disposition", "").lower()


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
    _db.dmas.update_one({"id": "houston-tx"}, {"$set": {"news_sources": []}})

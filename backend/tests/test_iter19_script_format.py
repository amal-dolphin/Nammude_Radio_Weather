# Iteration 19: radio script format (Thanks host / First, traffic / Now, your weather / And in the news / Thank you host),
# host + attribution options on DMA and /generate, options carried through regenerate/rewrite, scheduled defaults, news links.
# Spends ~4-5 OpenAI generations. Restores houston-tx host/attribution to empty/false and deletes created scripts/jobs.
# Run with: pytest tests/test_iter19_script_format.py -n 0 -v
import asyncio
import json
import os
import re
import sys
import time

import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DMA = "houston-tx"
STATE = "/tmp/iter19_state.json"


def _st():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def _put(k, v):
    d = _st()
    d[k] = v
    json.dump(d, open(STATE, "w"))


def _track(kind, val):
    d = _st()
    d.setdefault(kind, [])
    if val not in d[kind]:
        d[kind].append(val)
    json.dump(d, open(STATE, "w"))


def _wait(client, base_url, job_id, timeout=200):
    end, j = time.time() + timeout, {}
    while time.time() < end:
        j = client.get(f"{base_url}/api/jobs/{job_id}").json()
        for sid in j.get("script_ids", []):
            _track("scripts", sid)
        if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
            return j
        time.sleep(4)
    return j


def _dma_body(d, **over):
    body = {k: v for k, v in d.items() if k not in ("id", "next_runs", "schedule", "schedule_status", "created_at", "updated_at")}
    body["dma_id"] = d["id"]
    body.update(over)
    return body


def _gen(client, base_url, lang, duration=90, **opts):
    r = client.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": lang, "duration": duration, **opts})
    assert r.status_code == 202, r.text
    _track("jobs", r.json()["id"])
    return r.json()


def _outlets(script):
    return sorted({(f.get("data") or {}).get("source") for f in script["facts"]
                   if f["kind"] in ("local_news", "local_event") and f["id"] in script["included_fact_ids"]} - {None, ""})


def _news_par(text):
    i = text.find("And in the news")
    return text[i:] if i >= 0 else ""


# ---- DMA settings: host names + default attribution ----
class TestDmaSettings:
    def test_save_and_reload(self, admin, base_url):
        d = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{DMA}", json=_dma_body(d, incoming_host="Riya", outgoing_host="Arun", news_attribution=True))
        assert r.status_code == 200, r.text
        g = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        assert (g["incoming_host"], g["outgoing_host"], g["news_attribution"]) == ("Riya", "Arun", True)
        lst = [x for x in admin.get(f"{base_url}/api/dmas").json() if x["id"] == DMA][0]
        assert lst["incoming_host"] == "Riya"

    def test_dma_host_too_long(self, admin, base_url):
        d = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{DMA}", json=_dma_body(d, incoming_host="x" * 41))
        assert r.status_code == 422

    def test_generate_host_too_long(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": "en", "duration": 60, "outgoing_host": "y" * 41})
        assert r.status_code == 422

    def test_scheduled_create_job_uses_dma_defaults(self):
        dma = _db.dmas.find_one({"id": DMA}, {"_id": 0})
        job, created = asyncio.run(_run_plain(dma))
        _track("jobs", job["id"])
        assert job["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": True}
        assert _db.generation_jobs.find_one({"id": job["id"]})["options"]["incoming_host"] == "Riya"


async def _run_plain(dma):
    from generation import create_job
    from datetime import datetime, timezone
    return await create_job(dma=dma, languages=["en"], area_ids=None, duration=30, trigger="scheduled",
                            slot=datetime(2031, 1, 1, 5, tzinfo=timezone.utc), actor={"user_id": "TEST_iter19"})


# ---- Generation: EN hosts + no attribution; EN no hosts + attribution; ML hosts ----
class TestGeneratedFormat:
    def test_start_jobs(self, admin, producer, base_url):
        a = _gen(admin, base_url, "en", 90, incoming_host="Riya", outgoing_host="Arun", attribution=False)
        assert a["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": False}
        b = _gen(producer, base_url, "en", 90, incoming_host="", outgoing_host="", attribution=True)
        assert b["options"] == {"incoming_host": "", "outgoing_host": "", "attribution": True}
        # ML with no host fields in the body -> DMA defaults (set attribution off first)
        d = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        assert admin.put(f"{base_url}/api/dmas/{DMA}", json=_dma_body(d, incoming_host=" Riya ", outgoing_host="Arun", news_attribution=False)).status_code == 200
        c = _gen(admin, base_url, "ml", 90)
        assert c["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": False}
        _put("jobs_abc", [a["id"], b["id"], c["id"]])

    def _script(self, client, base_url, idx):
        jid = _st()["jobs_abc"][idx]
        j = _wait(client, base_url, jid)
        assert j["status"] == "succeeded", j.get("errors")
        s = client.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        print("\n----- SCRIPT", idx, s["language"], s["options"], "\n", s["original_text"], "\nNOTES", s["producer_notes"])
        return s

    def test_en_hosts_no_attribution(self, admin, base_url):
        s = self._script(admin, base_url, 0)
        _put("script_a", s["id"])
        t = s["original_text"]
        assert s["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": False}
        assert t.startswith("Thanks, Riya. First, traffic."), t[:80]
        assert "Now, your weather." in t
        assert t.rstrip().endswith("Thank you, Arun."), t[-80:]
        news = _news_par(t)
        if any(f["kind"] in ("local_news", "local_event") for f in s["facts"]):
            assert "And in the news." in t
        assert "according to" not in t.lower()
        for o in _outlets(s):
            assert o.lower() not in news.lower(), f"outlet {o} named on air"

    def test_en_no_hosts_attribution(self, producer, base_url):
        s = self._script(producer, base_url, 1)
        t = s["original_text"]
        assert t.startswith("First, traffic."), t[:80]
        assert "Thanks," not in t[:40] and not re.search(r"Thank you, \w+\.\s*$", t)
        assert "Now, your weather." in t
        outs = _outlets(s)
        if outs:
            assert "And in the news." in t
            assert any(o.lower().split(" ")[0] in _news_par(t).lower() for o in outs), outs

    def test_ml_structure(self, admin, base_url):
        s = self._script(admin, base_url, 2)
        t = s["original_text"]
        assert t.startswith("Thanks, Riya."), t[:80]
        assert "traffic" in t[:60]
        assert "weather" in t.lower()
        assert t.rstrip().endswith("Thank you, Arun."), t[-80:]
        assert "according to" not in t.lower()


# ---- Regenerate / rewrite keep original options even after DMA defaults change ----
class TestOptionsCarry:
    def test_regenerate_and_rewrite_keep_options(self, admin, producer, base_url):
        sid = _st()["script_a"]
        d = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        assert admin.put(f"{base_url}/api/dmas/{DMA}", json=_dma_body(d, incoming_host="Zed", outgoing_host="Yan", news_attribution=True)).status_code == 200
        s = admin.get(f"{base_url}/api/scripts/{sid}").json()
        r = producer.post(f"{base_url}/api/scripts/{sid}/rewrite", json={"fact_ids": s["included_fact_ids"][:3]})
        assert r.status_code == 202, r.text
        _track("jobs", r.json()["id"])
        assert r.json()["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": False}
        j = _wait(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j.get("errors")
        rs = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        print("\n----- REWRITE\n", rs["original_text"])
        assert rs["options"]["incoming_host"] == "Riya"
        assert rs["original_text"].startswith("Thanks, Riya."), rs["original_text"][:60]
        assert "Zed" not in rs["original_text"]
        # regenerate (on the rewritten script; original is now superseded)
        g = admin.post(f"{base_url}/api/scripts/{rs['id']}/regenerate")
        assert g.status_code == 202, g.text
        _track("jobs", g.json()["id"])
        assert g.json()["options"] == {"incoming_host": "Riya", "outgoing_host": "Arun", "attribution": False}
        # superseded original cannot be regenerated
        assert admin.post(f"{base_url}/api/scripts/{sid}/regenerate").status_code == 409
        _wait(admin, base_url, g.json()["id"])


# ---- News links on source facts ----
class TestNewsLinks:
    def test_news_fact_link(self, admin, base_url):
        s = admin.get(f"{base_url}/api/scripts/{_st()['script_a']}").json()
        news = [f for f in s["facts"] if f["kind"] in ("local_news", "local_event")]
        assert news, "no news facts"
        for f in news:
            assert f["data"]["link"].startswith("https://news.google.com/"), f["data"].get("link")
            assert f["data"]["source"] and f["source_time"]


class TestZZCleanup:
    def test_cleanup(self, admin, base_url):
        d = admin.get(f"{base_url}/api/dmas/{DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{DMA}", json=_dma_body(d, incoming_host="", outgoing_host="", news_attribution=False))
        assert r.status_code == 200
        st = _st()
        jobs = st.get("jobs", [])
        for jid in jobs:
            j = _db.generation_jobs.find_one({"id": jid}) or {}
            for sid in j.get("script_ids", []):
                _track("scripts", sid)
        st = _st()
        _db.scripts.delete_many({"id": {"$in": st.get("scripts", [])}})
        _db.generation_jobs.delete_many({"id": {"$in": jobs}})
        print("cleaned", len(st.get("scripts", [])), "scripts", len(jobs), "jobs")

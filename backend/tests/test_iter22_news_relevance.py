# Iteration 22: important/locally-relevant news only (_weak_news, MIN_NEWS_SCORE=50, must_include bypass) and
# no thank-you closing / outgoing host. Spends 3 OpenAI generations (EN 60s houston-tx, rewrite with a low-score
# news fact, ML 60s). Run: pytest tests/test_iter22_news_relevance.py -n 0 -v -s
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
STATE = "/tmp/iter22_state.json"
NEWS = ("local_news", "local_event")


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


def _wait(client, base_url, jid):
    _track("jobs", jid)
    end, j = time.time() + 300, {}
    while time.time() < end:
        j = client.get(f"{base_url}/api/jobs/{jid}").json()
        for sid in j.get("script_ids", []):
            _track("scripts", sid)
        if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
            break
        time.sleep(4)
    return j


def _no_thanks(t, outgoing="Reilly"):
    assert not re.search(r"thank you", t, re.I), t[-120:]
    assert outgoing.lower() not in t.lower(), t[-120:]
    # only "Thanks, Tina" at the very start is allowed
    assert len(re.findall(r"\bthanks\b", t, re.I)) <= 1


# ---- Unit: _weak_news filter ----
class TestUnit:
    def test_weak_news(self):
        from script_writer import _weak_news, MIN_NEWS_SCORE
        assert MIN_NEWS_SCORE == 50
        f = lambda kind, score, by="ai", id="N1": {"id": id, "kind": kind, "rank_score": score, "ranked_by": by}
        assert _weak_news(f("local_news", 27), None) is True
        assert _weak_news(f("local_event", 49), []) is True
        assert _weak_news(f("local_news", 50), None) is False
        assert _weak_news(f("local_news", 27), ["N1"]) is False  # must_include bypass
        assert _weak_news(f("traffic_incident", 5), None) is False  # traffic never filtered
        assert _weak_news(f("local_news", -1, by="rules"), None) is False  # rule-ranked fallback keeps it
        assert _weak_news({"id": "N1", "kind": "local_news"}, None) is False

    def test_payload_filters(self, monkeypatch):
        """write_script must not send weak news to the model (captures payload, no OpenAI call)."""
        import asyncio
        import script_writer as sw
        captured = {}

        class FakeResp:
            status = "failed"
            output = []
            output_text = ""

        class FakeClient:
            def __init__(self, **k):
                self.responses = self

            async def create(self, **k):
                captured["payload"] = json.loads(k["input"][1]["content"])
                return FakeResp()

            async def close(self):
                pass

        monkeypatch.setattr(sw.openai, "AsyncOpenAI", FakeClient)
        facts = [{"id": i, "kind": k, "rank_score": s, "ranked_by": "ai", "area": "H", "text": "x", "provider": "p",
                  "retrieved_at": "t"} for i, k, s in [("N1", "local_news", 27), ("N2", "local_news", 90),
                                                       ("T1", "traffic_incident", 10), ("N3", "local_event", 40)]]
        kw = dict(dma={"name": "Houston"}, areas=[], language="en", duration=60, slot_local="x", timezone_name="UTC",
                  facts=facts, provider_notes=[], options={"incoming_host": "Tina", "outgoing_host": "R.J. Reilly"})
        with pytest.raises(sw.GenerationError):
            asyncio.run(sw.write_script(**kw))
        ids = [f["id"] for f in captured["payload"]["facts"]]
        assert ids == ["N2", "T1"], ids
        assert "outgoing_host" not in captured["payload"]
        with pytest.raises(sw.GenerationError):
            asyncio.run(sw.write_script(**kw, must_include=["N1"]))
        assert "N1" in [f["id"] for f in captured["payload"]["facts"]]


# ---- EN 60s generation ----
class TestEN:
    def test_generate(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": "en", "duration": 60,
                                                             "incoming_host": "Tina", "outgoing_host": "R.J. Reilly",
                                                             "attribution": False})
        assert r.status_code == 202, r.text
        j = _wait(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        _put("en", s["id"])
        print("\nSCRIPT:\n", s["original_text"], "\nNOTES", s["producer_notes"], "\nINCLUDED", s["included_fact_ids"])
        for f in s["facts"]:
            if f["kind"] in NEWS:
                print("NEWS", f["id"], f.get("rank_score"), f.get("ranked_by"), f["text"][:110])

    def _s(self, producer, base_url):
        sid = _st().get("en")
        if not sid:
            pytest.skip("no EN script")
        return producer.get(f"{base_url}/api/scripts/{sid}").json()

    def test_opening_no_closing(self, producer, base_url):
        s = self._s(producer, base_url)
        t = s["original_text"].strip()
        assert t.startswith("Thanks, Tina. First, traffic."), t[:60]
        _no_thanks(t)
        last = re.split(r"(?<=[.!?])\s+", t)[-1]
        print("LAST SENTENCE:", last)
        assert not re.search(r"(that's|that is) (it|all|your)|stay safe|have a (great|good)|back to you|over to", last, re.I), last

    def test_weak_news_not_used(self, producer, base_url):
        s = self._s(producer, base_url)
        news = [f for f in s["facts"] if f["kind"] in NEWS]
        weak = [f["id"] for f in news if f.get("ranked_by") == "ai" and f.get("rank_score", 100) < 50]
        strong = [f["id"] for f in news if f["id"] not in weak]
        used = set(s["included_fact_ids"])
        print("weak:", weak, "strong:", strong, "used news:", [i for i in used if i in weak + strong])
        assert not (used & set(weak)), used & set(weak)
        _put("weak", weak)
        t = s["original_text"]
        if not (used & set(strong)):
            assert "And in the news." not in t
            assert any("news" in n.lower() for n in s["producer_notes"]), s["producer_notes"]
        else:
            assert "And in the news." in t

    def test_options_saved(self, producer, base_url):
        s = self._s(producer, base_url)
        assert s["options"]["incoming_host"] == "Tina"
        assert s["options"]["attribution"] is False


# ---- Rewrite with a low-score news fact ticked ----
class TestRewrite:
    def test_rewrite_weak(self, producer, base_url):
        sid, weak = _st().get("en"), _st().get("weak") or []
        if not sid:
            pytest.skip("no EN script")
        s = producer.get(f"{base_url}/api/scripts/{sid}").json()
        if not weak:
            pytest.skip("no AI-scored <50 news fact in this slot to tick")
        pick = list(dict.fromkeys([i for i in s["included_fact_ids"] if not i.startswith("N")][:3] + [weak[0]]))
        if weak[0] not in pick:
            pick.append(weak[0])
        r = producer.post(f"{base_url}/api/scripts/{sid}/rewrite", json={"fact_ids": pick})
        assert r.status_code == 202, r.text
        j = _wait(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        s2 = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        print("\nREWRITE picked", pick, "\n", s2["original_text"], "\nINCLUDED", s2["included_fact_ids"], s2["producer_notes"])
        assert weak[0] in s2["included_fact_ids"], s2["included_fact_ids"]
        assert s2["original_text"].startswith("Thanks, Tina. First, traffic.")
        _no_thanks(s2["original_text"])


# ---- Malayalam ----
class TestML:
    def test_generate_ml(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": "ml", "duration": 60,
                                                             "incoming_host": "Tina", "outgoing_host": "R.J. Reilly",
                                                             "attribution": False})
        assert r.status_code == 202, r.text
        j = _wait(producer, base_url, r.json()["id"])
        assert j["status"] == "succeeded", j
        s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        t = s["original_text"].strip()
        print("\nML:\n", t, "\nNOTES", s["producer_notes"])
        assert t.startswith("Thanks, Tina."), t[:60]
        _no_thanks(t)
        assert not re.search(r"നന്ദി|Reilly|റെയ്‌ലി|റൈലി", t), t[-150:]
        weak = {f["id"] for f in s["facts"] if f["kind"] in NEWS and f.get("ranked_by") == "ai" and f.get("rank_score", 100) < 50}
        assert not (weak & set(s["included_fact_ids"]))


class TestZZCleanup:
    def test_cleanup(self):
        st = _st()
        for jid in st.get("jobs", []):
            for sid in (_db.generation_jobs.find_one({"id": jid}) or {}).get("script_ids", []):
                _track("scripts", sid)
        st = _st()
        ids = st.get("scripts", [])
        print("KEEP_FOR_UI", st.get("en"))
        if os.environ.get("KEEP_EN"):
            ids = [i for i in ids if i != st.get("en")]
        _db.scripts.delete_many({"id": {"$in": ids}})
        _db.generation_jobs.delete_many({"id": {"$in": st.get("jobs", [])}})
        assert _db.scripts.count_documents({"id": {"$in": ids}}) == 0
        print("cleaned", ids, st.get("jobs"))

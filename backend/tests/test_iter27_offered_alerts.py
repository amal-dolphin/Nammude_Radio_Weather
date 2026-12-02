# Iteration 27 retest: _offered news hiding (cap+1), content_targets, live EN DFW/HOU 60+120 + ML DFW 120 alert scaling.
# live EN DFW/HOU 60+120 and ML DFW 120 generations. Run: pytest tests/test_iter27_offered_alerts.py -n 0 -v -s
import asyncio
import json
import os
import re
import sys
import time
import types

import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter27_state.json"
DUMP = "/app/test_reports/iter27_scripts.json"
RUNS = [("en_dfw60", "dallas-fort-worth-tx", "en", 60), ("en_dfw120", "dallas-fort-worth-tx", "en", 120),
        ("en_hou60", "houston-tx", "en", 60), ("en_hou120", "houston-tx", "en", 120), ("ml_dfw120", "dallas-fort-worth-tx", "ml", 120)]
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


# ---- Unit: content_targets ----
class TestUnit:
    @pytest.mark.parametrize("dur,alerts,news", [(15, "1-2", 1), (30, "1-2", 1), (31, "3-4", 2), (60, "3-4", 2), (75, "3-4", 2), (90, "4-5", 2), (105, "4-5", 2),
                                                 (120, "5-6", 3), (150, "5-6", 3)])
    def test_targets(self, dur, alerts, news):
        from script_writer import content_targets
        t = content_targets(dur)
        assert t["alerts_total"] == alerts and t["news_items_max"] == news

    def test_news_note_fires_when_over_max(self, monkeypatch):
        """write_script with a mocked OpenAI response citing 4 local_news facts must append the trim note."""
        import script_writer as sw
        facts = [{"id": f"N{i}", "kind": "local_news", "priority": 3, "area": "Dallas", "text": f"Story {i}.",
                  "provider": "x", "retrieved_at": "now"} for i in range(1, 5)]
        out = {"headline": "h", "script": "Thanks, Tina. And in the news. " + "word " * 150, "language": "en",
               "estimated_seconds": 60, "included_fact_ids": ["N1", "N2", "N3", "N4"], "producer_notes": [],
               "source_timestamps": []}

        class FakeResp:
            status, id, output = "completed", "r1", []
            output_text = json.dumps(out)

        class FakeClient:
            def __init__(self, **kw):
                self.responses = types.SimpleNamespace(create=self._create)

            async def _create(self, **kw):
                return FakeResp()

            async def close(self):
                pass

        monkeypatch.setattr(sw.openai, "AsyncOpenAI", FakeClient)
        monkeypatch.setattr(sw, "env", lambda k: "x")
        res = asyncio.run(sw.write_script(dma={"name": "Dallas"}, areas=[], language="en", duration=60, slot_local="",
                                          timezone_name="", facts=facts, provider_notes=[]))
        assert any("Uses 4 news items" in n and "at most 2" in n for n in res["producer_notes"]), res["producer_notes"]

    def test_news_note_absent_at_or_below_max(self, monkeypatch):
        """Same mock citing 2 local_news + 1 local_event facts at 120s: no trim note (3 <= 3)."""
        import script_writer as sw
        facts = [{"id": "N1", "kind": "local_news", "priority": 3, "area": "Dallas", "text": "S1.", "provider": "x", "retrieved_at": "now"},
                 {"id": "N2", "kind": "local_news", "priority": 3, "area": "Dallas", "text": "S2.", "provider": "x", "retrieved_at": "now"},
                 {"id": "E1", "kind": "local_event", "priority": 4, "area": "Dallas", "text": "E.", "provider": "x", "retrieved_at": "now"}]
        out = {"headline": "h", "script": "word " * 290, "language": "en", "estimated_seconds": 120,
               "included_fact_ids": ["N1", "N2", "E1"], "producer_notes": [], "source_timestamps": []}

        class FakeResp:
            status, id, output = "completed", "r1", []
            output_text = json.dumps(out)

        class FakeClient:
            def __init__(self, **kw):
                self.responses = types.SimpleNamespace(create=self._create)

            async def _create(self, **kw):
                return FakeResp()

            async def close(self):
                pass

        monkeypatch.setattr(sw.openai, "AsyncOpenAI", FakeClient)
        monkeypatch.setattr(sw, "env", lambda k: "x")
        res = asyncio.run(sw.write_script(dma={"name": "Dallas"}, areas=[], language="en", duration=120, slot_local="",
                                          timezone_name="", facts=facts, provider_notes=[]))
        assert not any("news items" in n for n in res["producer_notes"]), res["producer_notes"]


# ---- Unit: _offered hides lower-ranked news beyond news_items_max+1 ----
def _mkfacts():
    fs = [{"id": f"T{i}", "kind": "traffic_flow", "rank": i, "priority": 1} for i in range(1, 4)]
    fs += [{"id": f"N{i}", "kind": "local_news" if i % 2 else "local_event", "rank": 10 + (7 - i)} for i in range(1, 7)]
    fs.append({"id": "NX", "kind": "local_news"})  # no rank -> last
    fs.append({"id": "W1", "kind": "weather_alert", "rank": 5})
    return fs


class TestOffered:
    @pytest.mark.parametrize("dur,n", [(15, 2), (30, 2), (60, 3), (90, 3), (105, 3), (120, 4), (150, 4)])
    def test_cap_plus_one(self, dur, n):
        from script_writer import _offered
        out = _offered(_mkfacts(), dur, None)
        news = [f["id"] for f in out if f["kind"] in NEWS]
        assert len(news) == n, news
        # highest-ranked (lowest rank number) kept: N6 rank 11, N5 12, N4 13, N3 14
        assert news == [x for x in ["N1", "N2", "N3", "N4", "N5", "N6"] if x in news]  # original order preserved
        assert set(news) == set(["N6", "N5", "N4", "N3"][:n])
        assert {"T1", "T2", "T3", "W1"} <= {f["id"] for f in out}

    def test_must_include_shows_all(self):
        from script_writer import _offered
        out = _offered(_mkfacts(), 60, ["N1"])
        assert len([f for f in out if f["kind"] in NEWS]) == 7

    def test_weak_news_still_filtered(self):
        from script_writer import _offered
        fs = _mkfacts()
        fs[3]["ranked_by"], fs[3]["rank_score"] = "ai", 10  # N1 weak
        out = _offered(fs, 150, ["N2"])
        assert "N1" not in {f["id"] for f in out}

    def test_payload_uses_offered(self, monkeypatch):
        import script_writer as sw
        seen = {}
        facts = [dict(f, priority=3, area="Dallas", text="x", provider="p", retrieved_at="now") for f in _mkfacts()]
        out = {"headline": "h", "script": "word " * 140, "language": "en", "estimated_seconds": 60,
               "included_fact_ids": ["T1"], "producer_notes": [], "source_timestamps": []}

        class FakeResp:
            status, id, output = "completed", "r1", []
            output_text = json.dumps(out)

        class FakeClient:
            def __init__(self, **kw):
                self.responses = types.SimpleNamespace(create=self._create)

            async def _create(self, **kw):
                seen["payload"] = json.loads(kw["input"][1]["content"])
                return FakeResp()

            async def close(self):
                pass

        monkeypatch.setattr(sw.openai, "AsyncOpenAI", FakeClient)
        monkeypatch.setattr(sw, "env", lambda k: "x")
        asyncio.run(sw.write_script(dma={"name": "Dallas"}, areas=[], language="en", duration=60, slot_local="",
                                    timezone_name="", facts=facts, provider_notes=[]))
        ids = [f["id"] for f in seen["payload"]["facts"]]
        assert len([i for i in ids if i.startswith("N")]) == 3 and "NX" not in ids and "N1" not in ids, ids


# ---- Generations ----
class TestGenerate:
    def test_generate_all(self, producer, base_url):
        jobs = {}
        for key, dma, lang, dur in RUNS:
            r = producer.post(f"{base_url}/api/generate", json={"dma_id": dma, "language": lang, "duration": dur,
                                                                 "incoming_host": "Tina", "attribution": False})
            assert r.status_code == 202, r.text
            jobs[key] = r.json()["id"]
        _put("jobs", list(jobs.values()))
        end, done = time.time() + 600, {}
        while time.time() < end and len(done) < len(jobs):
            for key, jid in jobs.items():
                if key not in done:
                    j = producer.get(f"{base_url}/api/jobs/{jid}").json()
                    if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
                        done[key] = j
            time.sleep(5)
        dump = {}
        for key, j in done.items():
            if j.get("script_ids"):
                s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
                _put(key, s["id"])
                inc = s["included_fact_ids"]
                dump[key] = {"status": j["status"], "text": s["original_text"], "notes": s["producer_notes"],
                             "included": inc, "est": s.get("estimated_seconds"),
                             "facts": {f["id"]: [f["kind"], f.get("priority"), f.get("rank"), f["text"]] for f in s["facts"] if f["id"] in inc},
                             "unused_alerts": {f["id"]: [f["kind"], f.get("priority"), f.get("area"), f["text"]] for f in s["facts"] if f["id"] not in inc and f["kind"] not in NEWS},
                             "available_kinds": sorted({f["kind"] for f in s["facts"]}),
                             "n_available": len(s["facts"])}
                print(f"\n==== {key} ({j['status']}) ====\n{s['original_text']}\nINC {inc}\nNOTES {s['producer_notes']}")
            else:
                print(key, j)
        json.dump(dump, open(DUMP, "w"), ensure_ascii=False, indent=1)
        assert all(done.get(k, {}).get("status") == "succeeded" for k in jobs), {k: v.get("status") for k, v in done.items()}


def _script(producer, base_url, key):
    sid = _st().get(key)
    if not sid:
        pytest.skip(f"no {key}")
    return producer.get(f"{base_url}/api/scripts/{sid}").json()


def _kinds(s):
    k = {f["id"]: f["kind"] for f in s["facts"]}
    return [k.get(i, "?") for i in s["included_fact_ids"]]


@pytest.mark.parametrize("key", [r[0] for r in RUNS])
class TestCounts:
    def test_news_max3(self, producer, base_url, key):
        s = _script(producer, base_url, key)
        n = sum(k in NEWS for k in _kinds(s))
        print(key, "news", n, _kinds(s))
        dur = int(re.search(r"(\d+)$", key).group(1))
        assert n <= (2 if dur <= 105 else 3), f"{key}: {n} news items"

    def test_no_repeated_ids(self, producer, base_url, key):
        s = _script(producer, base_url, key)
        assert len(s["included_fact_ids"]) == len(set(s["included_fact_ids"]))

    def test_numbers_grounded(self, producer, base_url, key):
        s = _script(producer, base_url, key)
        cited = " ".join(f["text"] for f in s["facts"] if f["id"] in s["included_fact_ids"]).lower()
        t = s["original_text"]
        for m in re.findall(r"(\d+)\s*(?:-\s*)?(?:minute|മിനിറ്റ്|min\b)", t, re.I):
            assert re.search(rf"\b{m}\s*(?:-\s*)?(?:minute|min)", cited), f"delay {m} min not in cited facts"
        for m in re.findall(r"\b(\d{1,2}(?::\d{2})?)\s*(?:AM|PM|a\.m\.|p\.m\.)", t, re.I):
            h = m.split(":")[0]
            assert re.search(rf"\b{h}(?::\d\d)?\s*(?:am|pm|a\.m\.|p\.m\.)|T{int(h):02d}|\b{int(h)+12}:\d\d", cited), \
                f"time {m} not in cited facts"


@pytest.mark.parametrize("dma", ["dfw", "hou"])
def test_alert_scaling(producer, base_url, dma):
    a = _script(producer, base_url, f"en_{dma}60")
    b = _script(producer, base_url, f"en_{dma}120")
    na = sum(k not in NEWS for k in _kinds(a))
    nb = sum(k not in NEWS for k in _kinds(b))
    print(dma, "non-news fact ids 60s:", na, "120s:", nb, "| words", len(a["original_text"].split()), len(b["original_text"].split()))
    assert nb >= na
    assert sum(k in NEWS for k in _kinds(b)) <= 3


class TestZZCleanup:
    def test_cleanup(self):
        st = _st()
        jobs = st.get("jobs", [])
        ids = [st[k] for k in [r[0] for r in RUNS] if k in st]
        for jid in jobs:
            ids += (_db.generation_jobs.find_one({"id": jid}) or {}).get("script_ids", [])
        _db.scripts.delete_many({"id": {"$in": ids}})
        _db.generation_jobs.delete_many({"id": {"$in": jobs}})
        assert _db.scripts.count_documents({"id": {"$in": ids}}) == 0

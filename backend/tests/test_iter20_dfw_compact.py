# Iteration 20: DFW compact traffic (area-by-area, no closure list), compact weather, news, hosts Tina / R.J. Reilly;
# audio pace/level/fillers on an approved TEST_ copy (1 ElevenLabs clip, solo female); ML compact structure.
# Spends 2 OpenAI generations (EN 60s + ML 60s) + 1 whisper transcription. Run: pytest tests/test_iter20_dfw_compact.py -n 0 -v -s
import json
import os
import re
import sys
import time

import gridfs
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
sys.path.insert(0, "/app/backend/tests")
load_dotenv("/app/backend/.env")
from audio_loudness import SR, dbfs, decode  # noqa: E402

_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DMA = "dallas-fort-worth-tx"
STATE = "/tmp/iter20_state.json"
COPY = "TEST_iter20_dfw_solo"
CLIP = "/tmp/a/TEST_iter20.mp3"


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


def _wait(client, base_url, job_id, timeout=240):
    end, j = time.time() + timeout, {}
    while time.time() < end:
        j = client.get(f"{base_url}/api/jobs/{job_id}").json()
        for sid in j.get("script_ids", []):
            _track("scripts", sid)
        if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
            return j
        time.sleep(4)
    return j


def _sections(t):
    w, n = t.find("Now, your weather"), t.find("And in the news")
    return t[:w], t[w:n] if n > 0 else t[w:], t[n:] if n > 0 else ""


def _script(client, base_url, key):
    jid = _st().get(key)
    if not jid:
        pytest.skip("job not started")
    j = _wait(client, base_url, jid)
    assert j["status"] == "succeeded", j.get("errors")
    s = client.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
    print("\n-----", key, s["language"], s["options"], "\n", s["original_text"], "\nNOTES", s["producer_notes"])
    return s


# ---- start both generations up front (2 OpenAI calls) ----
class TestStart:
    def test_start(self, producer, base_url):
        for key, lang in (("job_en", "en"), ("job_ml", "ml")):
            r = producer.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": lang, "duration": 60,
                                                                 "incoming_host": "Tina", "outgoing_host": "R.J. Reilly",
                                                                 "attribution": False})
            assert r.status_code == 202, r.text
            _track("jobs", r.json()["id"])
            _put(key, r.json()["id"])


# ---- EN script: compact traffic, compact weather, news, closing ----
class TestEnglish:
    def test_structure(self, producer, base_url):
        s = _script(producer, base_url, "job_en")
        _put("script_en", s["id"])
        t = s["original_text"]
        assert t.startswith("Thanks, Tina. First, traffic."), t[:60]
        assert t.rstrip().endswith("Thank you, R.J. Reilly."), t[-60:]
        assert "Now, your weather." in t
        tr, we, nw = _sections(t)
        assert t.index("Now, your weather") < (t.index("And in the news") if nw else len(t))
        sent = [x for x in re.split(r"(?<=[.!?])\s+", tr.strip()) if x][2:]  # drop "Thanks, Tina." "First, traffic."
        areas = re.findall(r"\b(?:In|Up north in|Out west in|Over in|Down south in|In the)\s+([A-Z][\w\- ]+?)(?: area)?,", tr)
        print("traffic sentences:", len(sent), "areas:", areas)
        assert 1 <= len(areas) <= 3, areas
        assert len(sent) <= 7, sent
        assert len(re.findall(r"closure|closed", tr, re.I)) <= 3, tr
        # ramps/frontage only allowed as part of the main-road sentence, never their own item
        solo = [x for x in sent if re.search(r"ramp|frontage", x, re.I) and not re.search(r"\b(?:I|US|SH)-\d+", x)]
        assert not solo, solo
        wsent = [x for x in re.split(r"(?<=[.!?])\s+", we.strip()) if x]
        print("weather sentences:", len(wsent))
        assert len(wsent) <= 6, wsent
        cities = len(set(re.findall(r"\b(Dallas|Fort Worth|Plano|Frisco|Arlington|Denton|Irving)\b", we.replace("Dallas-Fort Worth", ""))))
        assert "Across Dallas-Fort Worth" in we or cities <= 2, we
        if any(f["kind"] in ("local_news", "local_event") for f in s["facts"]):
            assert nw.startswith("And in the news."), nw[:40]

    def test_facts_not_copied_from_example(self, producer, base_url):
        s = producer.get(f"{base_url}/api/scripts/{_st()['script_en']}").json()
        t = s["original_text"].lower()
        facts = " ".join(f["text"].lower() for f in s["facts"])
        used = " ".join(f["text"].lower() for f in s["facts"] if f["id"] in s["included_fact_ids"])
        for phrase in ("two lanes blocked", "15-minute delay", "54 degrees", "thanksgiving", "at&t stadium", "cowboys",
                       "dallas north tollway", "grab a jacket", "two hours before"):
            if phrase in t:
                assert phrase.split()[0] in facts or phrase in facts, f"copied from example: {phrase}"
        # every traffic road mentioned must appear in an included fact
        tr = _sections(s["original_text"])[0]
        roads = set(re.findall(r"\b(?:I|US|SH|TX|Loop|Spur)-\d+[A-Z]?(?:-BR)?\b", tr))
        print("traffic roads:", roads)
        for r_ in roads:
            assert r_.lower() in used, f"{r_} not in included facts"
        if "moving normally" in tr.lower():
            assert any(f["kind"] == "traffic_flow" and f["id"] in s["included_fact_ids"] for f in s["facts"])


# ---- Audio: TEST_ approved copy, solo female, pace / level / fillers / settings ----
class TestAudio:
    def test_settings_and_chunks(self):
        from audio import CHUNK_CHARS, _voice_settings, chunk_text
        v = _voice_settings("eleven_multilingual_v2")
        assert (v.stability, v.style, v.speed) == (0.42, 0.3, 1.0)
        assert CHUNK_CHARS == 450
        s = _db.scripts.find_one({"id": _st().get("script_en")}) or {}
        for c, _ in chunk_text(s.get("original_text", "x. " * 400)):
            assert len(c) <= CHUNK_CHARS or "." not in c[:-1], len(c)

    def test_generate_clip(self, producer, base_url):
        sid = _st().get("script_en")
        if not sid:
            pytest.skip("no EN script")
        doc = _db.scripts.find_one({"id": sid}, {"_id": 0})
        doc.update({"id": COPY, "status": "approved", "dma_name": "TEST_ " + doc.get("dma_name", ""), "audio": None})
        _db.scripts.delete_one({"id": COPY})
        _db.scripts.insert_one(doc)
        r = producer.post(f"{base_url}/api/scripts/{COPY}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        for _ in range(100):
            time.sleep(3)
            a = _db.scripts.find_one({"id": COPY})["audio"]
            if a["status"] != "generating":
                break
        assert a["status"] == "ready", a
        u = producer.get(f"{base_url}/api/scripts/{COPY}/audio-url", params={"download": "true"}).json()
        resp = requests.get(u["url"], timeout=60)
        assert resp.status_code == 200
        os.makedirs("/tmp/a", exist_ok=True)
        open(CLIP, "wb").write(resp.content)

    def _clip(self):
        if not os.path.exists(CLIP):
            pytest.skip("no clip")
        a = _db.scripts.find_one({"id": COPY})["audio"]
        return decode(CLIP), a

    def test_pace(self):
        s, a = self._clip()
        dur, words = len(s) / SR, len(a["spoken_text"].split())
        wpm = words / dur * 60
        print(f"dur={dur:.1f}s words={words} wpm={wpm:.0f} note={a.get('duration_note')}")
        assert 140 <= wpm <= 165, wpm

    def test_level(self):
        s, _ = self._clip()
        n, v = SR * 3, []
        for i in range(0, len(s), n):
            w = s[i:i + n]
            vv = [x for x in w if abs(x) > 300]
            if len(vv) / max(len(w), 1) > 0.3:
                v.append(round(dbfs(vv), 1))
        print("voiced 3s windows:", v, "spread", round(max(v) - min(v), 1))
        assert max(v) - min(v) <= 6, v

    def test_no_fillers(self):
        s, a = self._clip()
        assert not re.search(r"\b(um+|uh+|erm)\b", a["spoken_text"], re.I)
        import openai
        tr = openai.OpenAI(api_key=os.environ["OPENAI_API_KEY"]).audio.transcriptions.create(
            model="whisper-1", file=open(CLIP, "rb"),
            prompt="Umm, let me think like, hmm... Okay, here's what I'm, like, thinking. Uh, so.")
        print("TRANSCRIPT:", tr.text)
        fillers = re.findall(r"\b(um+|uh+|erm|hmm+)\b", tr.text, re.I)
        assert not fillers, fillers


# ---- ML compact structure ----
class TestMalayalam:
    def test_ml_structure(self, producer, base_url):
        s = _script(producer, base_url, "job_ml")
        t = s["original_text"]
        assert t.startswith("Thanks, Tina."), t[:60]
        assert t.rstrip().endswith("Thank you, R.J. Reilly."), t[-60:]
        assert "weather" in t.lower() and "news" in t.lower()
        paras = [p for p in t.split("\n\n") if p.strip()]
        tr = paras[0]
        print("ML paragraphs:", len(paras), "traffic chars:", len(tr))
        assert len(re.findall(r"closure|closed", tr, re.I)) <= 3, tr
        assert len(re.findall(r"ramp", tr, re.I)) <= 1
        assert len(re.findall(r"(?:Dallas|Fort Worth|Plano|Frisco|Arlington|Denton|Irving|Garland)", tr)) <= 6


class TestZZCleanup:
    def test_cleanup(self):
        st = _st()
        for jid in st.get("jobs", []):
            for sid in (_db.generation_jobs.find_one({"id": jid}) or {}).get("script_ids", []):
                _track("scripts", sid)
        st = _st()
        ids = st.get("scripts", []) + [COPY]
        fs = gridfs.GridFSBucket(_db, bucket_name="audio")
        for f in _db["audio.files"].find({"metadata.script_id": {"$in": ids}}, {"_id": 1}):
            fs.delete(f["_id"])
        _db.scripts.delete_many({"id": {"$in": ids}})
        _db.generation_jobs.delete_many({"id": {"$in": st.get("jobs", [])}})
        assert _db.scripts.count_documents({"id": {"$in": ids}}) == 0
        assert _db["audio.files"].count_documents({"metadata.script_id": {"$in": ids}}) == 0
        print("cleaned", ids, st.get("jobs"))

# Iteration 21: tone-aware chunking (chunk_text -> (text, pause, tone)), per-tone voice settings, fixed opening/transitions,
# no labels/outlets on air, audio pace/level/no-labels-spoken on an approved TEST_ copy (1 ElevenLabs clip, female solo).
# Spends 1 OpenAI generation (EN 60s DFW) + 1 ElevenLabs clip + 1 transcription. Run: pytest tests/test_iter21_tone_opening.py -n 0 -v -s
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
STATE = "/tmp/iter21_state.json"
COPY = "TEST_iter21_dfw_solo"
CLIP = "/tmp/a/TEST_iter21.mp3"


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


SAMPLE = ("Thanks, Tina. First, traffic. In Dallas, a crash on I-35E southbound has two lanes blocked. "
          "In Fort Worth, construction is slowing things down on I-30.\n\n"
          "Now, your weather. Across Dallas-Fort Worth, it's 58 degrees and cloudy. "
          "A flood watch is in effect for Tarrant County until Friday morning.\n\n"
          "And in the news. The annual Parade Lights festival returns to downtown Fort Worth on Saturday night. "
          "Two people died and one was injured in a shooting in Garland on Tuesday night. "
          "Officials recommend arriving at least two hours before your flight at DFW Airport. "
          "Thank you, R.J. Reilly.")


# ---- Unit: chunk_text tones / merge / _voice_settings ----
class TestUnit:
    def test_chunk_tones(self):
        from audio import chunk_text
        ch = chunk_text(SAMPLE)
        for c in ch:
            print(c)
        assert all(len(c) == 3 for c in ch)
        texts = [c[0] for c in ch]
        assert not any(t.strip() in ("Thanks, Tina.", "First, traffic.") for t in texts)
        first = ch[0]
        assert first[0].startswith("Thanks, Tina. First, traffic.") and first[2] == "alert", first

        def tone_of(sub):
            return next(c[2] for c in ch if sub in c[0])
        assert tone_of("I-35E southbound") == "alert"
        assert tone_of("flood watch") == "concerned"
        assert tone_of("58 degrees") == "friendly"
        assert tone_of("Parade Lights") == "lively"
        assert tone_of("shooting in Garland") == "calm"
        assert tone_of("Officials recommend arriving") == "reassuring"
        assert all(c[1] > 0 for c in ch)

    def test_short_chunks_merge(self):
        from audio import chunk_text
        ch = chunk_text(SAMPLE)
        for t, _, _ in ch[:-1]:
            assert len(t) >= 40, t

    def test_sentence_tone_direct(self):
        from audio import sentence_tone
        assert sentence_tone("Two people were killed in a crash.", "news") == "calm"
        assert sentence_tone("A tornado warning is in effect.", "weather") == "concerned"
        assert sentence_tone("A winter weather advisory starts tonight.", "weather") == "concerned"
        assert sentence_tone("It is sunny and 70.", "weather") == "friendly"
        assert sentence_tone("The State Fair kicks off Friday.", "news") == "lively"
        assert sentence_tone("The city council meets Monday.", "news") == "friendly"
        assert sentence_tone("I-30 is closed eastbound.", "traffic") == "alert"

    def test_voice_settings(self):
        from audio import _voice_settings
        c = _voice_settings("eleven_multilingual_v2", "calm")
        assert (c.stability, c.style, c.speed) == (0.65, 0.05, 0.96)
        lv = _voice_settings("eleven_multilingual_v2", "lively")
        assert (lv.stability, lv.style, lv.speed) == (0.42, 0.38, 1.02)
        d = _voice_settings("eleven_multilingual_v2", "nonsense")
        assert (d.stability, d.style, d.speed) == (0.48, 0.28, 1.0)
        v3a, v3b = _voice_settings("eleven_v3", "calm"), _voice_settings("eleven_v3", "lively")
        assert v3a.stability == v3b.stability == 0.5 and v3a.style == v3b.style


# ---- EN script: opening, transitions, closing, no labels/outlets ----
class TestScript:
    def test_generate_en(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": DMA, "language": "en", "duration": 60,
                                                             "incoming_host": "Tina", "outgoing_host": "R.J. Reilly",
                                                             "attribution": False})
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        _track("jobs", jid)
        end, j = time.time() + 240, {}
        while time.time() < end:
            j = producer.get(f"{base_url}/api/jobs/{jid}").json()
            for sid in j.get("script_ids", []):
                _track("scripts", sid)
            if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
                break
            time.sleep(4)
        assert j["status"] == "succeeded", j
        s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        _put("script_en", s["id"])
        print("\n", s["original_text"], "\nNOTES", s["producer_notes"], "\nEST", s["estimated_seconds"])

    def _s(self, producer, base_url):
        sid = _st().get("script_en")
        if not sid:
            pytest.skip("no script")
        return producer.get(f"{base_url}/api/scripts/{sid}").json()

    def test_opening_and_closing(self, producer, base_url):
        t = self._s(producer, base_url)["original_text"]
        assert t.startswith("Thanks, Tina. First, traffic."), t[:60]
        after = t[len("Thanks, Tina. First, traffic."):].lstrip()
        assert not re.match(r"(Well|So|Okay|Alright|Here's|Let's)\b", after), after[:40]
        assert t.rstrip().endswith("Thank you, R.J. Reilly."), t[-60:]
        assert "Now, your weather." in t
        assert "And in the news." in t
        assert t.index("First, traffic.") < t.index("Now, your weather.") < t.index("And in the news.")

    def test_no_fillers_labels_outlets(self, producer, base_url):
        s = self._s(producer, base_url)
        t = s["original_text"]
        for pat in (r"\bWell,", r"\bSo,", r"Here's what's happening", r"Let's take a look", r"\[", r"\]", r"\(",
                    r"\b(calm|lively|reassuring|concerned|cheerful|excited)\s*[:)\]]", r"^(Traffic|Weather|News)\s*:",
                    r"\bTone\b", r"\bfact\s*[A-Z]?\d", r"according to", r"https?://"):
            assert not re.search(pat, t, re.I | re.M), pat
        outlets = {m.group(1) for f in s["facts"] for m in [re.search(r"\(([^)]+)\)", f["provider"])] if m}
        named = [o for o in outlets if o.lower() in t.lower() and len(o) > 3 and o.lower() not in ("dallas", "fort worth")]
        print("outlets in facts:", outlets, "named:", named)
        assert not named, named


# ---- Audio: approved TEST_ copy, female solo ----
class TestAudio:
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
        a = {}
        for _ in range(100):
            time.sleep(3)
            a = _db.scripts.find_one({"id": COPY})["audio"]
            if a["status"] != "generating":
                break
        assert a["status"] == "ready", a
        u = producer.get(f"{base_url}/api/scripts/{COPY}/audio-url", params={"download": "true"}).json()
        resp = requests.get(u["url"], timeout=60)
        assert resp.status_code == 200 and resp.content[:3] in (b"ID3", b"\xff\xfb", b"\xff\xf3") or resp.content[0] == 0xFF
        print("download headers:", resp.headers.get("content-type"), resp.headers.get("content-disposition"))
        u2 = producer.get(f"{base_url}/api/scripts/{COPY}/audio-url").json()
        assert requests.get(u2["url"], timeout=60).status_code == 200
        os.makedirs("/tmp/a", exist_ok=True)
        open(CLIP, "wb").write(resp.content)

    def _clip(self):
        if not os.path.exists(CLIP):
            pytest.skip("no clip")
        return decode(CLIP), _db.scripts.find_one({"id": COPY})["audio"]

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

    def test_no_labels_spoken(self):
        s, a = self._clip()
        import openai
        tr = openai.OpenAI(api_key=os.environ["OPENAI_API_KEY"]).audio.transcriptions.create(
            model="gpt-4o-transcribe", file=open(CLIP, "rb"))
        print("SPOKEN_TEXT:", a["spoken_text"])
        print("TRANSCRIPT:", tr.text)
        low = tr.text.lower()
        for lab in ("alert", "friendly", "lively", "calm", "concerned", "reassuring", "tone", "pause", "bracket"):
            if lab not in a["spoken_text"].lower():
                assert not re.search(rf"\b{lab}\b", low), lab
        words = lambda x: set(re.findall(r"[a-z]+", x.lower()))
        extra = words(tr.text) - words(a["spoken_text"])
        print("extra words in transcript:", extra)
        assert len(extra) <= 12, extra
        assert low.startswith("thanks, tina") or low.startswith("thanks tina")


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

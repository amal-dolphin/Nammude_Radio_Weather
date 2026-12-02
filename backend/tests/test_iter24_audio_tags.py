# Iteration 24: ElevenLabs v3 audio tags ([slowly]/[pause]/[softly]/[excited], one per chunk) injected only at render,
# multilingual_v2 = no tags + 'opening' tone + fixed VOICE_SEED; live ML Houston 60s -> approve -> 1 real v3 clip;
# live EN DFW 60s traffic/weather grounding. Spends 2 OpenAI generations + 1 ElevenLabs clip + 1 transcription.
# Run: pytest tests/test_iter24_audio_tags.py -n 0 -v -s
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
from audio_loudness import SR, decode  # noqa: E402

_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter24_state.json"
CLIP = "/tmp/a/TEST_iter24_ml.mp3"
DUMP = "/app/test_reports/iter24_scripts.json"
TAG = re.compile(r"\[(slowly|pause|softly|excited)\]")
ANY_TAG = re.compile(r"\[[^\]]+\]")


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
          "Expect about a 15-minute delay.\n\n"
          "Up north in Plano, the Dallas North Tollway is moving normally.\n\n"
          "Now, your weather. Across Dallas-Fort Worth, it's 58 degrees and cloudy with a south wind at 10 miles per hour.\n\n"
          "And in the news. The annual Parade of Lights festival returns to downtown Fort Worth on Saturday night, "
          "with live music and family fun all evening.\n\n"
          "Two people died and one was injured in a shooting in Garland on Tuesday night. Police are investigating.")


@pytest.fixture
def captured(monkeypatch):
    import audio
    calls = []

    def fake_tts(text, voice_id, model_id, previous_text=None, next_text=None, tone="friendly"):
        calls.append({"text": text, "model": model_id, "tone": tone, "prev": previous_text, "next": next_text,
                      "seed": audio.VOICE_SEED})
        return b"x"

    monkeypatch.setattr(audio, "_tts", fake_tts)
    monkeypatch.setattr(audio, "_decode", lambda mp3: [0] * 10)
    monkeypatch.setattr(audio, "_level", lambda s: __import__("array").array("h", s))
    monkeypatch.setattr(audio, "_encode", lambda pcm: b"mp3")
    return calls


def _segs(text=SAMPLE):
    return [{"role": "rj", "spoken": text}]


# ---- Unit: v3 tag injection ----
class TestUnitV3:
    def test_first_slowly_and_one_tag(self, captured):
        import audio
        audio.render(_segs(), {"rj": "v"}, "eleven_v3")
        for c in captured:
            print(repr(c["text"][:90]), c["tone"])
        assert captured[0]["text"].startswith("[slowly] ") and not captured[0]["text"].startswith("[slowly]  ")
        for c in captured:
            assert len(ANY_TAG.findall(c["text"])) <= 1, c["text"]
            m = ANY_TAG.match(c["text"])
            if m:
                assert TAG.fullmatch(m.group(0)), m.group(0)
            assert len(ANY_TAG.findall(c["text"])) == len(TAG.findall(c["text"]))
            assert not ANY_TAG.search(c["text"][1:].split("] ", 1)[-1]), "tag inside body"

    def test_pause_after_break_softly_excited_tragic(self, captured):
        import audio
        audio.render(_segs(), {"rj": "v"}, "eleven_v3")
        by = {c["text"]: c for c in captured}
        moving = next(t for t in by if "moving normally" in t)
        assert moving.startswith("[softly] "), moving
        weather = next(t for t in by if "your weather" in t)
        assert weather.startswith("[pause] "), weather
        parade = next(t for t in by if "Parade of Lights" in t)
        assert parade.startswith("[excited] "), parade
        tragic = next(t for t in by if "died" in t)
        assert not ANY_TAG.match(tragic) or tragic.startswith("[pause] "), tragic
        assert "[excited]" not in tragic and "[softly]" not in tragic
        crash = next(t for t in by if "crash on I-35E" in t)
        assert crash.startswith("[slowly] ")

    def test_tag_rules_direct(self):
        from audio import audio_tag
        assert audio_tag("anything", "calm", True, True) == "[slowly]"
        assert audio_tag("The festival returns Saturday.", "lively", False, False) == "[excited]"
        assert audio_tag("The festival returns Saturday.", "friendly", False, False) is None
        assert audio_tag("I-30 is moving normally.", "alert", False, False) == "[softly]"
        assert audio_tag("Lanes have cleared after the crash that killed one.", "calm", False, False) is None
        assert audio_tag("A flood watch is in effect; the road has cleared.", "concerned", False, True) == "[pause]"
        assert audio_tag("Construction on I-30 eastbound.", "alert", False, False) is None
        assert audio_tag("Construction on I-30 eastbound.", "alert", False, True) == "[pause]"
        # Malayalam reassure phrase
        assert audio_tag("I-45-ൽ traffic സാധാരണ നിലയിൽ ആണ്.", "alert", False, False) == "[softly]"

    def test_tragic_with_positive_word_no_excited(self, captured):
        import audio
        text = ("Thanks, Tina. First, traffic. I-10 is closed eastbound.\n\n"
                "And in the news. A man was killed at the county fair parade on Sunday night in Katy, officials said.")
        audio.render(_segs(text), {"rj": "v"}, "eleven_v3")
        for c in captured:
            print(repr(c["text"][:100]), c["tone"])
        assert all("[excited]" not in c["text"] for c in captured)

    def test_duo_only_one_slowly(self, captured):
        import audio
        segs = [{"role": "host", "spoken": "Good morning, and welcome. Here's our RJ."}, {"role": "rj", "spoken": SAMPLE}]
        audio.render(segs, {"rj": "v", "host": "h"}, "eleven_v3")
        assert sum(c["text"].startswith("[slowly]") for c in captured) == 1
        assert captured[0]["text"].startswith("[slowly] Good morning")
        # first RJ chunk after host segment (pause 0.8) gets [pause]
        rj_first = next(c for c in captured if "crash on I-35E" in c["text"])
        print("RJ first:", rj_first["text"][:60])
        assert rj_first["text"].startswith("[pause] ")


# ---- Unit: multilingual_v2 (EN) no tags, opening tone, fixed seed ----
class TestUnitV2:
    def test_no_tags_opening_tone(self, captured):
        import audio
        audio.render(_segs(), {"rj": "v"}, "eleven_multilingual_v2")
        assert captured and all(not ANY_TAG.search(c["text"]) for c in captured)
        assert captured[0]["tone"] == "opening"
        assert all(c["tone"] != "opening" for c in captured[1:])
        assert captured[1]["prev"] == captured[0]["text"]  # stitching context untagged

    def test_opening_settings_and_seed(self):
        import audio
        s = audio._voice_settings("eleven_multilingual_v2", "opening")
        assert s.speed == 0.93 and s.stability == 0.6 and s.style == 0.15
        assert audio.VOICE_SEED == 4207

    def test_tts_passes_same_seed(self, monkeypatch):
        import audio
        seen = []

        class FakeTTS:
            def convert(self, **kw):
                seen.append(kw)
                return [b"a"]

        class FakeClient:
            def __init__(self, **kw):
                self.text_to_speech = FakeTTS()

        import elevenlabs.client
        monkeypatch.setattr(elevenlabs.client, "ElevenLabs", FakeClient)
        audio._tts("Hello", "v", "eleven_multilingual_v2", "p", "n", "opening")
        audio._tts("Hello", "v", "eleven_v3", None, None, "calm")
        audio._tts("Hello", "v", "eleven_multilingual_v2", None, None, "lively")
        assert [k["seed"] for k in seen] == [audio.VOICE_SEED] * 3
        assert "previous_text" not in seen[1] and seen[0]["previous_text"] == "p"
        assert seen[0]["voice_settings"].speed == 0.93


# ---- Live: ML Houston 60s + EN DFW 60s scripts ----
class TestGenerate:
    def test_generate(self, producer, base_url):
        runs = {"ml_hou60": ("houston-tx", "ml"), "en_dfw60": ("dallas-fort-worth-tx", "en")}
        jobs = {}
        for key, (dma, lang) in runs.items():
            r = producer.post(f"{base_url}/api/generate", json={"dma_id": dma, "language": lang, "duration": 60,
                                                                 "incoming_host": "Tina", "attribution": False})
            assert r.status_code == 202, r.text
            jobs[key] = r.json()["id"]
            _track("jobs", jobs[key])
        end, done = time.time() + 360, {}
        while time.time() < end and len(done) < len(jobs):
            for key, jid in jobs.items():
                if key in done:
                    continue
                j = producer.get(f"{base_url}/api/jobs/{jid}").json()
                for sid in j.get("script_ids", []):
                    _track("scripts", sid)
                if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
                    done[key] = j
            time.sleep(5)
        dump = {}
        for key, j in done.items():
            if j.get("script_ids"):
                s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
                _put(key, s["id"])
                dump[key] = {"text": s["original_text"], "notes": s["producer_notes"],
                             "facts": {f["id"]: f"[{f['kind']}] {f['text']}" for f in s["facts"] if f["id"] in s["included_fact_ids"]}}
                print(f"\n==== {key} ====\n{s['original_text']}\nNOTES {s['producer_notes']}\nFACTS {json.dumps(dump[key]['facts'], ensure_ascii=False, indent=1)}")
        json.dump(dump, open(DUMP, "w"), ensure_ascii=False, indent=1)
        assert all(done.get(k, {}).get("status") == "succeeded" for k in jobs), {k: v.get("status") for k, v in done.items()}


def _script(producer, base_url, key):
    sid = _st().get(key)
    if not sid:
        pytest.skip(f"no {key}")
    return producer.get(f"{base_url}/api/scripts/{sid}").json()


class TestENScript:
    def test_traffic_grounding(self, producer, base_url):
        s = _script(producer, base_url, "en_dfw60")
        t = s["original_text"]
        cited = " ".join(f["text"] for f in s["facts"] if f["id"] in s["included_fact_ids"]).lower()
        assert not ANY_TAG.search(t), "audio tag in script text"
        for m in re.findall(r"(\d+)[\s-]*minute", t, re.I):
            assert re.search(rf"\b{m}[\s-]*(minute|min)", cited), f"delay {m} min invented"
        if re.search(r"alternate|detour|instead", t, re.I):
            assert re.search(r"alternate|detour", cited), "alternate route invented"
        if re.search(r"moving normally|moving smoothly|moving well", t, re.I):
            assert any(f["kind"] == "traffic_flow" for f in s["facts"] if f["id"] in s["included_fact_ids"])
        traffic = t.split("Now, your weather.")[0]
        for sent in re.split(r"(?<=[.!?])\s+", traffic):
            if re.search(r"\bclosed|closure\b", sent, re.I):
                print("CLOSURE:", sent)
                assert re.search(r"\b(I|US|SH|TX|Loop|FM)-?\s?\d+|Freeway|Tollway|Highway|Road|Street|Boulevard|Parkway|Avenue|Drive", sent), sent
        if re.search(r"\bclosed|closure", traffic, re.I) and not re.search(r"\d+[\s-]*minute", traffic, re.I):
            assert re.search(r"extra (travel )?time|check traffic|leave .*earlier|avoid", traffic, re.I), traffic

    def test_closure_direction_reported(self, producer, base_url):
        """Direction mentioned when the cited closure fact gives one."""
        s = _script(producer, base_url, "en_dfw60")
        t = s["original_text"].lower()
        for f in s["facts"]:
            if f["id"] in s["included_fact_ids"] and f["kind"].startswith("traffic") and re.search(r"closed|closure", f["text"], re.I):
                d = re.search(r"(north|south|east|west)bound|both directions", f["text"], re.I)
                print("FACT:", f["text"])
                if d:
                    assert d.group(0).lower() in t or re.search(r"(north|south|east|west)bound|both directions", t), d.group(0)

    def test_weather_impact_supported(self, producer, base_url):
        s = _script(producer, base_url, "en_dfw60")
        t = s["original_text"]
        cited = " ".join(f["text"] for f in s["facts"] if f["id"] in s["included_fact_ids"]).lower()
        w = t.split("Now, your weather.")[1].split("And in the news.")[0] if "Now, your weather." in t else ""
        for word, need in [("umbrella", r"rain|shower|storm|precip|drizzle|[3-9]\d ?%"), ("fog", r"fog"),
                           ("icy|ice", r"ice|freez|sleet|snow"), ("wet roads", r"rain|shower|storm|drizzle"),
                           ("snow", r"snow"), ("gust", r"gust")]:
            if re.search(word, w, re.I):
                assert re.search(need, cited), f"weather impact '{word}' not supported by facts"


# ---- Live: approve ML script, 1 real v3 clip ----
class TestMLAudio:
    def test_approve_and_generate(self, producer, base_url):
        s = _script(producer, base_url, "ml_hou60")
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/approve")
        assert r.status_code == 200 and r.json()["status"] == "approved", r.text
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        a = {}
        for _ in range(120):
            time.sleep(3)
            a = _db.scripts.find_one({"id": s["id"]})["audio"]
            if a["status"] != "generating":
                break
        print("AUDIO:", {k: v for k, v in a.items() if k != "spoken_text"})
        assert a["status"] == "ready", a
        assert a["model_id"] == "eleven_v3"
        u = producer.get(f"{base_url}/api/scripts/{s['id']}/audio-url", params={"download": "true"}).json()
        resp = requests.get(u["url"], timeout=60)
        assert resp.status_code == 200 and (resp.content[:3] == b"ID3" or resp.content[0] == 0xFF)
        print("download:", resp.headers.get("content-type"), resp.headers.get("content-disposition"), len(resp.content))
        os.makedirs("/tmp/a", exist_ok=True)
        open(CLIP, "wb").write(resp.content)

    def test_duration_and_stored_text(self, producer, base_url):
        s = _script(producer, base_url, "ml_hou60")
        a = _db.scripts.find_one({"id": s["id"]})["audio"]
        if not os.path.exists(CLIP):
            pytest.skip("no clip")
        dur = len(decode(CLIP)) / SR
        print(f"decoded={dur:.1f}s stored={a.get('duration_seconds')} note={a.get('duration_note')}")
        assert not ANY_TAG.search(a["spoken_text"]), "tag stored in spoken_text"
        assert 40 <= dur <= 80, dur

    def test_tags_not_spoken(self, producer, base_url):
        s = _script(producer, base_url, "ml_hou60")
        a = _db.scripts.find_one({"id": s["id"]})["audio"]
        if not os.path.exists(CLIP):
            pytest.skip("no clip")
        import openai
        tr = openai.OpenAI(api_key=os.environ["OPENAI_API_KEY"]).audio.transcriptions.create(
            model="gpt-4o-transcribe", file=open(CLIP, "rb"))
        print("SPOKEN_TEXT:", a["spoken_text"])
        print("TRANSCRIPT:", tr.text)
        low = tr.text.lower()
        for w in ("slowly", "pause", "softly", "excited", "bracket"):
            if w not in a["spoken_text"].lower():
                assert not re.search(rf"\b{w}\b", low), f"tag word '{w}' spoken"
        assert not re.search(r"സ്ലോ|പോസ്|സോഫ്റ്റ്ലി|എക്സൈറ്റഡ്", tr.text), "tag spoken in Malayalam transliteration"


class TestZZCleanup:
    def test_cleanup(self):
        st = _st()
        for jid in st.get("jobs", []):
            for sid in (_db.generation_jobs.find_one({"id": jid}) or {}).get("script_ids", []):
                _track("scripts", sid)
        st = _st()
        ids = st.get("scripts", [])
        fs = gridfs.GridFSBucket(_db, bucket_name="audio")
        for f in _db["audio.files"].find({"metadata.script_id": {"$in": ids}}, {"_id": 1}):
            fs.delete(f["_id"])
        if ids:
            _db.scripts.delete_many({"id": {"$in": ids}})
        if st.get("jobs"):
            _db.generation_jobs.delete_many({"id": {"$in": st["jobs"]}})
        assert _db.scripts.count_documents({"id": {"$in": ids}}) == 0
        assert _db["audio.files"].count_documents({"metadata.script_id": {"$in": ids}}) == 0
        print("cleaned", ids, st.get("jobs"))

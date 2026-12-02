# Iteration 14: natural radio voice - pronunciation guide, cloned-voice consent, approval gate for audio,
# audio duration vs slot, pause breaks in TTS text, Malayalam code-switching in generated scripts.
# Uses a TEST_ DMA copy of dallas-fort-worth-tx so real DMA settings are never changed.
# Created ids saved to /tmp/iter14_state.json; cleanup in test_zz_cleanup (by id only).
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
STATE = "/tmp/iter14_state.json"
SRC_DMA = "dallas-fort-worth-tx"
TEST_DMA = "test-iter14-voice"
EN_SRC = "scr_6c7c613aefe14dd5887e"  # DFW english 60s
CLONED = os.environ["ELEVENLABS_VOICE_ID_EN_FEMALE"]


def _save(key, val):
    try:
        d = json.load(open(STATE))
    except Exception:
        d = {}
    d.setdefault(key, [])
    if val not in d[key]:
        d[key].append(val)
    json.dump(d, open(STATE, "w"))


def _wait_audio(sid, timeout=180):
    end, a = time.time() + timeout, {}
    while time.time() < end:
        a = (_db.scripts.find_one({"id": sid}, {"audio": 1}) or {}).get("audio") or {}
        if a.get("status") in ("ready", "failed"):
            return a
        time.sleep(3)
    return a


def _dma_body(dma, **over):
    keys = ("name", "timezone", "station_name", "coverage_areas", "languages", "station_style", "pronunciation_notes",
            "sign_off", "units", "default_duration", "voices", "news_sources", "pronunciations", "voice_clone_authorized")
    body = {k: copy.deepcopy(dma.get(k)) for k in keys if dma.get(k) is not None}
    body["voices"] = {k: v for k, v in (body.get("voices") or {}).items() if k in ("en_male", "en_female", "ml_male", "ml_female")}
    body["dma_id"] = dma.get("id")
    body.update(over)
    return body


# ---- Unit: pronunciation + pauses in TTS text
class TestSpeechTextUnit:
    def test_apply_pronunciations(self):
        from audio import apply_pronunciations
        rules = [{"term": "I-35E", "say": "Thirty-five East"}, {"term": "LBJ", "say": "L B J"}, {"term": "I-35", "say": "Thirty-five"}]
        out = apply_pronunciations("Heads up on I-35E and i-35 near LBJ Freeway; LBJs stays.", rules)
        assert "Thirty-five East" in out and "Thirty-five near" in out
        assert "L B J Freeway" in out and "LBJs" in out  # whole-word only

    def test_malayalam_suffix_replacement(self):
        from audio import apply_pronunciations
        out = apply_pronunciations("Fort Worth-ൽ high 54 degrees", [{"term": "Fort Worth", "say": "Fort Werth"}])
        assert out.startswith("Fort Werth-ൽ")

    def test_breaks_v2_and_none_v3(self):
        from audio import speech_text
        dma = {"pronunciations": [{"term": "DFW", "say": "D F W"}]}
        txt = "Traffic first on DFW roads.\n\nWeather: cloudy.\n \nNews: event."
        from tts_normalize import normalize  # iter16: speech_text(spoken, model) takes already-normalized text
        txt = normalize(txt, dma["pronunciations"])
        v2 = speech_text(txt, "eleven_multilingual_v2")
        assert v2.count('<break time="0.8s" />') == 2 and "D F W" in v2
        v3 = speech_text(txt, "eleven_v3")
        assert "<break" not in v3 and v3.count("\n\n") == 2


# ---- API: DMA pronunciation guide + consent on a TEST_ DMA
class TestDmaSettings:
    def test_create_test_dma_with_rules(self, admin, base_url):
        src = admin.get(f"{base_url}/api/dmas/{SRC_DMA}").json()
        body = _dma_body(src, dma_id=TEST_DMA, name="TEST_ Iter14 Voice, TX",
                         pronunciations=[{"term": "I-35E", "say": "Thirty-five East"}], voice_clone_authorized=False)
        _save("dmas", TEST_DMA)
        r = admin.post(f"{base_url}/api/dmas", json=body)
        assert r.status_code == 201, r.text
        got = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        assert got["pronunciations"] == [{"term": "I-35E", "say": "Thirty-five East"}]
        assert got["voice_clone_authorized"] is False

    def test_long_term_rejected(self, admin, base_url):
        d = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, pronunciations=[{"term": "x" * 61, "say": "ok"}]))
        assert r.status_code == 422 and r.json()["detail"][0]["loc"][-1] == "term", r.text
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, pronunciations=[{"term": "ok", "say": ""}]))
        assert r.status_code == 422 and r.json()["detail"][0]["loc"][-1] == "say", r.text
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, pronunciations=[{"term": "x" * 60, "say": "ok"}]))
        assert r.status_code == 200, r.text
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d))
        assert r.status_code == 200 and admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()["pronunciations"][0]["term"] == "I-35E"

    def test_producer_cannot_edit_dma(self, producer, admin, base_url):
        d = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        r = producer.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, voice_clone_authorized=True))
        assert r.status_code == 403


# ---- Audio gate + cloned consent + duration + edit/re-approve
class TestAudioFlow:
    sid = "TEST_iter14_en_" + EN_SRC

    def test_setup_copy(self):
        doc = copy.deepcopy(_db.scripts.find_one({"id": EN_SRC}, {"_id": 0}))
        for k in ("audio", "approved_by", "approved_at", "edited_text"):
            doc.pop(k, None)
        doc.update({"id": self.sid, "dma_id": TEST_DMA, "status": "ready_for_review"})
        _db.scripts.delete_one({"id": self.sid})
        _db.scripts.insert_one(doc)
        _save("scripts", self.sid)

    def test_unapproved_409(self, producer, base_url):
        r = producer.post(f"{base_url}/api/scripts/{self.sid}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 409 and "Approve the script first" in r.json()["detail"]
        assert not (_db.scripts.find_one({"id": self.sid}) or {}).get("audio")

    def test_cloned_blocked_without_consent(self, producer, base_url):
        assert producer.post(f"{base_url}/api/scripts/{self.sid}/approve").status_code == 200
        r = producer.post(f"{base_url}/api/scripts/{self.sid}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        a = _wait_audio(self.sid)
        assert a["status"] == "failed"
        assert "cloned voice" in a["error"] and "DMA Settings" in a["error"]
        assert not _db["audio.files"].find_one({"metadata.script_id": self.sid})

    def test_consent_then_ready_with_duration(self, admin, producer, base_url):
        d = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, voice_clone_authorized=True))
        assert r.status_code == 200, r.text
        assert admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()["voice_clone_authorized"] is True
        r = producer.post(f"{base_url}/api/scripts/{self.sid}/audio", json={"reader": "female", "format": "solo"})  # EL clip 1
        assert r.status_code == 202
        a = _wait_audio(self.sid)
        assert a["status"] == "ready", a
        assert a["voice_id"] == CLONED and a["model_id"] == "eleven_multilingual_v2"
        print("duration", a.get("duration_seconds"), a.get("duration_note"))
        assert isinstance(a["duration_seconds"], (int, float)) and a["duration_seconds"] > 10
        target = _db.scripts.find_one({"id": self.sid})["duration"]
        if abs(a["duration_seconds"] - target) > target * 0.2:
            assert a.get("duration_note")
        else:
            assert "duration_note" not in a
        f = _db["audio.files"].find_one({"metadata.script_id": self.sid})
        assert f and abs(f["length"] * 8 / 128000 - a["duration_seconds"]) < 1

    def test_edit_resets_and_regenerate(self, producer, base_url):
        s = producer.get(f"{base_url}/api/scripts/{self.sid}").json()
        text = (s.get("edited_text") or s["original_text"]).strip()
        paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
        r = producer.patch(f"{base_url}/api/scripts/{self.sid}", json={"edited_text": "\n\n".join(paras[:2])})
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["status"] == "ready_for_review" and s["audio"]["outdated"] is True
        assert producer.post(f"{base_url}/api/scripts/{self.sid}/audio", json={"reader": "female", "format": "solo"}).status_code == 409
        assert producer.post(f"{base_url}/api/scripts/{self.sid}/approve").status_code == 200
        r = producer.post(f"{base_url}/api/scripts/{self.sid}/audio", json={"reader": "female", "format": "solo"})  # EL clip 2
        assert r.status_code == 202
        a = _wait_audio(self.sid)
        assert a["status"] == "ready", a
        assert not a.get("outdated")
        print("re-gen duration", a.get("duration_seconds"), a.get("duration_note"))
        assert len(list(_db["audio.files"].find({"metadata.script_id": self.sid}))) == 1


# ---- Generated script style (1 generation, Malayalam DFW 60s)
class TestGeneratedScript:
    def test_ml_code_switch_paragraphs(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": SRC_DMA, "language": "ml", "duration": 60})
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        _save("jobs", jid)
        end, j = time.time() + 240, {}
        while time.time() < end:
            j = producer.get(f"{base_url}/api/jobs/{jid}").json()
            for sid in j.get("script_ids", []):
                _save("scripts", sid)
            if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
                break
            time.sleep(4)
        assert j.get("status") == "succeeded", j
        s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
        text = s["original_text"]
        print("ML SCRIPT:\n" + text + "\nNOTES:", s.get("producer_notes"), "EST", s.get("estimated_seconds"))
        paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
        assert len(paras) >= 2, "sections should be separate paragraphs"
        found = [t for t in ("traffic", "cloudy", "sunny", "high", "low", "degrees", "mph", "closure", "rain", "wind", "news")
                 if t in text.lower()]
        print("code-switched terms:", found)
        assert len(found) >= 3
        assert re.search(r"[A-Za-z0-9]-[\u0D00-\u0D7F]", text), "expected hyphenated Malayalam suffixes"


def test_zz_cleanup(admin, base_url):
    if os.environ.get("KEEP_ITER14"):
        return
    try:
        d = json.load(open(STATE))
    except Exception:
        return
    from gridfs import GridFS
    fs = GridFS(_db, collection="audio")
    for sid in d.get("scripts", []):
        for f in _db["audio.files"].find({"metadata.script_id": sid}, {"_id": 1}):
            fs.delete(f["_id"])
        _db.scripts.delete_one({"id": sid})
    for jid in d.get("jobs", []):
        _db.generation_jobs.delete_one({"id": jid})
    for did in d.get("dmas", []):
        admin.delete(f"{base_url}/api/dmas/{did}")
        assert _db.dmas.find_one({"id": did}) is None

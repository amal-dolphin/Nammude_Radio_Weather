# Iteration 16: pronunciation-ready TTS text (tts_normalize.normalize / warnings), GET /scripts/{id}/audio-text,
# DMA pronunciation guide affecting spoken text, audio generation storing spoken_text + warnings (1 ElevenLabs clip).
# Uses a TEST_ DMA copy of cleveland-akron-canton-oh and a TEST_ script copy; cleanup in test_zz_cleanup by id only.
import copy
import os
import sys
import time

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC_DMA = "cleveland-akron-canton-oh"
TEST_DMA = "test-iter16-tts"
SRC_SCRIPT = "scr_80338f0fc1894696a7f7"  # Cleveland ML approved
SID = "TEST_iter16_" + SRC_SCRIPT
SHORT_TEXT = ("Cleveland ഭാഗത്ത് I-480-ൽ closure ഉണ്ട്. US-6, OH-254 ഭാഗത്ത് 2 lanes മാത്രം. "
              "rain chance 59%, 11 PM വരെ. 15–25 knots കാറ്റ്. WKYC റിപ്പോർട്ട്.")

from tts_normalize import normalize, warnings  # noqa: E402


def toks(s):
    return [w["token"] for w in warnings(s)]


# ---- Unit: normalize
class TestNormalizeUnit:
    @pytest.mark.parametrize("src,exp", [
        ("59%", "fifty-nine percent"), ("15–25 knots", "fifteen to twenty-five knots"), ("3–6 feet", "three to six feet"),
        ("2 lanes", "two lanes"), ("11 PM", "eleven P.M."), ("I-480", "Interstate four-eighty"),
        ("US-6", "U.S. Route six"), ("OH-254", "Ohio Route two-fifty-four"), ("Lorain BLVD", "Lorain Boulevard"),
        ("SH-114", "State Highway one-fourteen"), ("FM-1960", "Farm to Market nineteen-sixty"),
        ("Loop 610", "Loop six-ten"), ("Beltway 8", "Beltway eight"), ("$5", "five dollars"),
        ("1,200", "one thousand two hundred"), ("0.5 inches", "zero point five inches"),
        ("Nov 22, 2026", "November twenty-second, twenty twenty-six"), ("3:05 a.m.", "three oh five A.M."),
        ("44-ാമത് വാർഷികം", "forty-fourth വാർഷികം"), ("Dallas-ൽ 56 degrees", "Dallas-ൽ fifty-six degrees"),
        ("High 72°F", "High seventy-two degrees"), ("Low 20°C", "Low twenty degrees Celsius"),
    ])
    def test_examples(self, src, exp):
        assert normalize(src) == exp

    def test_exit_122(self):
        out = normalize("exit 122")
        print(out)
        assert out.replace("-", " ") == "exit one twenty two"

    def test_glossary_first_not_double(self):
        g = [{"term": "WKYC", "say": "W K Y C"}, {"term": "I-480", "say": "Eye four eighty"}]
        assert normalize("WKYC on I-480", g) == "W K Y C on Eye four eighty"

    # Known gaps found in iteration 16 (expected to fail until fixed)
    @pytest.mark.parametrize("src,exp", [
        ("High near 59° today.", "High near fifty-nine degrees today."),
        ("high of 59°.", "high of fifty-nine degrees."),
        ("chance 60-70%", "chance sixty to seventy percent"),
        ("highs 25-30°", "highs twenty-five to thirty degrees"),
        ("at 9:00", "at nine o'clock"),
    ])
    def test_known_gaps(self, src, exp):
        assert normalize(src) == exp


# ---- Unit: warnings
class TestWarningsUnit:
    def test_flags(self):
        t = toks("59 % and 40 ° on Main St near Elm Rd per WKYC")
        for x in ("%", "°", "59", "40", "St", "Rd", "WKYC"):
            assert x in t, (x, t)

    def test_safe_caps(self):
        assert toks("U.S. Route six at eleven P.M. and seven A.M. says the NWS") == []


# ---- API
def _dma_body(dma, **over):
    keys = ("name", "timezone", "station_name", "coverage_areas", "languages", "station_style", "pronunciation_notes",
            "sign_off", "units", "default_duration", "voices", "news_sources", "pronunciations", "voice_clone_authorized")
    body = {k: copy.deepcopy(dma.get(k)) for k in keys if dma.get(k) is not None}
    body["voices"] = {k: v for k, v in (body.get("voices") or {}).items() if k in ("en_male", "en_female", "ml_male", "ml_female")}
    body["dma_id"] = dma.get("id")
    body.update(over)
    return body


class TestAudioTextApi:
    def test_setup(self, admin, base_url):
        src = admin.get(f"{base_url}/api/dmas/{SRC_DMA}").json()
        r = admin.post(f"{base_url}/api/dmas", json=_dma_body(src, dma_id=TEST_DMA, name="TEST_ Iter16 TTS, OH", pronunciations=[]))
        assert r.status_code == 201, r.text
        doc = copy.deepcopy(_db.scripts.find_one({"id": SRC_SCRIPT}, {"_id": 0}))
        doc.pop("audio", None)
        doc.update({"id": SID, "dma_id": TEST_DMA, "dma_name": "TEST_ Iter16 TTS, OH", "status": "approved",
                    "edited_text": SHORT_TEXT, "duration": 30})
        _db.scripts.delete_one({"id": SID})
        _db.scripts.insert_one(doc)

    def test_auth_required(self, anon, base_url):
        assert anon.get(f"{base_url}/api/scripts/{SID}/audio-text").status_code == 401

    def test_pending_forbidden(self, pending, base_url):
        assert pending.get(f"{base_url}/api/scripts/{SID}/audio-text").status_code == 403

    def test_not_found(self, producer, base_url):
        assert producer.get(f"{base_url}/api/scripts/nope_xyz/audio-text").status_code == 404

    def test_bad_format(self, producer, base_url):
        assert producer.get(f"{base_url}/api/scripts/{SID}/audio-text?format=trio").status_code == 422

    def test_duo(self, producer, base_url):
        r = producer.get(f"{base_url}/api/scripts/{SID}/audio-text?format=duo")
        assert r.status_code == 200, r.text
        d = r.json()
        assert [s["role"] for s in d["segments"]] == ["host", "rj", "host"]
        rj = d["segments"][1]
        assert rj["text"] == SHORT_TEXT
        for x in ("Interstate four-eighty-ൽ", "U.S. Route six", "Ohio Route two-fifty-four", "two lanes",
                  "fifty-nine percent", "eleven P.M.", "fifteen to twenty-five knots"):
            assert x in rj["spoken"], (x, rj["spoken"])
        assert [w["token"] for w in rj["warnings"]] == ["WKYC"]  # host lines carry the TEST_ DMA name (Iter16/TTS)
        assert len(d["warnings"]) == sum(len(s["warnings"]) for s in d["segments"])
        assert set(rj["warnings"][0]) == {"token", "message"}

    def test_solo_default(self, producer, base_url):
        d = producer.get(f"{base_url}/api/scripts/{SID}/audio-text?format=solo").json()
        assert len(d["segments"]) == 1 and d["segments"][0]["role"] == "rj"
        assert len(producer.get(f"{base_url}/api/scripts/{SID}/audio-text").json()["segments"]) == 3

    def test_script_text_unchanged(self, producer, base_url):
        s = producer.get(f"{base_url}/api/scripts/{SID}").json()
        assert s["edited_text"] == SHORT_TEXT and "I-480" in s["edited_text"]

    def test_glossary_changes_preview(self, admin, producer, base_url):
        d = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        r = admin.put(f"{base_url}/api/dmas/{TEST_DMA}", json=_dma_body(d, pronunciations=[{"term": "WKYC", "say": "W K Y C"}]))
        assert r.status_code == 200, r.text
        out = producer.get(f"{base_url}/api/scripts/{SID}/audio-text?format=solo").json()
        assert "W K Y C" in out["segments"][0]["spoken"] and out["warnings"] == []


# ---- Audio generation: 1 ElevenLabs clip (solo)
class TestAudioGeneration:
    def test_generate_stores_spoken(self, producer, base_url):
        r = producer.post(f"{base_url}/api/scripts/{SID}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        end, a = time.time() + 180, {}
        while time.time() < end:
            a = (_db.scripts.find_one({"id": SID}, {"audio": 1}) or {}).get("audio") or {}
            if a.get("status") in ("ready", "failed"):
                break
            time.sleep(3)
        assert a.get("status") == "ready", a
        assert "W K Y C" in a["spoken_text"] and "Interstate four-eighty" in a["spoken_text"]
        assert a["warnings"] == []
        s = producer.get(f"{base_url}/api/scripts/{SID}").json()
        assert s["audio"]["spoken_text"] == a["spoken_text"]
        u = producer.get(f"{base_url}/api/scripts/{SID}/audio-url?download=true").json()
        f = requests.get(u["url"], timeout=60)
        assert f.status_code == 200 and len(f.content) > 5000 and "attachment" in f.headers.get("content-disposition", "")
        u2 = producer.get(f"{base_url}/api/scripts/{SID}/audio-url").json()
        assert requests.get(u2["url"], headers={"Range": "bytes=0-99"}, timeout=60).status_code == 206


def test_zz_cleanup(admin, base_url):
    from gridfs import GridFS
    fs = GridFS(_db, collection="audio")
    for f in _db["audio.files"].find({"metadata.script_id": SID}, {"_id": 1}):
        fs.delete(f["_id"])
    _db.scripts.delete_one({"id": SID})
    assert admin.delete(f"{base_url}/api/dmas/{TEST_DMA}").status_code in (200, 204, 404)
    assert _db.scripts.count_documents({"id": SID}) == 0 and _db.dmas.count_documents({"id": TEST_DMA}) == 0

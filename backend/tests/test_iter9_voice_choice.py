# Iteration 9: RJ voice choice (male/female) + format (duo host intro/outro vs solo) for ElevenLabs audio,
# 4-slot DMA voices (en/ml x male/female). Uses ~3 ElevenLabs generations on TEST_ copies only.
# Created ids saved to /tmp/iter9_state.json; cleanup in test_zz_cleanup.
import copy
import json
import os
import time

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter9_state.json"
EN_SRC = "scr_7e1905a8292743e09071"   # houston-tx english
ML_SRC = "scr_814745198af348879191"   # cleveland malayalam
EXISTING_DUO = "TEST_duo_scr_7e1905a8292743e09071"
TEST_DMA = "test-iter9-voice"


def _save(key, val):
    try:
        d = json.load(open(STATE))
    except Exception:
        d = {}
    d.setdefault(key, [])
    if val not in d[key]:
        d[key].append(val)
    json.dump(d, open(STATE, "w"))


def _copy(src, new_id, **over):
    doc = copy.deepcopy(_db.scripts.find_one({"id": src}, {"_id": 0}))
    doc.pop("audio", None)
    doc.update({"id": new_id, **over})
    _db.scripts.delete_one({"id": new_id})
    _db.scripts.insert_one(doc)
    _save("scripts", new_id)
    return doc


def _wait(sid, timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        a = (_db.scripts.find_one({"id": sid}, {"audio": 1}) or {}).get("audio") or {}
        if a.get("status") in ("ready", "failed"):
            return a
        time.sleep(3)
    return a


@pytest.fixture(scope="module")
def voices(admin, base_url):
    r = admin.get(f"{base_url}/api/audio/voices")
    assert r.status_code == 200 and r.json()["configured"] is True
    return r.json()["voices"]


def _gender(voices, vid):
    return next((v["labels"].get("gender", "").lower() for v in voices if v["voice_id"] == vid), None)


class TestValidation:
    # Invalid reader / format -> 422, no generation started
    def test_invalid_reader_422(self, producer, base_url):
        sid = "TEST_iter9_invalid_" + EN_SRC
        _copy(EN_SRC, sid)
        r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json={"reader": "robot"})
        assert r.status_code == 422
        r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json={"format": "trio"})
        assert r.status_code == 422
        assert not (_db.scripts.find_one({"id": sid}) or {}).get("audio")

    # Existing duo clip record from main agent has opposite gender host
    def test_existing_duo_record(self, voices):
        a = _db.scripts.find_one({"id": EXISTING_DUO})["audio"]
        assert a["reader"] == "male" and a["format"] == "duo"
        assert a["host_voice_id"] != a["voice_id"]
        assert _gender(voices, a["voice_id"]) == "male"
        assert _gender(voices, a["host_voice_id"]) == "female"


class TestGeneration:
    # No body -> defaults male + duo (generation #1, english, 3 clips)
    def test_no_body_defaults_duo_male(self, producer, base_url, voices):
        sid = "TEST_iter9_default_" + EN_SRC
        _copy(EN_SRC, sid)
        r = requests.post(f"{base_url}/api/scripts/{sid}/audio", headers={"Authorization": producer.headers["Authorization"]})
        assert r.status_code == 202, r.text
        g = _db.scripts.find_one({"id": sid})["audio"]
        assert g["reader"] == "male" and g["format"] == "duo"
        a = _wait(sid)
        assert a["status"] == "ready", a
        assert a["reader"] == "male" and a["format"] == "duo"
        assert a["host_voice_id"] and a["host_voice_id"] != a["voice_id"]
        assert _gender(voices, a["voice_id"]) == "male"
        assert _gender(voices, a["host_voice_id"]) == "female"
        f = _db["audio.files"].find_one({"metadata.script_id": sid})
        assert f and f["length"] > 300_000
        # duo file: playable stream, ID3 header only once at start
        u = producer.get(f"{base_url}/api/scripts/{sid}/audio-url", params={"download": "true"}).json()
        body = requests.get(u["url"]).content
        assert body[:3] == b"ID3" or body[0] == 0xFF
        assert body.count(b"ID3\x04") + body.count(b"ID3\x03") <= 1
        assert u["filename"].endswith(".mp3")

    # DMA-chosen female voice is used for solo female (generation #2, 1 clip) on a TEST_ DMA
    def test_dma_voice_used_solo_female(self, admin, producer, base_url, voices):
        houston = admin.get(f"{base_url}/api/dmas/houston-tx").json()
        females = [v["voice_id"] for v in voices if v["labels"].get("gender", "").lower() == "female"]
        chosen = females[-1]
        body = {k: houston.get(k) for k in ("name", "timezone", "station_name", "coverage_areas", "languages", "station_style",
                                            "pronunciation_notes", "sign_off", "units", "default_duration")}
        body.update({"dma_id": TEST_DMA, "name": "TEST_ Iter9 Voice, TX", "voices": {"en_female": chosen}})
        _save("dmas", TEST_DMA)
        r = admin.post(f"{base_url}/api/dmas", json=body)
        assert r.status_code == 201, r.text
        got = admin.get(f"{base_url}/api/dmas/{TEST_DMA}").json()
        assert got["voices"]["en_female"] == chosen
        assert got["voices"].get("en_male") in (None, "")
        sid = "TEST_iter9_solof_" + EN_SRC
        _copy(EN_SRC, sid, dma_id=TEST_DMA)
        r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202
        a = _wait(sid)
        assert a["status"] == "ready", a
        assert a["reader"] == "female" and a["format"] == "solo"
        assert a["voice_id"] == chosen
        assert "host_voice_id" not in a

    # Malayalam duo with female RJ (generation #3, 3 clips)
    def test_ml_duo_female(self, producer, base_url, voices):
        sid = "TEST_iter9_mlduo_" + ML_SRC
        _copy(ML_SRC, sid)
        r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json={"reader": "female", "format": "duo"})
        assert r.status_code == 202
        a = _wait(sid)
        assert a["status"] == "ready", a
        assert a["model_id"]
        assert _gender(voices, a["voice_id"]) == "female"
        assert _gender(voices, a["host_voice_id"]) == "male"
        f = _db["audio.files"].find_one({"metadata.script_id": sid})
        assert f and f["length"] > 300_000


def test_zz_cleanup():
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
    for did in d.get("dmas", []):
        _db.dmas.delete_one({"id": did})

# Iteration 8: ElevenLabs audio generate / signed play + download URL / stream auth & signature / ML audio / dedupe regression
# Uses at most 1 ElevenLabs clip (Malayalam TEST_ copy). Created ids saved to /tmp/iter8_state.json for cleanup.
import copy
import json
import os
import time
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter8_state.json"
READY_EN = "TEST_audio_scr_7e1905a8292743e09071"  # main agent's TEST_ copy with ready audio
ML_SOURCE = "scr_814745198af348879191"
ML_COPY = "TEST_iter8_ml_" + ML_SOURCE


def _save(key, val):
    try:
        d = json.load(open(STATE))
    except Exception:
        d = {}
    d.setdefault(key, [])
    if val not in d[key]:
        d[key].append(val)
    json.dump(d, open(STATE, "w"))


def _is_mp3(b: bytes) -> bool:
    return b[:3] == b"ID3" or (len(b) > 1 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0)


class TestAudioAuth:
    # Config says audio enabled
    def test_config_audio_enabled(self, producer, base_url):
        r = producer.get(f"{base_url}/api/config/status")
        assert r.status_code == 200
        assert r.json()["audio_enabled"] is True

    # No token -> 401 on audio endpoints
    def test_no_token(self, anon, base_url):
        assert anon.post(f"{base_url}/api/scripts/{READY_EN}/audio").status_code == 401
        assert anon.get(f"{base_url}/api/scripts/{READY_EN}/audio-url").status_code == 401
        assert anon.get(f"{base_url}/api/scripts/{READY_EN}/audio-url", params={"download": "true"}).status_code == 401

    # Pending user -> 403
    def test_pending_forbidden(self, pending, base_url):
        r = pending.get(f"{base_url}/api/scripts/{READY_EN}/audio-url")
        assert r.status_code in (401, 403)

    # Bad / expired signature -> 403
    def test_bad_signature(self, producer, anon, base_url):
        u = producer.get(f"{base_url}/api/scripts/{READY_EN}/audio-url").json()["url"]
        q = {k: v[0] for k, v in parse_qs(urlparse(u).query).items()}
        r = anon.get(f"{base_url}/api/audio/stream", params={**q, "sig": "0" * 64})
        assert r.status_code == 403
        r = anon.get(f"{base_url}/api/audio/stream", params={**q, "exp": int(time.time()) - 10})
        assert r.status_code == 403
        r = anon.get(f"{base_url}/api/audio/stream", params={**q, "exp": int(q["exp"]) + 1})
        assert r.status_code == 403
        r = anon.get(f"{base_url}/api/audio/stream", params={"f": q["f"], "exp": q["exp"]})
        assert r.status_code == 422

    # Script without audio -> 404 on audio-url
    def test_no_audio_404(self, producer, base_url):
        s = _db.scripts.find_one({"audio": {"$exists": False}, "status": "ready_for_review"}, {"id": 1})
        if not s:
            s = _db.scripts.find_one({"audio.status": {"$ne": "ready"}}, {"id": 1})
        r = producer.get(f"{base_url}/api/scripts/{s['id']}/audio-url")
        assert r.status_code == 404


class TestAudioDownloadEnglish:
    # Play URL (no download) streams inline audio/mpeg
    def test_play_url(self, producer, anon, base_url):
        r = producer.get(f"{base_url}/api/scripts/{READY_EN}/audio-url")
        assert r.status_code == 200
        d = r.json()
        assert d["filename"] is None and d["expires_in"] == 600
        assert d["url"].startswith(base_url + "/api/audio/stream?")
        a = anon.get(d["url"])
        assert a.status_code == 200
        assert a.headers["content-type"].startswith("audio/mpeg")
        assert "content-disposition" not in {k.lower() for k in a.headers}
        assert _is_mp3(a.content) and len(a.content) > 10000

    # Download URL returns attachment with readable filename
    def test_download_url(self, producer, anon, base_url):
        r = producer.get(f"{base_url}/api/scripts/{READY_EN}/audio-url", params={"download": "true"})
        assert r.status_code == 200
        d = r.json()
        fn = d["filename"]
        assert fn.endswith(".mp3") and fn.startswith("Houston-TX-en-"), fn
        a = anon.get(d["url"])
        assert a.status_code == 200
        assert a.headers["content-type"].startswith("audio/mpeg")
        assert a.headers["content-disposition"] == f'attachment; filename="{fn}"'
        assert _is_mp3(a.content) and len(a.content) > 10000

    # Tampered dl param is sanitized (no header injection)
    def test_dl_sanitized(self, producer, anon, base_url):
        u = producer.get(f"{base_url}/api/scripts/{READY_EN}/audio-url").json()["url"]
        a = anon.get(u, params={"dl": 'evil"\r\nX-Bad: 1.mp3'})
        assert a.status_code == 200
        assert "x-bad" not in {k.lower() for k in a.headers}
        assert '"' not in a.headers["content-disposition"].split('filename="', 1)[1][:-1]


class TestAudioMalayalam:
    # Create TEST_ copy of a Malayalam script, generate real ElevenLabs audio, download
    def test_ml_generate_and_download(self, producer, anon, base_url):
        src = _db.scripts.find_one({"id": ML_SOURCE}, {"_id": 0})
        assert src and src["language"] == "ml"
        doc = copy.deepcopy(src)
        doc.update(id=ML_COPY, status="ready_for_review", headline="TEST_ " + (src.get("headline") or ""))
        doc.pop("audio", None)
        _db.scripts.delete_one({"id": ML_COPY})
        _db.scripts.insert_one(doc)
        _save("scripts", ML_COPY)

        r = producer.post(f"{base_url}/api/scripts/{ML_COPY}/audio")
        assert r.status_code == 202, r.text
        assert r.json()["status"] == "generating"
        # Second request while generating -> 409
        r2 = producer.post(f"{base_url}/api/scripts/{ML_COPY}/audio")
        a = producer.get(f"{base_url}/api/scripts/{ML_COPY}").json()["audio"]
        if a["status"] == "generating":
            assert r2.status_code == 409
        end = time.time() + 120
        while time.time() < end:
            a = producer.get(f"{base_url}/api/scripts/{ML_COPY}").json()["audio"]
            if a["status"] != "generating":
                break
            time.sleep(3)
        assert a["status"] == "ready", a
        assert a["model_id"]
        d = producer.get(f"{base_url}/api/scripts/{ML_COPY}/audio-url", params={"download": "true"}).json()
        assert d["filename"].startswith("Cleveland-Akron-Canton-OH-ml-"), d["filename"]
        f = anon.get(d["url"])
        assert f.status_code == 200 and f.headers["content-type"].startswith("audio/mpeg")
        assert "attachment" in f.headers["content-disposition"]
        assert _is_mp3(f.content) and len(f.content) > 10000
        open("/tmp/iter8_ml.mp3", "wb").write(f.content)

    # Audio only for reviewed scripts -> 409 for other statuses
    def test_wrong_status_409(self, producer, base_url):
        s = _db.scripts.find_one({"status": {"$nin": ["ready_for_review", "approved", "read"]}}, {"id": 1})
        if not s:
            pytest.skip("no script in non-reviewable status")
        r = producer.post(f"{base_url}/api/scripts/{s['id']}/audio")
        assert r.status_code == 409


class TestDedupeRegression:
    # Newly generated script has no duplicate identical traffic incidents
    def test_generate_and_check_dedupe(self, producer, base_url):
        r = producer.post(f"{base_url}/api/generate", json={"dma_id": "houston-tx", "language": "en", "duration": 60})
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        _save("jobs", jid)
        end = time.time() + 150
        while time.time() < end:
            j = producer.get(f"{base_url}/api/jobs/{jid}").json()
            if j["status"] in ("succeeded", "failed", "partial", "skipped"):
                break
            time.sleep(3)
        assert j["status"] == "succeeded", j
        sid = j["script_ids"][0]
        _save("scripts", sid)
        s = producer.get(f"{base_url}/api/scripts/{sid}").json()
        inc = [f for f in s["facts"] if f["kind"] == "traffic_incident"]
        keys = [(f["data"]["type"], f["data"]["road_closed"], f["data"]["location"].lower(), f["data"]["description"].lower()) for f in inc]
        texts = [f["text"] for f in inc]
        assert len(keys) == len(set(keys)), f"duplicate incidents: {texts}"
        print("incidents:", len(inc), "new script:", sid)

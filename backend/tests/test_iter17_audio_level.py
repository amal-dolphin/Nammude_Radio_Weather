# Iteration 17: steady voice loudness after chunked TTS + per-chunk leveling (bug: volume steadily decreasing).
# Uses TEST_ copies of scr_f0f7c6d4e94d4ddb99a0 (same DMA, read-only); spends 2 ElevenLabs clips (solo female, duo).
# Run in order with -n 0. Cleanup in test_zz_cleanup by id only.
import os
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
from audio_loudness import decode, silences, windows, SR  # noqa: E402

_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "scr_f0f7c6d4e94d4ddb99a0"
SOLO, DUO = "TEST_iter17_solo", "TEST_iter17_duo"
OUT = "/tmp/a"


# Unit: chunking keeps every word, respects 380 chars and paragraph pauses
class TestUnitChunks:
    def test_chunks(self):
        from audio import CHUNK_CHARS, chunk_text, normalize
        src = _db.scripts.find_one({"id": SRC}, {"_id": 0})
        spoken = normalize(src["edited_text"] or src["original_text"], [])
        ch = chunk_text(spoken)
        assert all(len(t) <= CHUNK_CHARS for t, _ in ch), [len(t) for t, _ in ch]
        assert " ".join(t for t, _ in ch).split() == spoken.split()
        assert sum(1 for _, p in ch if p == 0.8) == spoken.count("\n\n") + 1
        print([(len(t), p) for t, p in ch])

    def test_level_gain(self):
        import array
        from audio import _level
        import math
        quiet = array.array("h", [int(1000 * math.sin(i / 10)) for i in range(44100)])
        out = _level(quiet)
        rms = math.sqrt(sum(x * x for x in out) / len(out))
        assert -22 < 20 * math.log10(rms / 32768) < -18


def _copy(sid):
    doc = _db.scripts.find_one({"id": SRC}, {"_id": 0})
    doc.update({"id": sid, "status": "approved", "dma_name": "TEST_ " + doc.get("dma_name", ""), "audio": None})
    _db.scripts.delete_one({"id": sid})
    _db.scripts.insert_one(doc)


def _gen(producer, base_url, sid, reader, fmt):
    r = producer.post(f"{base_url}/api/scripts/{sid}/audio", json={"reader": reader, "format": fmt})
    assert r.status_code == 202, r.text
    for _ in range(120):
        time.sleep(3)
        a = _db.scripts.find_one({"id": sid})["audio"]
        if a["status"] != "generating":
            break
    assert a["status"] == "ready", a
    u = producer.get(f"{base_url}/api/scripts/{sid}/audio-url", params={"download": "true"}).json()
    resp = requests.get(u["url"], timeout=60)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("audio/mpeg")
    assert "attachment" in resp.headers.get("content-disposition", "")
    path = f"{OUT}/{sid}.mp3"
    open(path, "wb").write(resp.content)
    return a, path


def _check_level(path, a):
    s = decode(path)
    dur = len(s) / SR
    full = [x for x in windows(s) if x[0] + 10 <= dur]  # drop the last partial window (tail + 0.8s silence)
    w = [x for x in full if x[3] > 0.2]
    voiced = [x[2] for x in w]
    print("windows:", windows(s))
    print("silences:", silences(s))
    words = len(a["spoken_text"].split())
    print(f"dur={dur:.1f}s stored={a['duration_seconds']} words={words} wpm={words / dur * 60:.0f}")
    assert abs(dur - a["duration_seconds"]) < 1.5
    assert 120 < words / dur * 60 < 190
    assert max(voiced) - min(voiced) < 6, voiced
    assert voiced[-1] > voiced[0] - 6, voiced
    return s


class TestGenerate:
    def test_solo_female(self, producer, base_url):
        os.makedirs(OUT, exist_ok=True)
        _copy(SOLO)
        a, path = _gen(producer, base_url, SOLO, "female", "solo")
        assert a["format"] == "solo" and a["reader"] == "female"
        _check_level(path, a)

    def test_duo_male_rj(self, producer, base_url):
        _copy(DUO)
        a, path = _gen(producer, base_url, DUO, "male", "duo")
        assert a["format"] == "duo" and a.get("host_voice_id")
        _check_level(path, a)


def test_zz_cleanup():
    fs = gridfs.GridFSBucket(_db, bucket_name="audio")
    for sid in (SOLO, DUO):
        for f in _db["audio.files"].find({"metadata.script_id": sid}, {"_id": 1}):
            fs.delete(f["_id"])
        _db.scripts.delete_one({"id": sid})
    assert _db.scripts.count_documents({"id": {"$in": [SOLO, DUO]}}) == 0
    assert _db["audio.files"].count_documents({"metadata.script_id": {"$in": [SOLO, DUO]}}) == 0

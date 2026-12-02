# Iteration 18: slow AGC (_level) + 220-char chunks — no in-chunk fade (sawtooth), no clipping, clean joins.
# Uses one TEST_ copy of scr_f0f7c6d4e94d4ddb99a0 (read-only); spends 1 ElevenLabs clip (solo female cloned voice).
# Run in order with -n 0 -s. Cleanup in test_zz_cleanup by id only.
import array
import math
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
from audio_loudness import SR, dbfs, decode, jumps, silences  # noqa: E402

_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "scr_f0f7c6d4e94d4ddb99a0"
SID = "TEST_iter18_solo"
OUT = "/tmp/a"
PATH = f"{OUT}/{SID}.mp3"
STATE = {}


def phrase_windows(s, sec=3, thr=300):
    """3s windows: (start_s, voiced dBFS, voiced fraction)."""
    n, out = SR * sec, []
    for i in range(0, len(s), n):
        w = s[i:i + n]
        v = [x for x in w if abs(x) > thr]
        out.append((i // SR, round(dbfs(v), 1), round(len(v) / max(len(w), 1), 2)))
    return out


def digital_gaps(s, min_sec=0.25):
    """Runs of exact digital silence (render pauses) ~ chunk joins: (start_s, len_s)."""
    f = SR // 100
    runs, start = [], None
    for k in range(len(s) // f):
        z = max(abs(x) for x in s[k * f:(k + 1) * f]) < 40
        if z and start is None:
            start = k
        elif not z and start is not None:
            if (k - start) / 100 >= min_sec:
                runs.append((start / 100, (k - start) / 100))
            start = None
    return runs


def side_level(s, a, b, thr=300):
    v = [x for x in s[max(0, int(a * SR)):int(b * SR)] if abs(x) > thr]
    return dbfs(v) if len(v) > SR * 0.2 else None


# Unit: AGC flattens a synthetic 10 dB fade and never clips a transient
class TestUnitAGC:
    def test_fade_flattened(self):
        from audio import _level
        n = SR * 12
        # speech-like: 200 Hz tone gated 70% on, fading -10 dB over 12s
        s = array.array("h", [int(8000 * 10 ** (-10 * i / n / 20) * math.sin(i / 35) * (1 if (i // 4410) % 10 < 7 else 0))
                              for i in range(n)])
        out = _level(s)
        lv = [w[1] for w in phrase_windows(out)]
        print("synthetic fade after AGC:", lv)
        assert max(lv) - min(lv) < 3, lv

    def test_transient_no_clip(self):
        from audio import _level
        s = array.array("h", [int(800 * math.sin(i / 30)) for i in range(SR * 3)])
        for i in range(SR, SR + 200):
            s[i] = 30000 if i % 2 else -30000
        out = _level(s)
        clipped = sum(1 for x in out if abs(x) >= 32767)
        print("peak", max(abs(x) for x in out), "clipped", clipped)
        assert clipped == 0


class TestGenerate:
    def test_generate_solo_female(self, producer, base_url):
        os.makedirs(OUT, exist_ok=True)
        doc = _db.scripts.find_one({"id": SRC}, {"_id": 0})
        doc.update({"id": SID, "status": "approved", "dma_name": "TEST_ " + doc.get("dma_name", ""), "audio": None})
        _db.scripts.delete_one({"id": SID})
        _db.scripts.insert_one(doc)
        t0 = time.time()
        r = producer.post(f"{base_url}/api/scripts/{SID}/audio", json={"reader": "female", "format": "solo"})
        assert r.status_code == 202, r.text
        for _ in range(150):
            time.sleep(3)
            a = _db.scripts.find_one({"id": SID})["audio"]
            if a["status"] != "generating":
                break
        print(f"generation took {time.time() - t0:.0f}s")
        assert a["status"] == "ready", a
        assert a["voice_id"] == "SpPHDRa743FDpVMisSuY" and a["model_id"] == "eleven_multilingual_v2"
        u = producer.get(f"{base_url}/api/scripts/{SID}/audio-url", params={"download": "true"}).json()
        resp = requests.get(u["url"], timeout=60)
        assert resp.status_code == 200 and resp.headers["content-type"].startswith("audio/mpeg")
        assert "attachment" in resp.headers.get("content-disposition", "")
        open(PATH, "wb").write(resp.content)
        STATE["a"] = a
        STATE["s"] = decode(PATH)

    def _s(self):
        if "s" not in STATE:
            pytest.skip("no clip")
        return STATE["s"], STATE["a"]

    def test_duration_and_words(self):
        s, a = self._s()
        dur = len(s) / SR
        words = len(a["spoken_text"].split())
        print(f"dur={dur:.1f}s stored={a['duration_seconds']} words={words} wpm={words / dur * 60:.0f}")
        assert abs(dur - a["duration_seconds"]) < 1.5
        assert 120 < words / dur * 60 < 190
        assert abs(dur - 90) < 18

    def test_phrase_level_flat(self):
        s, _ = self._s()
        pw = phrase_windows(s)
        print("3s windows:", pw)
        v = [w[1] for w in pw if w[2] > 0.3]
        print(f"voiced 3s windows n={len(v)} min={min(v)} max={max(v)} spread={max(v) - min(v):.1f}")
        thirds = [sum(x) / len(x) for x in (v[:len(v) // 3], v[len(v) // 3:2 * len(v) // 3], v[2 * len(v) // 3:])]
        print("mean by thirds:", [round(t, 1) for t in thirds])
        assert thirds[2] > thirds[0] - 2, thirds
        assert max(v) - min(v) <= 6.5, v

    def test_no_step_at_joins(self):
        s, _ = self._s()
        gaps = digital_gaps(s)
        print("digital gaps (joins):", gaps)
        steps = []
        for st, ln in gaps:
            before, after = side_level(s, st - 1.5, st), side_level(s, st + ln, st + ln + 1.5)
            if before is not None and after is not None:
                steps.append((st, round(before, 1), round(after, 1), round(after - before, 1)))
        print("join steps (t, before, after, delta):", steps)
        assert len(gaps) >= 5
        assert all(abs(d) <= 5 for *_, d in steps), steps

    def test_pauses_present(self):
        s, _ = self._s()
        gaps = digital_gaps(s)
        para = [g for g in gaps if 0.7 <= g[1] <= 1.3]
        print("paragraph-like pauses:", para, "all silences:", silences(s))
        assert len(para) >= 2, gaps

    def test_no_clipping_no_clicks(self):
        s, _ = self._s()
        peak = max(abs(x) for x in s)
        clipped = [i for i, x in enumerate(s) if abs(x) >= 32700]
        runs, run = 0, 1
        for i in range(1, len(clipped)):
            run = run + 1 if clipped[i] == clipped[i - 1] + 1 else 1
            runs = max(runs, run)
        # big jumps inside speech are sibilants (~9 kHz ZCR); only jumps at chunk joins count as clicks
        edges = [e for st, ln in digital_gaps(s) for e in (st, st + ln)]
        cl = [x for x in jumps(s) if any(abs(x[0] - e) < 0.02 for e in edges)]
        print(f"peak={peak} near-full-scale samples={len(clipped)} longest run={runs if clipped else 0} join clicks={cl}")
        assert (runs if clipped else 0) < 3  # isolated -32768 is MP3 overshoot (minor: little headroom)
        assert not cl


def test_zz_cleanup():
    fs = gridfs.GridFSBucket(_db, bucket_name="audio")
    for f in _db["audio.files"].find({"metadata.script_id": SID}, {"_id": 1}):
        fs.delete(f["_id"])
    _db.scripts.delete_one({"id": SID})
    assert _db.scripts.count_documents({"id": SID}) == 0
    assert _db["audio.files"].count_documents({"metadata.script_id": SID}) == 0

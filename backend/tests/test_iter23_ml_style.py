# Iteration 23: Malayalam spoken style (temperature wording, cloudy phrasing, closure delay/tip grounding),
# _ml_style unit post-fix, EN format regression. Spends 4 OpenAI generations (ML houston 60, ML DFW 90,
# ML cleveland 60, EN DFW 60). Run: pytest tests/test_iter23_ml_style.py -n 0 -v -s
import json
import os
import re
import sys
import time

import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
STATE = "/tmp/iter23_state.json"
DUMP = "/app/test_reports/iter23_scripts.json"
RUNS = [("ml_hou60", "houston-tx", "ml", 60), ("ml_dfw90", "dallas-fort-worth-tx", "ml", 90),
        ("ml_cle60", "cleveland-akron-canton-oh", "ml", 60), ("en_dfw60", "dallas-fort-worth-tx", "en", 60)]
ML_RUNS = [r[0] for r in RUNS if r[2] == "ml"]
STIFF = re.compile(r"താപനില|തബനില|താബനില|Thabanila|ആകാശം\s*മൂടിക്കെട്ടി")


def _st():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def _put(k, v):
    d = _st()
    d[k] = v
    json.dump(d, open(STATE, "w"))


# ---- Unit: _ml_style ----
class TestUnit:
    def test_ml_style(self):
        from script_writer import _ml_style
        assert _ml_style("Dallas-ൽ താപനില 54 degrees ആണ്.") == "Dallas-ൽ temperature 54 degrees ആണ്."
        assert "temperature" in _ml_style("തബനില 50") and "temperature" in _ml_style("താബനില 50")
        assert _ml_style("ഇന്ന് ആകാശം മൂടിക്കെട്ടിയിരുന്നു.") == "ഇന്ന് cloudy ആയിരുന്നു."
        assert _ml_style("ആകാശം മൂടിക്കെട്ടിയതാണ്") == "cloudy ആയിരുന്നു"
        assert _ml_style("നാളെ ആകാശം മൂടിക്കെട്ടിയിരിക്കും.") == "നാളെ cloudy ആയിരിക്കും."
        assert _ml_style("ആകാശം മൂടിക്കെട്ടിക്കിടക്കും") == "cloudy ആയിരിക്കും"
        assert _ml_style("Houston-ൽ cloudy ആണ്.") == "Houston-ൽ cloudy ആണ്."

    def test_ml_style_gaps(self):
        """Report-only: variants not covered by the post-fix."""
        from script_writer import _ml_style
        for s in ["ആകാശം മൂടിക്കെട്ടിയിരിക്കുന്നു", "ആകാശം മൂടിക്കെട്ടിയ നിലയിലാണ്", "താപനിലയും"]:
            print("GAP?", s, "->", _ml_style(s))


# ---- Generations (submitted together) ----
class TestGenerate:
    def test_generate_all(self, producer, base_url):
        jobs = {}
        for key, dma, lang, dur in RUNS:
            r = producer.post(f"{base_url}/api/generate", json={"dma_id": dma, "language": lang, "duration": dur,
                                                                 "incoming_host": "Tina", "outgoing_host": "R.J. Reilly",
                                                                 "attribution": False})
            assert r.status_code == 202, r.text
            jobs[key] = r.json()["id"]
        _put("jobs", list(jobs.values()))
        end, done = time.time() + 420, {}
        while time.time() < end and len(done) < len(jobs):
            for key, jid in jobs.items():
                if key in done:
                    continue
                j = producer.get(f"{base_url}/api/jobs/{jid}").json()
                if j.get("status") in ("succeeded", "failed", "partial", "skipped"):
                    done[key] = j
            time.sleep(5)
        dump = {}
        for key, j in done.items():
            if j.get("script_ids"):
                s = producer.get(f"{base_url}/api/scripts/{j['script_ids'][0]}").json()
                _put(key, s["id"])
                dump[key] = {"status": j["status"], "text": s["original_text"], "notes": s["producer_notes"],
                             "included": s["included_fact_ids"],
                             "facts": {f["id"]: f["text"] for f in s["facts"] if f["id"] in s["included_fact_ids"]}}
                print(f"\n==== {key} ({j['status']}) ====\n{s['original_text']}\nNOTES {s['producer_notes']}")
        json.dump(dump, open(DUMP, "w"), ensure_ascii=False, indent=1)
        assert all(done.get(k, {}).get("status") == "succeeded" for k in jobs), {k: v.get("status") for k, v in done.items()}


def _script(producer, base_url, key):
    sid = _st().get(key)
    if not sid:
        pytest.skip(f"no {key}")
    return producer.get(f"{base_url}/api/scripts/{sid}").json()


def _no_thanks(t):
    assert not re.search(r"thank you|നന്ദി|Reilly|റെയ്‌ലി|റൈലി", t, re.I), t[-150:]
    assert len(re.findall(r"\bthanks\b", t, re.I)) <= 1


@pytest.mark.parametrize("key", ML_RUNS)
class TestML:
    def test_no_stiff_terms(self, producer, base_url, key):
        t = _script(producer, base_url, key)["original_text"]
        assert not STIFF.search(t), STIFF.search(t).group(0)

    def test_temperature_wording(self, producer, base_url, key):
        s = _script(producer, base_url, key)
        t = s["original_text"]
        has_weather = any(f["kind"].startswith("weather") for f in s["facts"] if f["id"] in s["included_fact_ids"])
        if not has_weather:
            pytest.skip("no weather used")
        assert re.search(r"temperature", t, re.I), t
        assert re.search(r"\d+\s*degrees|\d+\s*°F|\d+\s*ഡിഗ്രി", t), t
        assert not re.search(r"ഡിഗ്രി|സെൽഷ്യസ്|celsius", t, re.I), "Malayalam/celsius degree word used"

    def test_times_ampm(self, producer, base_url, key):
        t = _script(producer, base_url, key)["original_text"]
        bare = re.findall(r"(?:രാവിലെ|രാത്രി|വൈകുന്നേരം|ഉച്ചയ്ക്ക്|ഉച്ചക്ക്)\s+\d{1,2}(?::\d{2})?(?![\d:])(?!\s*(?:AM|PM|a\.m\.|p\.m\.))", t)
        assert not bare, bare
        for m in re.finditer(r"\b\d{1,2}:\d{2}\b(?!\s*(?:AM|PM))", t):
            pytest.fail(f"time without AM/PM: {m.group(0)}")

    def test_opening_and_no_thanks(self, producer, base_url, key):
        t = _script(producer, base_url, key)["original_text"].strip()
        assert t.startswith("Thanks, Tina."), t[:60]
        _no_thanks(t)

    def test_closure_grounding(self, producer, base_url, key):
        s = _script(producer, base_url, key)
        t = s["original_text"]
        cited = " ".join(f["text"] for f in s["facts"] if f["id"] in s["included_fact_ids"]).lower()
        # every minute figure in the script must be in the cited facts
        for m in re.findall(r"(\d+)\s*(?:-\s*)?(?:minute|മിനിറ്റ്|min\b)", t, re.I):
            assert re.search(rf"\b{m}\s*(?:-\s*)?(?:minute|min)", cited), f"delay {m} min not in cited facts"
        alt = re.search(r"alternate|alternative|detour|മറ്റൊരു വഴി|വേറെ വഴി|പകരം", t, re.I)
        if alt:
            assert re.search(r"alternate|alternative|detour", cited), f"alternate route invented: {alt.group(0)}"
        if re.search(r"closure|closed|അടച്ച", t, re.I):
            tip = re.search(r"ഒഴിവാക്ക|നേരത്തെ|check|extra time|കൂടുതൽ സമയ|മുൻപ്|മുമ്പ്", t, re.I)
            assert tip, "closure mentioned without a practical tip"


class TestEN:
    def test_format(self, producer, base_url):
        s = _script(producer, base_url, "en_dfw60")
        t = s["original_text"].strip()
        assert t.startswith("Thanks, Tina."), t[:60]
        kinds = {f["kind"] for f in s["facts"] if f["id"] in s["included_fact_ids"]}
        if any(k.startswith("traffic") for k in kinds):
            assert t.startswith("Thanks, Tina. First, traffic."), t[:60]
        if any(k.startswith("weather") for k in kinds):
            assert "Now, your weather." in t
        if kinds & {"local_news", "local_event"}:
            assert "And in the news." in t
        _no_thanks(t)
        assert not re.search(r"\b\d{1,2}:\d{2}\b(?!\s*(?:AM|PM|a\.m\.|p\.m\.))", t)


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
        print("cleaned", ids, jobs)

# Iteration 15: retest of iter14 fixes - single-pass apply_pronunciations and /api/audio/voices defaults map.
import os
import subprocess
import sys

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0].rstrip("/")


def _tok(role):
    return subprocess.run(["python", "/app/backend/tests/clerk_token.py", role], capture_output=True, text=True, cwd="/app/backend").stdout.strip()


@pytest.fixture(scope="module")
def admin():
    return {"Authorization": f"Bearer {_tok('admin')}"}


# Unit: pronunciation rules are applied in one pass
class TestUnitPronunciation:
    def test_no_double_rewrite(self):
        from audio import apply_pronunciations
        rules = [{"term": "35", "say": "thirty five"}, {"term": "I-35E", "say": "Interstate 35 East"}]
        assert apply_pronunciations("Take I-35E or 35 north.", rules) == "Take Interstate 35 East or thirty five north."

    def test_order_independent_and_case(self):
        from audio import apply_pronunciations
        rules = [{"term": "I-35E", "say": "Interstate 35 East"}, {"term": "35", "say": "thirty five"}]
        assert apply_pronunciations("i-35e then 35", rules) == "Interstate 35 East then thirty five"

    def test_whole_word_and_suffix(self):
        from audio import apply_pronunciations
        rules = [{"term": "LBJ", "say": "L B J"}, {"term": "Fort Worth", "say": "Fort Wurth"}]
        assert apply_pronunciations("LBJs LBJ Fort Worth-ൽ", rules) == "LBJs L B J Fort Wurth-ൽ"

    def test_empty_rules(self):
        from audio import apply_pronunciations
        assert apply_pronunciations("abc", []) == "abc"
        assert apply_pronunciations("abc", [{"term": "", "say": "x"}, {"term": "a", "say": ""}]) == "abc"


# API: voices endpoint returns defaults map
class TestVoicesApi:
    def test_defaults_map(self, admin):
        r = requests.get(f"{BASE}/api/audio/voices", headers=admin, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["configured"] is True
        assert set(d["defaults"]) == {"en_male", "en_female", "ml_male", "ml_female"}
        assert d["defaults"]["en_female"] == os.environ.get("ELEVENLABS_VOICE_ID_EN_FEMALE")
        assert d["defaults"]["ml_female"] == os.environ.get("ELEVENLABS_VOICE_ID_ML_FEMALE")
        ids = {v["voice_id"]: v for v in d["voices"]}
        assert ids[d["defaults"]["en_female"]]["category"] == "cloned"
        print("defaults:", d["defaults"])

    def test_producer_forbidden(self):
        r = requests.get(f"{BASE}/api/audio/voices", headers={"Authorization": f"Bearer {_tok('producer')}"}, timeout=30)
        assert r.status_code == 403

    def test_unauth(self):
        assert requests.get(f"{BASE}/api/audio/voices", timeout=30).status_code in (401, 403)

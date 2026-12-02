import os
import subprocess
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip()
BASE_URL = BASE_URL.rstrip("/")

_tokens = {}


def token(role):
    if role not in _tokens:
        out = subprocess.run(["python", "/app/backend/tests/clerk_token.py", role], capture_output=True, text=True,
                             cwd="/app/backend")
        if out.returncode != 0:
            pytest.skip(f"cannot mint token for {role}")
        _tokens[role] = out.stdout.strip()
    return _tokens[role]


def client(role):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {token(role)}"})
    return s


@pytest.fixture(scope="session")
def base_url():
    return BASE_URL


@pytest.fixture(scope="session")
def admin():
    return client("admin")


@pytest.fixture(scope="session")
def producer():
    return client("producer")


@pytest.fixture(scope="session")
def pending():
    return client("pending")


@pytest.fixture(scope="session")
def anon():
    return requests.Session()

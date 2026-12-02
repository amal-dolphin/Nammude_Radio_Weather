# Iteration 5 helper: create/delete TEST DMA copies of houston-tx and curl /api/places/suggest
import json, subprocess, sys, requests
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL")][0].rstrip("/")
tok = subprocess.check_output([sys.executable, "/app/backend/tests/clerk_token.py", "admin"], cwd="/app/backend").decode().strip().splitlines()[-1]
H = {"Authorization": f"Bearer {tok}"}
cmd = sys.argv[1]
if cmd == "create":
    src = requests.get(f"{BASE}/api/dmas", headers=H).json()
    h = next(d for d in src if d["id"] == "houston-tx")
    for new_id, name in [("test-race-a", "TEST_Race A"), ("test-race-b", "TEST_Race B")]:
        body = {**h, "dma_id": new_id, "name": name}
        body.pop("id", None)
        for a in body["coverage_areas"]:
            a["id"] = None
        r = requests.post(f"{BASE}/api/dmas", json=body, headers=H)
        print(new_id, r.status_code, r.text[:200])
elif cmd == "delete":
    for i in ["test-race-a", "test-race-b"]:
        r = requests.delete(f"{BASE}/api/dmas/{i}", headers=H)
        print(i, r.status_code, requests.get(f"{BASE}/api/dmas/{i}", headers=H).status_code)
elif cmd == "get":
    d = requests.get(f"{BASE}/api/dmas/{sys.argv[2]}", headers=H).json()
    print(json.dumps([{k: a.get(k) for k in ("name", "lat", "radius_m", "cities", "neighborhoods", "roads")} for a in d["coverage_areas"]], indent=1))
elif cmd == "suggest":
    for q, near in [("midt", "29.76,-95.37"), ("fort bend", "29.76,-95.37"), ("sugar land", "29.76,-95.37")]:
        lat, lng = near.split(",")
        r = requests.get(f"{BASE}/api/places/suggest", params={"q": q, "lat": lat, "lng": lng}, headers=H)
        print(q, r.status_code, json.dumps(r.json()[:3]))

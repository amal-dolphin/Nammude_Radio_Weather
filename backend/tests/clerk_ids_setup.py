# Builds /tmp/clerk_ids.json (role -> Clerk user id) for clerk_token.py / clerk_ticket.py. Never prints secrets.
import json, os, urllib.request, urllib.parse
from dotenv import load_dotenv
load_dotenv("/app/backend/.env", override=True)
SK = os.environ["CLERK_SECRET_KEY"]
emails = {"admin": "admin+clerk_test@example.com", "producer": "producer+clerk_test@example.com",
          "pending": "outsider+clerk_test@example.com"}
ids = {}
for role, e in emails.items():
    url = "https://api.clerk.com/v1/users?" + urllib.parse.urlencode({"email_address": e})
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + SK, "User-Agent": "emergent-test"})
    users = json.load(urllib.request.urlopen(req))
    if users:
        ids[role] = users[0]["id"]
json.dump(ids, open("/tmp/clerk_ids.json", "w"))
print({k: bool(v) for k, v in ids.items()})
